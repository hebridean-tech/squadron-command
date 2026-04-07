# BGS Objectives

A COVAS:NEXT plugin that imports BGS objectives and target systems from a configurable Google Sheet and exposes them to the in-app AI as status context.

## What it does

- adds a plugin settings panel inside COVAS:NEXT
- accepts a Google Sheets URL and optional tab `gid`
- fetches a CSV export of the selected sheet tab
- parses BGS priorities and objectives
- injects current priorities and targets into COVAS:NEXT AI context
- provides a manual refresh action: `refresh_bgs_objectives`

## Current status

This is an early public version.

Right now it is optimized for the Lavigny's Legion BGS sheet format and similar layouts. The architecture is intentionally generic so additional parser modes can be added for other squadrons.

## Current features

- configurable spreadsheet URL
- configurable tab `gid`
- auto-refresh on chat start
- optional inclusion in AI status context
- status output for:
  - briefing date
  - last refreshed time
  - first-priority systems
  - second-priority systems
  - war targets
  - influence targets
  - per-system objective summaries

## Installation

### Linux Flatpak install path

Copy this plugin folder into:

```text
~/.var/app/com.covasnext.ui/data/com.covas-next.ui/plugins/BgsObjectives/
```

### Expected plugin contents

```text
BgsObjectives/
├── BgsObjectives.py
├── manifest.json
└── __init__.py
```

Then restart COVAS:NEXT.

## Configuration

In the plugin settings UI, set:

- **Spreadsheet URL**: full Google Sheets URL
- **Tab GID**: optional override if you want a specific tab
- **Parser Mode**: currently `Lavigny's Legion sheet format`
- **Auto refresh on chat start**: optional
- **Include imported objectives in AI status context**: optional

## How it works

The plugin reads the configured Google Sheet, parses target systems and objectives, and injects a compact BGS status block into the AI context.

That means prompts like these can be answered directly by COVAS:NEXT after refresh:

- "What systems are at war?"
- "What are today's first-priority systems?"
- "What is happening in Miphifa?"

## Notes on Google Sheets access

The plugin currently uses a Google Sheets CSV export URL derived from the provided sheet URL and `gid`.

This works best when the sheet or tab is accessible for export without additional authentication barriers.

## Roadmap

- improve parser robustness for more sheet layouts
- add more parser modes for other squadrons
- confirm Windows plugin path and installation flow
- add a packaged release artifact
- optionally support manual text import or Discord-source fallback

## Development

The core plugin files are plain Python plus a COVAS:NEXT plugin manifest. No Linux-specific code is required for the current implementation.

## License

TBD
