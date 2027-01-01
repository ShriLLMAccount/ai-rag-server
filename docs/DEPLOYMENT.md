# Deployment: remote access and details

> **Status:** experimental release candidate. Tested in containers and on GitHub's x86-64 and ARM64 runners; it
> has **not** been deployed on the target hardware. Do not expose it to the public internet.
> All hostnames and addresses in this document are fictional placeholders.

Installation, first start, checklists and troubleshooting are in the [deployment guide](rc7/DEPLOYMENT_GUIDE.md). This page has what goes beyond it: the parts behind `./airagctl`, and remote access.

## 1. Target and resource budget

| Item | Target |
|---|---|
| Host | 2015 MacBook Pro, 4 cores, 16 GB RAM, Debian 13, no GPU required |
| Core application | limit 6 GB (`AIRAG_MEM_LIMIT`), really used far less: [measurements](rc7/RESOURCE_BENCHMARKS.md) |
| Sandbox | one run at a time by default; `airagctl init` allows a command a quarter of the memory |
| Inference | Off-host (notebook workers, a second machine) or a small local model |

What was run on which kind of machine: [hardware compatibility](rc7/HARDWARE_COMPATIBILITY.md). Physical machines: [HARDWARE_VALIDATION_REQUIRED.md](HARDWARE_VALIDATION_REQUIRED.md).

## 2. Docker Compose (recommended)

`./airagctl` runs ordinary commands of Docker Compose; `./airagctl --dry-run start` prints them. Without it: the first lines of `compose.yaml`.

The container runs as `AIRAG_UID` with a read-only root file system, all capabilities dropped, `no-new-privileges`, and an init process. Data is only written under `AIRAG_HOST_DATA_DIR`. Both ports are published on `127.0.0.1` only.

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
access to the Docker socket, which is **root-equivalent on the host**. `./airagctl init --sandbox` writes the settings;
for an existing `.env` take the block from `.env.example`. `./airagctl build` and `start` then include it.

Each run gets a fresh container: no network, read-only root filesystem, all capabilities
dropped, the user of the application, `.git` mounted read-only, CPU/memory/pids/time limits. Model-requested
commands wait for your approval. Consider a rootless Docker daemon or gVisor (`runsc`) for a
stronger boundary.

## 3. Virtual environment and systemd (no containers)

See "Without Docker" in the [deployment guide](rc7/DEPLOYMENT_GUIDE.md) and `deploy/systemd/`. Code execution needs the sandbox broker and Docker; leave it disabled in this mode unless you
run the broker separately (`airag sandbox-broker`).

## 4. Backups and restore

`./airagctl backup`, `export-backup`, `restore`: [backup and recovery](rc7/BACKUP_AND_RECOVERY.md). Upgrades: [upgrade and rollback](rc7/UPGRADE_AND_ROLLBACK.md).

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
address in the audit log. Set it to the address that the application sees — and only that. With Docker
Compose this is an address of the compose network, also for a proxy or `cloudflared` on the host, whose connections arrive from the network's
gateway: use the subnet that `docker network inspect -f '{{(index .IPAM.Config 0).Subnet}}' airag_default` prints. Without Docker it is
`127.0.0.1/32`. To check it, sign in with a wrong password and look at the address in Admin → Audit: the first untrusted address in `X-Forwarded-For` is then used as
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

* **Day to day:** [operational runbook](rc7/OPERATIONAL_RUNBOOK.md), with what the messages mean and what happens after an interruption.
* **Health:** `GET /healthz` (no data beyond `ok` and version; 503 when the database cannot be read); `GET /readyz` for monitoring, 503 also when nothing can be stored. Admin → Status shows memory,
  load, storage, backups, what needs attention, provider health, queues, indexing and recent errors.
* **Logs:** JSON lines on stderr (`docker compose logs app`). Prompts and message content are not
  logged unless `log_prompts = true` (not recommended). Secrets are redacted.
* **Audit log:** Admin → Audit (logins, provider changes, patch decisions, executions, git
  operations, worker enrollment).
* **Upgrades:** `git pull`, `./airagctl upgrade`. Database migrations are forward-only and checksummed; they are made on a copy after a verified backup.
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
