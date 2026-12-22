# Marrow

Marrow keeps append-only readings from unattended field stations safe on small disks, squeezes them into compact
archives, and brings those archives home to a hub whenever the radio link allows it. It was written for a network of
snow-depth and creep sensors, but nothing in the daemon knows what a reading means: a payload is bytes.

The daemon and the command line tool are Python. The dashboard under `web/` is TypeScript and talks to the daemon
over a small JSON interface.

## Vocabulary

| Word | What it is |
|---|---|
| frame | one reading, with a sequence number and a checksum |
| strand | a file of frames in the order they were written |
| ossicle | a compressed file made from several finished strands of one station |
| tombstone | a frame that says "treat frame N as deleted" |
| splint | a lease file that marks a data directory as being worked on |
| graft | copying ossicles from a station to the hub |
| station | a machine in the field that records strands |
| hub | the machine that collects ossicles; one hub serves many stations |

## Quick start

You need Python 3.11 or newer and roughly 200 MB of free disk for the sample data.

```
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/marrow serve --root ./var
```

In a second terminal, write a few sample frames and look at them:

```
.venv/bin/marrow sample --station low-saddle --count 500
.venv/bin/marrow tail low-saddle
```

The dashboard is optional:

```
cd web && npm install && npm run dev
```

## Commands

| Command | What it does |
|---|---|
| `marrow serve` | run the daemon: accept local frames, compact in the background, answer HTTP |
| `marrow tail STATION` | print the last frames of a station |
| `marrow compact [--dry-run]` | run one compaction now; with `--dry-run` only print the plan |
| `marrow graft` | on a hub: fetch new ossicles from all configured stations once, then exit |
| `marrow bury STATION SEQ` | write a tombstone for one frame |
| `marrow doctor` | print a diagnosis of the data directory; please attach its output to bug reports |
| `marrow sample` | write generated frames, for trying things out |

Every command exits with the code of the error class it ran into; see `marrow/errors.py`.

## How data moves

1. The recorder process on a station hands payloads to the daemon, which appends them to the open strand.
2. When a strand is full it is closed and a new one is opened.
3. Compaction turns closed strands into ossicles. The original strands are set aside and removed by a later run.
4. The hub connects to each station in turn and grafts the ossicles it does not have yet. Stations never open a
   connection to the hub.

Deleting a reading does not rewrite anything on the spot. `marrow bury` appends a tombstone, readers hide the buried
frame from then on, and compaction drops it for good later. Tombstones are honoured for 30 days, so that a hub that
was offline still learns about the deletion.

## Configuration

Defaults are listed with comments in `config/marrow.default.toml`. Copy the parts you want to change to
`/etc/marrow/marrow.toml`. Settings can also come from the environment, which is what the compose file in `deploy/`
does.

## What Marrow does not do

- It does not look inside payloads and cannot search them.
- It has no user accounts. Whoever can reach the port can read the frames.
- It does not try to keep station clocks right; it only marks frames recorded while the clock was off.

## Repository layout

```
marrow/        the daemon and the command line tool
web/           the dashboard
config/        annotated default configuration
deploy/        compose file for one station and one hub
adr/           architecture decision records
design/        older design notes, kept for the reasoning
tests/         checks, run with `just check`
```

## Licence

The Python packages are available under MPL-2.0. The dashboard in `web/` has its own licence file next to its
`package.json`.
