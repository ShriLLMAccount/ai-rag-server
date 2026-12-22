# Deployment guide

> **Status:** experimental release candidate. Tested in a cloud development container only; it
> has **not** been deployed on the target hardware. Do not expose it to the public internet.
> All hostnames and addresses in this document are fictional placeholders.

## 1. Target and resource budget

| Item | Target |
|---|---|
| Host | 2015 MacBook Pro, 4 cores, 16 GB RAM, Debian 13, no GPU required |
| Core application | ≤ ~6 GB RAM (`mem_limit: 6g` in `compose.yaml`) |
| Coding workspace / sandbox | ≤ ~6 GB RAM (`sandbox.max_memory_mb = 6144`, one run at a time by default) |
| Inference | Off-host (notebook workers, a second machine) or a small local model |

Measured in the development container (not the MacBook): the application process used about
75 MB RSS idle and ~110 MB peak during the browser test. Physical-hardware measurements are
listed in `docs/HARDWARE_VALIDATION_REQUIRED.md`.

## 2. Option A — Docker Compose (recommended)

Install Docker Engine and the Compose plugin from Debian's packages or Docker's signed apt
repository. Do not use `curl … | sh` installers.

```bash
git clone <your fork or this repository> airag && cd airag
cp .env.example .env                    # edit; keep private (git-ignored)
sudo install -d -o 1000 -g 1000 -m 700 /srv/airag-data   # = AIRAG_HOST_DATA_DIR in .env
docker compose build
```

Create the first administrator (there are no default credentials):

```bash
docker compose run --rm app user create --admin <username>
```

Start it:

```bash
docker compose up -d
docker compose ps        # app should become "healthy"
```

Open `http://127.0.0.1:8080` **on the host** (or through an SSH tunnel:
`ssh -L 8080:127.0.0.1:8080 <you>@<host>`). Both ports are published on `127.0.0.1` only.

The container runs as uid 1000 with a read-only root filesystem, all capabilities dropped,
`no-new-privileges`, and an init process. Data is only written under `AIRAG_HOST_DATA_DIR`.

### Configuration

* Environment variables `AIRAG_*` (see `.env.example`) override the TOML file.
* For a TOML file, copy `configuration/airag.toml.example` to `configuration/airag.local.toml`
  (git-ignored) and set `AIRAG_CONFIG=/config/airag.local.toml` in `.env`. The `configuration/`
  directory is mounted read-only at `/config`.
* Providers: copy `configuration/providers.toml.example`, review every `approved_classifications`
  entry, and set `AIRAG_PROVIDERS_FILE=/config/providers.local.toml`; or add providers in
  Admin → Providers. API keys are referenced as `env:NAME` and set in `.env`.

### Optional: isolated code execution

Execution is disabled by default. Read `docs/SECURITY_MODEL.md` first: the sandbox broker has
access to the Docker socket, which is **root-equivalent on the host**.

```bash
docker build -t airag-sandbox:latest sandbox/
# in .env: AIRAG_SANDBOX_BACKEND=broker, AIRAG_SANDBOX_BROKER_TOKEN=<48+ random chars>,
#          DOCKER_GID=$(getent group docker | cut -d: -f3)
docker compose --profile sandbox up -d
```

Each run gets a fresh container: no network, read-only root filesystem, all capabilities
dropped, uid 1000, `.git` mounted read-only, CPU/memory/pids/time limits. Model-requested
commands wait for your approval. Consider a rootless Docker daemon or gVisor (`runsc`) for a
stronger boundary.

## 3. Option B — virtualenv + systemd (no containers)

```bash
sudo useradd --system --home /srv/airag --create-home --shell /usr/sbin/nologin airag
sudo -u airag python3 -m venv /srv/airag/venv
sudo -u airag /srv/airag/venv/bin/pip install /path/to/checkout
sudo -u airag env AIRAG_DATA_DIR=/srv/airag/data /srv/airag/venv/bin/airag user create --admin <username>
```

Example unit (`/etc/systemd/system/airag.service`):

```ini
[Unit]
Description=ai-rag-server (experimental)
After=network-online.target

[Service]
User=airag
Environment=AIRAG_DATA_DIR=/srv/airag/data
Environment=AIRAG_STATIC_DIR=/path/to/checkout/frontend/static
ExecStart=/srv/airag/venv/bin/airag serve
Restart=on-failure
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/srv/airag/data
PrivateTmp=true
MemoryMax=6G

[Install]
WantedBy=multi-user.target
```

Code execution needs the sandbox broker and Docker; leave it disabled in this mode unless you
run the broker separately (`airag sandbox-broker`).

## 4. Backups and restore

Backups are WAL-consistent (SQLite online backup API) and include a manifest with SHA-256
checksums. They can be taken while the application runs.

