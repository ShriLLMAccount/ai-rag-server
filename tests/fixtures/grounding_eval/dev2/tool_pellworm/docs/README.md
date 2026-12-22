# Pellworm

Pellworm weighs beehives. A flat scale lies under each hive and sends weight and temperature by radio to a USB stick.
A small service on your own computer stores the readings, draws the curves and sends a mail when something looks
wrong: a swarm leaving, a hive being carried away, an empty battery.

Nothing leaves your network unless you switch on the mail alerts.

## Parts

| Part | What it is |
|---|---|
| `pellwormd` | the service: radio reception, storage, alerts, HTTP API, dashboard |
| `pellctl` | the command line tool for setup and maintenance |
| Pellworm Stick | the USB radio receiver, one per computer |
| Hive scale PW-20 | the standard scale |
| Hive scale PW-20X | the larger scale for tall hives and remote places |

One stick serves up to 24 scales. Both scale types can be mixed on the same stick.

## Requirements

* Linux with systemd
* Python 3.11 or newer
* 256 MB of free memory

## Quick start

```bash
python3 -m venv ~/pellworm && . ~/pellworm/bin/activate
pip install ./pellworm-3.4.1.tar.gz
pellctl init                 # writes config/pellwormd.yaml and creates the database
pellctl pair --slot 1        # then hold the button on the scale, see docs/troubleshooting.md
pellctl serve
```

The dashboard is then at `http://127.0.0.1:8471`. Put the scale on level ground first and the hive on top afterwards.

## Commands

| Command | Purpose |
|---|---|
| `pellctl init` | create configuration and database |
| `pellctl pair --slot N` | connect a scale to slot N |
| `pellctl scales` | list the paired scales with battery level and last report |
| `pellctl tare --slot N` | set the current weight to zero |
| `pellctl token new --scope read` | create an API token |
| `pellctl firmware push --slot N` | install new software on a scale |
| `pellctl backup` | write a copy of the database to the backup directory now |
| `pellctl doctor` | check stick, database and configuration |

## Data

Raw readings are kept for 60 days, hourly means for two years. Both can be changed in the configuration.

A PW-20 runs for up to 18 months on one set of batteries if the hive stands within easy reach of the stick.

## People

* Jorun Maltby: service and API
* Idris Fenwold: scale firmware and radio
* Tamsin Vreeland: dashboard and TypeScript client

Questions are answered in the forum at `forum.pellworm.example.invalid`, usually at the weekend. The service, the
command line tool and the client are open source under the MIT licence; the firmware is not.
