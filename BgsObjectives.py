from __future__ import annotations

import csv
import io
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Literal, override

from pydantic import BaseModel, Field

from lib.PluginBase import PluginBase, PluginManifest
from lib.PluginHelper import PluginHelper
from lib.PluginSettingDefinitions import (
    ParagraphSetting,
    PluginSettings,
    SelectSetting,
    SettingsGrid,
    TextSetting,
    ToggleSetting,
)


ParserMode = Literal["lavignys_legion_sheet"]


class RefreshBgsObjectivesParams(BaseModel):
    force: bool = Field(default=True, description="Refresh BGS objectives from the configured source")


class BgsObjectives(PluginBase):
    settings_config: PluginSettings = PluginSettings(
        key="BgsObjectives",
        label="BGS Objectives",
        icon="table_view",
        grids=[
            SettingsGrid(
                key="source",
                label="Source",
                fields=[
                    ParagraphSetting(
                        key="source_help",
                        label="Google Sheet Source",
                        type="paragraph",
                        readonly=False,
                        placeholder=None,
                        content=(
                            "Paste a Google Sheets URL here. The plugin will try to read the configured tab and import "
                            "BGS priorities and objective text into COVAS:NEXT status context."
                        ),
                    ),
                    TextSetting(
                        key="sheet_url",
                        label="Spreadsheet URL",
                        type="text",
                        readonly=False,
                        placeholder="https://docs.google.com/spreadsheets/d/.../edit?gid=...",
                        default_value="",
                        max_length=2000,
                        min_length=None,
                        hidden=False,
                    ),
                    TextSetting(
                        key="sheet_gid",
                        label="Tab GID (optional override)",
                        type="text",
                        readonly=False,
                        placeholder="80219730",
                        default_value="",
                        max_length=64,
                        min_length=None,
                        hidden=False,
                    ),
                    SelectSetting(
                        key="parser_mode",
                        label="Parser Mode",
                        type="select",
                        readonly=False,
                        placeholder=None,
                        default_value="lavignys_legion_sheet",
                        select_options=[
                            {
                                "key": "lavignys_legion_sheet",
                                "label": "Lavigny's Legion sheet format",
                                "value": "lavignys_legion_sheet",
                                "disabled": False,
                            }
                        ],
                        multi_select=False,
                    ),
                    ToggleSetting(
                        key="auto_refresh",
                        label="Refresh automatically when chat starts",
                        type="toggle",
                        readonly=False,
                        placeholder=None,
                        default_value=True,
                    ),
                    ToggleSetting(
                        key="include_status_context",
                        label="Include imported objectives in AI status context",
                        type="toggle",
                        readonly=False,
                        placeholder=None,
                        default_value=True,
                    ),
                ],
            ),
        ],
    )

    def __init__(self, plugin_manifest: PluginManifest):
        super().__init__(plugin_manifest)
        self._helper: PluginHelper | None = None
        self._state: dict[str, Any] = {
            "configured": False,
            "source": None,
            "briefing_date": None,
            "first_priority": [],
            "second_priority": [],
            "objectives": [],
            "raw_rows": [],
            "last_error": None,
            "last_refresh_at": None,
            "last_refresh_summary": "Not yet refreshed.",
        }

    @override
    def on_chat_start(self, helper: PluginHelper):
        self._helper = helper

        helper.register_action(
            name="refresh_bgs_objectives",
            description="Refresh BGS objectives from the configured Google Sheet source",
            parameters=RefreshBgsObjectivesParams,
            method=self.refresh_bgs_objectives_action,
            action_type="global",
            input_template=lambda args, _: "Refreshing BGS objectives from spreadsheet",
        )

        helper.register_status_generator(self._status_generator)

        if self.settings.get("auto_refresh", True):
            self._refresh_state()

    @override
    def on_chat_stop(self, helper: PluginHelper):
        self._helper = None

    def refresh_bgs_objectives_action(self, args: RefreshBgsObjectivesParams, projected_states: dict) -> str:
        _ = args, projected_states
        refreshed = self._refresh_state()
        if refreshed:
            return self._state.get("last_refresh_summary", "BGS objectives refreshed.")
        return self._state.get("last_error", "Failed to refresh BGS objectives.")

    def _status_generator(self, projected_states: dict[str, dict]) -> list[tuple[str, Any]]:
        _ = projected_states
        if not self.settings.get("include_status_context", True):
            return []

        if self._state.get("last_error"):
            return [("BGS Objectives", f"Error: {self._state['last_error']}")]

        if not self._state.get("configured"):
            return [("BGS Objectives", "Not configured. Add a Google Sheets URL in the plugin settings.")]

        lines: list[str] = []
        briefing_date = self._state.get("briefing_date")
        if briefing_date:
            lines.append(f"Briefing date: {briefing_date}")

        last_refresh_at = self._state.get("last_refresh_at")
        if last_refresh_at:
            lines.append(f"Last refreshed: {last_refresh_at}")

        first_priority = self._state.get("first_priority", [])
        second_priority = self._state.get("second_priority", [])
        objectives = self._state.get("objectives", [])

        if first_priority:
            lines.append("First Priority: " + ", ".join(first_priority))
        if second_priority:
            lines.append("Second Priority: " + ", ".join(second_priority))

        war_targets = [obj["system"] for obj in objectives if obj.get("category") == "war"]
        influence_targets = [obj["system"] for obj in objectives if obj.get("category") == "influence"]

        if war_targets:
            lines.append("War Targets: " + ", ".join(war_targets))
        if influence_targets:
            lines.append("Influence Targets: " + ", ".join(influence_targets))

        detailed_objectives: list[str] = []
        for obj in objectives:
            system = obj.get("system", "Unknown")
            category = obj.get("category", "objective")
            faction = obj.get("faction", "")
            opponent = obj.get("opponent")
            if category == "war" and opponent:
                detailed_objectives.append(f"{system}: {category} for {faction} vs {opponent}")
            elif faction:
                detailed_objectives.append(f"{system}: {category} for {faction}")
            else:
                detailed_objectives.append(f"{system}: {category}")

        if detailed_objectives:
            lines.append("Objectives: " + " | ".join(detailed_objectives))

        if not lines:
            lines.append(self._state.get("last_refresh_summary", "No BGS objectives parsed yet."))

        return [("BGS Objectives", "\n".join(lines))]

    def _refresh_state(self) -> bool:
        sheet_url = str(self.settings.get("sheet_url", "") or "").strip()
        gid_override = str(self.settings.get("sheet_gid", "") or "").strip()
        parser_mode = str(self.settings.get("parser_mode", "lavignys_legion_sheet") or "lavignys_legion_sheet")

        if not sheet_url:
            self._state.update(
                {
                    "configured": False,
                    "last_error": "No spreadsheet URL configured.",
                    "last_refresh_summary": "BGS Objectives is waiting for a spreadsheet URL.",
                }
            )
            return False

        try:
            export_url, spreadsheet_id, gid = self._build_export_url(sheet_url, gid_override)
            csv_text = self._fetch_text(export_url)
            rows = self._parse_csv(csv_text)
            parsed = self._parse_rows(rows, parser_mode)
            parsed["configured"] = True
            parsed["source"] = {
                "sheet_url": sheet_url,
                "spreadsheet_id": spreadsheet_id,
                "gid": gid,
                "export_url": export_url,
                "parser_mode": parser_mode,
            }
            parsed["last_error"] = None
            parsed["last_refresh_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            parsed["last_refresh_summary"] = self._build_refresh_summary(parsed)
            self._state.update(parsed)
            return True
        except Exception as exc:
            self._state.update(
                {
                    "configured": True,
                    "last_error": f"Could not refresh BGS objectives: {exc}",
                    "last_refresh_summary": "Refresh failed.",
                }
            )
            return False

    def _build_refresh_summary(self, parsed: dict[str, Any]) -> str:
        first_priority = parsed.get("first_priority", [])
        second_priority = parsed.get("second_priority", [])
        objectives = parsed.get("objectives", [])
        return (
            f"BGS objectives refreshed successfully: {len(objectives)} objectives, "
            f"{len(first_priority)} first-priority systems, and {len(second_priority)} second-priority systems."
        )

    def _build_export_url(self, sheet_url: str, gid_override: str) -> tuple[str, str, str]:
        parsed = urllib.parse.urlparse(sheet_url)
        match = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", parsed.path)
        if not match:
            raise ValueError("Could not extract spreadsheet ID from the configured URL")
        spreadsheet_id = match.group(1)

        query = urllib.parse.parse_qs(parsed.query)
        gid = gid_override or (query.get("gid", [""])[0]) or "0"

        export_url = (
            f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/export?format=csv&gid={urllib.parse.quote(gid)}"
        )
        return export_url, spreadsheet_id, gid

    def _fetch_text(self, url: str) -> str:
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "COVAS-NEXT-BGS-Objectives/0.1",
                "Accept": "text/csv,text/plain;q=0.9,*/*;q=0.1",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                return response.read().decode(charset, errors="replace")
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code} while reading spreadsheet export") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Network error while reading spreadsheet export: {exc.reason}") from exc

    def _parse_csv(self, csv_text: str) -> list[list[str]]:
        reader = csv.reader(io.StringIO(csv_text))
        return [[cell.strip() for cell in row] for row in reader]

    def _parse_rows(self, rows: list[list[str]], parser_mode: str) -> dict[str, Any]:
        if parser_mode != "lavignys_legion_sheet":
            raise ValueError(f"Unsupported parser mode: {parser_mode}")

        flat_lines = self._flatten_rows(rows)
        briefing_date = self._extract_briefing_date(flat_lines)
        first_priority, second_priority = self._extract_priority_lists(flat_lines)
        objectives = self._extract_objectives(flat_lines)

        return {
            "briefing_date": briefing_date,
            "first_priority": first_priority,
            "second_priority": second_priority,
            "objectives": objectives,
            "raw_rows": rows[:50],
        }

    def _flatten_rows(self, rows: list[list[str]]) -> list[str]:
        lines: list[str] = []
        for row in rows:
            for cell in row:
                text = self._normalize_text(cell)
                if text:
                    lines.extend([part.strip() for part in text.splitlines() if part.strip()])
        return lines

    def _normalize_text(self, text: str) -> str:
        text = text.replace("\r", "")
        text = text.replace("\xa0", " ")
        return text.strip()

    def _extract_briefing_date(self, lines: list[str]) -> str | None:
        date_pattern = re.compile(r"\b([A-Z][a-z]+\s+\d{1,2},\s+33\d{2})\b")
        for line in lines:
            match = date_pattern.search(line)
            if match:
                return match.group(1)
        return None

    def _extract_priority_lists(self, lines: list[str]) -> tuple[list[str], list[str]]:
        first_priority: list[str] = []
        second_priority: list[str] = []
        current: str | None = None

        for raw_line in lines:
            line = raw_line.strip()
            lowered = line.lower()
            if "system priorities" in lowered:
                current = None
                continue
            if "first priority" in lowered:
                current = "first"
                continue
            if "second priority" in lowered:
                current = "second"
                continue
            if lowered.startswith("generated objectives") or lowered.startswith("objectives"):
                current = None
                continue
            if line.startswith(":") or line.startswith("@"):
                continue

            cleaned = self._clean_system_name(line)
            if not cleaned:
                continue

            if current == "first":
                self._append_unique(first_priority, cleaned)
            elif current == "second":
                self._append_unique(second_priority, cleaned)

        return first_priority, second_priority

    def _extract_objectives(self, lines: list[str]) -> list[dict[str, Any]]:
        objectives: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()

        war_pattern = re.compile(
            r"(?:Support|Fight for)\s+\*\*(?P<faction>.+?)\*\*\s+in\s+__?(?P<system>.+?)__?\s+in their\s+(?P<category>war|election)\s+against\s+\*(?P<enemy>.+?)\*",
            re.IGNORECASE,
        )
        influence_pattern = re.compile(
            r"Raise the influence of\s+\*\*(?P<faction>.+?)\*\*\s+in\s+__?(?P<system>.+?)__?\s+by\s+(?P<instructions>.+)",
            re.IGNORECASE,
        )

        for raw_line in lines:
            line = raw_line.strip()
            war_match = war_pattern.search(line)
            if war_match:
                system = self._clean_system_name(war_match.group("system"))
                key = ("war", system)
                if system and key not in seen:
                    seen.add(key)
                    objectives.append(
                        {
                            "system": system,
                            "category": "war",
                            "faction": war_match.group("faction").strip(),
                            "opponent": war_match.group("enemy").strip(),
                            "instructions": line,
                        }
                    )
                continue

            influence_match = influence_pattern.search(line)
            if influence_match:
                system = self._clean_system_name(influence_match.group("system"))
                key = ("influence", system)
                if system and key not in seen:
                    seen.add(key)
                    objectives.append(
                        {
                            "system": system,
                            "category": "influence",
                            "faction": influence_match.group("faction").strip(),
                            "instructions": influence_match.group("instructions").strip(),
                        }
                    )

        return objectives

    def _clean_system_name(self, text: str) -> str:
        text = text.strip()
        text = re.sub(r"^:+[a-zA-Z0-9_+-]+:", "", text).strip()
        text = re.sub(r"^\*+|\*+$", "", text).strip()
        text = re.sub(r"^_+|_+$", "", text).strip()
        text = re.sub(r"\s+", " ", text)

        if not text:
            return ""
        if len(text) > 80:
            return ""
        if any(marker in text.lower() for marker in ["priority", "objective", "summary", "legend", "tracking spreadsheet"]):
            return ""
        return text

    def _append_unique(self, items: list[str], value: str):
        if value not in items:
            items.append(value)
