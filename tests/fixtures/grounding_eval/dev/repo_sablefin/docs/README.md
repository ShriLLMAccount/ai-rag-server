# Sablefin

Sablefin keeps readings from moored instruments safe on a small board with a poor uplink and forwards them in batches
once the shore station can be reached. It is a single process, writes to one directory and needs no database server.

It was written for the buoys of the Farrow Bank array, where the radio link is down for hours at a time and power can
disappear without warning. If your instruments have a reliable network, you probably do not need it.

## What it does

* `sablefin append` (or the Python API) hands a reading to the *spool*, an append-only set of segment files.
* A background loop, the *relay*, takes batches from the spool and sends them to a shore station.
* A segment is deleted only after the shore station has acknowledged every reading in it.
* Optionally a second, best-effort copy goes to a *mirror*. The mirror never holds up the main relay.

## Installing

Sablefin needs Python 3.12 or newer and has no compiled dependencies.

    python -m pip install ./sablefin
    sudo install -d -o sablefin /var/lib/sablefin/spool
    sudo cp config/sablefin.toml /etc/sablefin/sablefin.toml

A unit file for systemd is in `contrib/`; it restarts the process unless the exit status says that a person has to look
at it (see `EXIT_CODES` in `src/sablefin/cli.py`).

## Quick start

    echo '{"probe": "T-04", "celsius": 7.31}' | sablefin append
    sablefin status
    sablefin run --set relay.profile=petrel-lab

`status` prints the number of sealed segments, the size of the open one and the time of the last acknowledgement.

## Where settings come from

Built-in defaults are read first, then the TOML file, then environment variables that start with `SBLF_`
(`SBLF_RELAY__BATCH_SIZE=100`; two underscores separate section and key). A `--set section.key=value` argument is
applied last and therefore beats everything else. It may be repeated.

The file is looked up at `/etc/sablefin/sablefin.toml` and then at `~/.config/sablefin.toml`; the first one found is
used, they are not merged. Unknown keys are an error on purpose: a typo in a buoy that is 40 km out is expensive.

## Behaviour worth knowing

| Situation | What happens |
|---|---|
| No uplink | Readings pile up in the spool; the relay keeps trying |
| Shore station rejects a batch as malformed | The process stops with a non-zero status, nothing is deleted |
| Shore station does not answer | After 11 failed attempts the relay puts the batch back and waits for the next flush |
| Mirror does not answer | The copy is dropped after a few attempts and counted in `status` |
| Power loss | At most the readings since the last fsync are lost |

A small HTTP endpoint for the buoy controller is available when `health.enabled` is true. It listens on port 8417
unless configured otherwise and returns a JSON object with the spool depth, the age of the last acknowledgement and
the running version.

## Damaged segments

Quarantined files are never removed automatically. Look at them with `sablefin quarantine list`, copy what you need and
free the space with `sablefin quarantine purge`. They do not count towards the segment limit.

## Repository layout

    src/sablefin/settings.py   defaults, file and environment handling
    src/sablefin/spool.py      segment files, sealing, checksums
    src/sablefin/relay.py      batches, acknowledgements, mirror
    src/sablefin/backoff.py    pauses between attempts
    src/sablefin/errors.py     exceptions and their codes
    src/sablefin/cli.py        command line and exit statuses
    config/                    example settings and the relay profiles
    notes/                     design notes, some of them superseded
    tests/                     run with `python -m pytest`; files are called `check_*.py`

## Contributing

Please open an issue before a larger change. Every change to the segment format needs a design note and a test that
reads files written by the previous release. Code is formatted with a line length of 110.