```bash
docker compose exec app airag backup create            # -> /data/backups/airag-<timestamp>.tar.gz
docker compose exec app airag backup verify /data/backups/<file>.tar.gz
```

Copy backups off the host; they contain conversations, documents and workspaces (mode 0600).

Restore into a **stopped** deployment:

```bash
docker compose down
docker compose run --rm --no-deps app backup restore /data/backups/<file>.tar.gz --target-dir /data --force
docker compose up -d
```

Existing files are moved to `pre-restore-<timestamp>/`, never deleted. Restore refuses to run
while a database write-ahead log is active. Test a restore periodically.

## 5. Remote access (decide deliberately; nothing is set up for you)

The application has its own authentication, CSRF protection, rate limiting and security headers,
but it is experimental software. Prefer **private** access:

* **SSH port forwarding** — nothing exposed.
* **Tailscale** (or another WireGuard mesh) — bind nothing publicly; reach `127.0.0.1:8080`
  through `tailscale serve` or a reverse proxy listening on the tailnet interface only.
* **Cloudflare Tunnel + Cloudflare Access** — if you need browser access from anywhere. Put an
  Access policy (your identity only) in front of the UI hostname; the application login stays
  enabled. Store the tunnel token as a Docker secret, never in the repository.

When a reverse proxy or tunnel terminates TLS in front of the app, set in `.env`:

```
AIRAG_PUBLIC_BASE_URL=https://airag.example.invalid
AIRAG_SECURE_COOKIES=true
AIRAG_TRUSTED_PROXIES=<proxy address or CIDR>
```

`AIRAG_TRUSTED_PROXIES` matters beyond cookies. The application takes the client address for **login
throttling** and the **audit log** from the connection; behind a tunnel or reverse proxy on the same machine
that address is always the proxy's, so without this setting every visitor shares one failure counter and one
address in the audit log. Set it to the address the proxy connects from — `127.0.0.1/32` for a proxy or
`cloudflared` running on the host, the compose network's subnet (`docker network inspect airag_default`) for
one running as a container — and only that: the first untrusted address in `X-Forwarded-For` is then used as
the client. The server prints a warning at start-up if `AIRAG_PUBLIC_BASE_URL` is set and this is empty.
Failed logins are counted per (username, client address), with a higher ceiling per username overall.

The UI only answers requests whose `Host` header is `localhost`, `127.0.0.1`, `::1` or the host
of `AIRAG_PUBLIC_BASE_URL`; anything else gets `400 invalid Host header`. This blocks DNS
rebinding (a web page re-pointing its own name at your loopback address). If you browse to the
app under another name — a tailnet name, a LAN name behind a proxy — add it:
`AIRAG_ALLOWED_HOSTS=airag.tailnet.example.invalid` (comma-separated, no scheme or port). The
worker listener is not affected; it authenticates every request with a token.

### Exposing only the worker API (for notebook workers)

Notebook workers connect **outbound** to the worker API (port 8081). If you expose it, expose
**only** that listener, through TLS, on a separate hostname (e.g. `workers.example.invalid`),
and set `AIRAG_REQUIRE_HTTPS_FOR_WORKERS=true`. The worker API accepts only enrollment and
worker tokens; the UI is not served on it. Revoke enrollment tokens and workers you no longer
need (Admin → Workers).

## 6. Operations

* **Health:** `GET /healthz` (no data beyond `ok` and version). Admin → Status shows memory,
  load, storage, provider health, queues, indexing and recent errors.
* **Logs:** JSON lines on stderr (`docker compose logs app`). Prompts and message content are not
  logged unless `log_prompts = true` (not recommended). Secrets are redacted.
* **Audit log:** Admin → Audit (logins, provider changes, patch decisions, executions, git
  operations, worker enrollment).
* **Upgrades:** take a backup, `git pull`, `docker compose build`, `docker compose up -d`.
  Database migrations are forward-only and checksummed; they run at startup.
* **After an upgrade from 0.1.0rc3 or older, update every project's index once** (Code → Index → *Update index*, or the
  command below). Documents are rebuilt one by one, search keeps working meanwhile, and an interrupted run continues where
  it stopped. Until then the interface says that the index is old. This matters beyond quality: older versions stored
  parts of long private keys in the index. RC4 removes such parts from everything it reads, but only the rebuild removes
  them from the database. Backups made before still contain them. With a provider for embeddings, the rebuild sends all
  document text to it again.
* **Re-index:** `docker compose exec app airag reindex [--project <id>] [--force]`.

## 7. What not to do

* Do not publish ports on `0.0.0.0` or forward them from a router.
* Do not commit `.env`, provider keys, tunnel tokens, data directories or backups.
* Do not approve `private`/`sensitive` data for cloud or notebook providers unless you accept
  that it leaves your hardware.
* Do not enable sandbox networking unless a specific task needs it, and turn it off again.
