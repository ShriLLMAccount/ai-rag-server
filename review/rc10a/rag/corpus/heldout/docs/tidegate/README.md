# Tidegate

Tidegate is the berth planning tool of the Kharrow Isles Ferry Trust. It reads the sailings of one day, looks up the tide and decides which vessel may use which berth at which time.

Current version: 2.3.0

## Requirements

- Python 3.11 or newer
- A tide table for the current year in `data/tides/`
- No database is needed; plans are written as JSON files

## Quick start

```
python -m tidegate.cli plan --date 2025-07-14
python -m tidegate.cli check --date 2025-07-14
```

`plan` writes the file `plans/<date>.json`. `check` only reads an existing plan and reports conflicts; it never changes a file.

## Configuration

Settings are read from `config.json`. Set the environment variable `TIDEGATE_CONFIG` to use another file. Command line options win over the file.

## Rules used by the planner

1. The depth at the berth plus the height of tide must be at least the draught of the vessel plus the clearance `under_keel_clearance_m`.
2. Two sailings at the same berth need a gap of `turnaround_minutes`.
3. Freight never uses a passenger berth.

## Parts

| Path | Purpose |
|---|---|
| `tidegate/scheduler.py` | assigns berths |
| `tidegate/tides.py` | tide heights between high and low water |
| `tidegate/retry.py` | repeats failed calls to the tide service |
| `tidegate/cli.py` | command line |
| `web/boardClient.js` | departure screen in the waiting halls |

## Limits

Tidegate does not know the weather. It does not replace the decision of the captain. It has no user accounts, so do not open the port to the internet.
