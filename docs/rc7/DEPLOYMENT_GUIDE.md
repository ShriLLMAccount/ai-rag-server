# Deployment guide

From an empty machine to a running, private installation. Everything is done with `./airagctl`, a shell script in the checkout; [OPERATIONAL_RUNBOOK.md](OPERATIONAL_RUNBOOK.md) is for the time after.
Remote access and reverse proxies: [../DEPLOYMENT.md](../DEPLOYMENT.md), section 5.

**State of the evidence:** these steps ran in containers and on GitHub's x86-64 and ARM64 machines, not on a physical laptop. See [HARDWARE_COMPATIBILITY.md](HARDWARE_COMPATIBILITY.md).

## What you need

* 64-bit Linux on x86-64 or ARM64, 2 processors, 2 GB of memory. No GPU, no desktop.
* Free disk: 10 GB for the images and their build, and four times the data that you expect: the data itself, a week of backups, and room for a restore. How to calculate it: [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md#how-a-backup-is-made).
* Docker Engine 24 or newer with the plugins Compose (2.24 or newer) and Buildx, and Git. From Docker's signed repository: `docker-ce`, `docker-compose-plugin`, `docker-buildx-plugin`. Debian has packages of its own with other
  names; `./airagctl preflight` says what is missing. `airagctl` never installs anything itself.
* Internet for the first build (base image, Python packages, Debian packages). After that the application runs without.

| Profile | For | Memory limit | Processors | Sandbox |
|---|---|---|---|---|
| `minimal` | 2 processors, 2 to 4 GB | 2 GB, or what the machine has less 768 MB | up to 2 | not offered: one command in it may use 2 GB more |
| `standard` | 4 processors, 6 GB or more | 60 % of the memory, at most 6 GB | all but one, at most 4 | optional |
| `expanded` | larger machines | 75 % of the memory | no limit | optional |

The limits are ceilings, not needs; [RESOURCE_BENCHMARKS.md](RESOURCE_BENCHMARKS.md) has what was really used. A language model on the same machine needs its own memory in addition.

## First installation

```bash
git clone <this repository> ai-rag-server && cd ai-rag-server
./airagctl preflight                     # what is missing; changes nothing
./airagctl init --profile standard       # writes .env for this machine; --data-dir, --uid, --ui-port … are possible
sudo install -d -o <uid> -g <gid> -m 700 /srv/airag-data     # only if init says so, with its numbers
./airagctl build                         # a few minutes; downloads packages
./airagctl create-admin <name>           # asks for a password; there is no default account
./airagctl start                         # waits until the application is healthy
```

Open `http://127.0.0.1:8080` on that machine, or from another one through `ssh -L 8080:127.0.0.1:8080 <you>@<machine>`. The ports are published on 127.0.0.1 only; nothing is reachable from the network.

`--dry-run` before any command shows what it would do. `init` never changes an existing `.env`, `build` and `start` can be repeated. A command that takes longer goes on when the SSH connection drops, except `build`, which can
be repeated; `restore`, `upgrade` and `rollback` also write what they say to `.airagctl/last.log`.

Then:

0. Keep a private copy of `.env`, and write down the commit (`git rev-parse HEAD`).
1. Admin → Providers: add a provider, and approve it only for the data that it may see. The built-in *Simulated* provider needs nothing and is good for a first test.
2. `./airagctl backup`, then copy it to another machine ([BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md)). Do this once now, not when you need it.
3. Daily backups: `deploy/systemd/airag-backup.*`; the first lines of the files say how.

### With the sandbox

The sandbox runs generated code and tests in containers without network. Its broker needs the Docker socket, which is as powerful as root on this machine: read [../SECURITY_MODEL.md](../SECURITY_MODEL.md) first. Then use
`./airagctl init --sandbox` (it makes the token and finds the Docker group), and `build` and `start` as above. For an existing `.env`, copy the block "Optional sandboxed code execution" from `.env.example`.

## Settings

`.env` holds everything about this machine; `.env.example` explains every variable. Larger settings go into a TOML file: copy `configuration/airag.toml.example` to `configuration/airag.local.toml` and set
`AIRAG_CONFIG=/config/airag.local.toml`. After a change: `./airagctl check-config && ./airagctl restart`. Neither file is in a backup; keep a private copy of both.

Write every line of `.env` as `NAME=value`. Compose would also accept `NAME: value` and variables in paths; `airagctl` refuses such lines, so that both never understand something different.

**A second installation** on the same machine needs its own checkout and, in its `.env`, its own `COMPOSE_PROJECT_NAME`, `AIRAG_IMAGE`, `AIRAG_HOST_DATA_DIR` and ports. Without that `airagctl` refuses to work, because it would
replace the containers of the first.

## Checklist: a 16 GB Intel laptop with headless Debian

Written for the first real machine: a laptop from 2015 with 4 cores and 16 GB, Debian 13 without a desktop, used over SSH. **None of this ran on it yet.**

- [ ] Debian is up to date, `openssh-server` works with keys, the clock is synchronised (`timedatectl`).
- [ ] The lid: `HandleLidSwitch=ignore` and `HandleLidSwitchExternalPower=ignore` in `/etc/systemd/logind.conf`, or closing it suspends the server. `preflight` warns about it.
- [ ] Power: on mains; in the firmware or with a scheduled wake decide what happens after a power cut. A laptop does not start by itself after one.
- [ ] Docker starts with the machine: `systemctl is-enabled docker`.
- [ ] Your user may use Docker. Membership in the group `docker` is as powerful as root; rootless Docker was not tested, and the owner of the data directory is a different number there.
- [ ] Free disk: at least 30 GB, more with much data (see above). Encrypt the disk if the laptop could be stolen, and remember that somebody then has to type the password after each restart.
- [ ] `./airagctl preflight` says "This machine is suitable".
- [ ] `./airagctl init --profile standard`: about 6 GB for the application, 10 GB stay for the system, the sandbox and other programs. With the sandbox: `--sandbox`.
- [ ] `build`, `create-admin`, `start` as above. Note how long `build` and `start` take.
- [ ] Sign in through an SSH tunnel; send a message to the simulated provider; upload a document and search it.
- [ ] `./airagctl backup`, `export-backup` to another machine, and **once a real restore of it** (`./airagctl restore NAME`).
- [ ] `sudo reboot`: the application is healthy again without a command, and Admin → Status shows no problem.
- [ ] After a day: Admin → Status (memory, disk), `sensors` or `/sys/class/thermal` for the temperature under load.
- [ ] The measurements of [../HARDWARE_VALIDATION_REQUIRED.md](../HARDWARE_VALIDATION_REQUIRED.md); that page says where the results go.

## Checklist: moving to an ARM64 server or a replacement PC

The archive does not depend on the processor, the path, the user or the limits. What was tested: [MIGRATION_TEST_REPORT.md](MIGRATION_TEST_REPORT.md).

On the old machine (if there is none any more, begin with "On the new machine"):

- [ ] `./airagctl upgrade` first if the new machine will run a newer version; a backup of a newer version cannot be opened by an older one.
- [ ] Nobody works any more. `./airagctl backup`, then `./airagctl stop`: what is done after the backup is not in it.
- [ ] `./airagctl export-backup NAME /path/file`; note the SHA-256 that it prints. Encrypt it if it travels over somebody else's disk, best without a readable file in between: [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md#encryption).
- [ ] Copy `.env` and your TOML files by a private way. They contain keys, and they are not in the backup. Note `git rev-parse HEAD`.

On the new machine:

- [ ] The same commit or a newer one: `git clone`, `git checkout`.
- [ ] `./airagctl preflight`, `./airagctl init` with a profile for **this** machine. Do not copy the old `.env` over: take the provider keys, `AIRAG_CONFIG` and similar lines from it, but not the path, user, ports, limits and `DOCKER_GID`.
- [ ] The data directory exists, if `init` could not make it. `./airagctl build`. Images are not moved between architectures; they are built.
- [ ] Compare the SHA-256, then `./airagctl restore /path/file` and `./airagctl start`. Do not create an administrator; the accounts come with the data.
- [ ] `./airagctl reconcile`. This machine cannot know what was decided and used after the backup, so nothing leaves your own network until you have confirmed it: look at the accounts at the providers, enter what was used since, compare Admin → Providers and Users, then `./airagctl reconcile --confirm` ([why](BACKUP_AND_RECOVERY.md#how-a-restore-works)).
- [ ] `./airagctl user confirm` shows who has come back. The passwords of the backup let nobody in until you have confirmed them (`./airagctl user confirm NAME`), or set new ones: [checklist](../rc10d3a/SIGN_IN_AFTER_RECOVERY.md#for-the-operator-after-a-restore-on-another-machine). Then sign in. Admin → Users: only people who should have access, because accounts are those of the backup. Everybody has to sign in again, and workers have to be enrolled again.
- [ ] Look at the provider addresses. An address in a home network (`192.168.…`) can be another machine, or nobody, in the new network. Diagnose every provider before it is used.
- [ ] Admin → Status: what was running at the time of the backup is paused and waits for you. Nothing continues by itself.
- [ ] Backups by timer are set up on the new machine. Keep the old one until it has made its first own backup and you have checked it.

A small rented server adds: only port 22 is open, the disk is encrypted or you trust the provider with your data, and the UI stays behind the SSH tunnel or a private network.

## Without Docker

Possible, but without the sandbox and without `airagctl`; `airag` has the same backup, restore, upgrade and check commands. Python 3.11 or newer, and Git for the repository functions.

```bash
sudo useradd --system --home-dir /srv/airag --create-home --shell /usr/sbin/nologin airag
sudo git clone <this repository> /srv/airag/app
sudo python3 -m venv /srv/airag/venv
sudo /srv/airag/venv/bin/pip install --require-hashes --only-binary :all: -r /srv/airag/app/requirements.lock
sudo /srv/airag/venv/bin/pip install --no-deps /srv/airag/app
sudo install -d -o airag -g airag -m 700 /srv/airag/data
sudo -u airag env AIRAG_DATA_DIR=/srv/airag/data /srv/airag/venv/bin/airag preflight
sudo -u airag env AIRAG_DATA_DIR=/srv/airag/data /srv/airag/venv/bin/airag user create --admin <name>
sudo cp /srv/airag/app/deploy/systemd/airag.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now airag
```

The program belongs to root, and the service can write to its data only. Upgrade: `systemctl stop airag`, `git pull`, the two `pip install` lines, `airag upgrade` as the user `airag`, `systemctl start airag`.

## Troubleshooting

| What you see | Why, and what to do |
|---|---|
| `fail data directory … belongs to user …` | The directory and `AIRAG_UID` in `.env` differ. Change one of them; the message has the command |
| `fail port: 8080 is in use` | Another program or an old installation. `ss -ltnp`, or choose another `AIRAG_UI_PORT` |
| `invalid mount config … bind source path does not exist` | The data directory is missing. In a first installation: make it, with the command that `init` printed. Later: its disk is not mounted. Mount it, and do not create a new directory in its place |
| The build stops at `apt-get` or `pip` | No internet, or a proxy that inspects TLS. For the latter set `AIRAG_BUILD_CA=/path/ca.pem` in `.env`. Without a Debian mirror: `AIRAG_BUILD_ARGS="--build-arg APT_PACKAGES="`; the Git functions are then missing |
| `the application stops again right after it starts` | The lines below it are the reason. `./airagctl logs` has more; [OPERATIONAL_RUNBOOK.md](OPERATIONAL_RUNBOOK.md) lists the messages |
| "the containers of the project … belong to the installation in …" | Another checkout runs here under the same name. See "A second installation" |
| "the version in use … is older than this script" | The checkout is newer than the running version. `./airagctl upgrade` |
| "invalid Host header" in the browser | You use a name other than `localhost`. Add it to `AIRAG_ALLOWED_HOSTS` |
| The sandbox is "unavailable" | `./airagctl preflight`: usually `DOCKER_GID` after a reinstallation of Docker |
| Something else | `./airagctl diagnostics report.json` collects versions, limits, states and error messages without names, texts, addresses and keys. Read it before you send it to anybody |
