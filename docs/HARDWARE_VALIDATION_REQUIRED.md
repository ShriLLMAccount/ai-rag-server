# Hardware validation required

Install with the [deployment guide](rc7/DEPLOYMENT_GUIDE.md) and its checklist first; the checks here come after that.

Everything so far ran in a cloud development container (4 vCPU, ~15 GB RAM, Python 3.13) and on
GitHub-hosted runners, x86-64 and ARM64. **None of it establishes behaviour or performance on the target machines.** This
page lists what must be measured on real hardware, by the owner, before the platform is relied on.
Record results in [TEST_RESULTS.md](TEST_RESULTS.md) under a dated "Hardware" heading.

The project did not access, reconfigure or stress-test any physical machine.

## 0. Ground rules and pre-flight (read-only; nothing here changes the machine)

The validation must not modify unrelated operating-system settings. **Do not** change swap, sysctl values, power or
firewall settings, kernel parameters or other services to make a check pass: if a check seems to need that, stop,
record it as a finding, and decide separately. (The only setting that the deployment guide asks for is that closing the lid does not suspend the
laptop; that is a decision about the machine, made before the validation, not to pass a check.) The application writes only under its data directory
(`AIRAG_HOST_DATA_DIR`), plus the Docker images/containers/network of the `airag` compose project.

| # | Pre-flight check (read-only) | Command | Record / stop if |
|---|---|---|---|
| P1 | OS and kernel | `cat /etc/os-release; uname -r` | Debian 13 expected; record anything else |
| P2 | RAM and swap | `free -m; swapon --show` | < 12 GB free after the OS: reconsider the 6 GB app cap |
| P3 | Storage | `df -h "$(dirname "$AIRAG_HOST_DATA_DIR")"; lsblk -d -o NAME,ROTA,SIZE` | < 30 GB free, or data dir on a nearly full volume |
| P4 | CPU | `lscpu | head -20; nproc` | Record model and threads (expected: 4 cores / 8 threads) |
| P5 | Existing services and ports | `systemctl list-units --type=service --state=running; ss -ltnp | grep -E ':(8080|8081|8090)\b'` | A port in use: choose `AIRAG_UI_PORT`/`AIRAG_WORKER_PORT` instead of stopping the other service |
| P6 | Container runtime | `docker --version; docker compose version; docker info --format '{{.Rootless}} {{.CgroupVersion}}'` | Record rootless/cgroup; `docker` group membership is root-equivalent (see KNOWN_ISSUES #1) |
| P7 | Thermal sensors without installing anything | `cat /sys/class/thermal/thermal_zone*/temp` (milli-°C) | Record idle temperatures for comparison with A8 |
| P8 | **Back up what matters first** | Copy anything on this machine you cannot recreate to another device | The application does not need or touch existing data, but a mistake in the data-dir path is yours to avoid |
| P9 | Create the data directory with the right owner/mode | `./airagctl init` prints the command with the right numbers | Must be an absolute path on the volume checked in P3 |

## A. Application server — 2015 MacBook Pro, 4 cores, 16 GB, Debian 13, no GPU

| # | Check | How | Pass criterion (proposed) |
|---|---|---|---|
| A1 | Install from source | `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'` | Installs; `airag --help` works |
| A2 | Test suite on the host | `.venv/bin/python -m pytest -q -ra` (Docker tests need the sandbox image) | All pass or skips explained |
| A3 | Compose stack | [Deployment guide](rc7/DEPLOYMENT_GUIDE.md), first installation | `./airagctl status` healthy; UI only on `127.0.0.1` |
| A4 | Idle footprint | `docker stats` after 10 min idle | App < 300 MB RSS, ~0% CPU |
| A5 | Indexing and search | `AIRAG_PERF_OUT=perf-host.json .venv/bin/python -m pytest -q -s -m perf tests/perf` | Record numbers; compare with the dev-container figures in TEST_RESULTS.md |
| A6 | A real repository | Import a repository you own (ZIP or clone), index it, search it | Index completes; app stays responsive |
| A7 | Memory under load | Index a large project while chatting in another tab; watch `free -m`, swap | No swapping; within the 6 GB cap |
| A8 | Thermals | Run A5/A7 for 30 min; watch `sensors` | No sustained throttling |
| A9 | Sandbox | Build `sandbox/`, start the `sandbox` profile, run a project's tests from the Code view | Runs; network blocked; limits enforced |
| A10 | Rootless Docker or gVisor (recommended) | Configure, set `sandbox.runtime = "runsc"` for gVisor, repeat A9 and `tests/integration/test_sandbox_docker.py` | Same results |
| A11 | Backup / restore | `./airagctl backup`, `restore NAME`, `undo-restore`, with real data | Everything is there again; timing recorded |
| A12 | Restart resilience | `sudo systemctl restart docker` (or reboot) during a streamed answer | Message marked interrupted; app recovers |
| A13 | Remote access | Your chosen method (SSH / Tailscale / Cloudflare Access); set `AIRAG_ALLOWED_HOSTS` if needed | Login works only through the intended path |
| A14 | Browser test against the host | `tests/e2e/ui_walk.cjs` with `BASE=http://127.0.0.1:8080` and a test account | 19/19 steps |

| A15 | Container limits really enforced | `docker inspect airag-app-1 --format '{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}} {{.HostConfig.PidsLimit}} {{.HostConfig.ReadonlyRootfs}}'` | Memory and processors as in `.env` (`AIRAG_MEM_LIMIT`, `AIRAG_CPUS`; 0 = no limit), `512 true` |
| A16 | Simulated inference end to end (no model, no network) | Log in, open a chat with the built-in *Simulated* provider, send a message; run `docker compose exec app airag status` | Streamed answer; integrity `ok` |
| A17 | Worker protocol on the host (still simulated) | `.venv/bin/python -m pytest -q tests/integration/test_worker_e2e.py tests/integration/test_audit_rc2_faults.py -k worker` | Pass |
| A18 | First approved real provider — local only | Follow PROVIDER_COMPATIBILITY.md with a *small* llama.cpp/Ollama model on this machine, `local` locality, approve for `local_only`/`private` only | One streamed answer, one cancellation, one model listing; nothing leaves the machine (check `ss -tnp` for unexpected connections) |
| A19 | Graceful stop and hard kill | `time docker compose stop`; then `docker compose up -d`, start a streamed answer and `docker kill airag-app-1` | Stop < 15 s; after the kill the message is `interrupted` and the database integrity is `ok` (`airag status`) |
| A20 | Upgrade and rollback | [Upgrade and rollback](rc7/UPGRADE_AND_ROLLBACK.md): `./airagctl upgrade`, look around, `./airagctl rollback` | Both end with "healthy", and everything is there (RC5 and RC6 → RC7 and back were verified in containers) |
| A21 | Quota watchdog (only if the sandbox is enabled) | Run `dd if=/dev/zero of=big bs=1M count=100000` in a project with a small `sandbox.workspace_quota_mb` | Stops with status `quota`; host disk not filled |

### Rollback and removal (when you stop using the platform)

1. `./airagctl backup`, then `./airagctl export-backup NAME FILE` to another machine.
2. `./airagctl uninstall` removes containers, network and images; data and `.env` stay.
3. Remove what is left of the build: `docker builder prune` (concerns every project on this machine).
4. Delete `AIRAG_HOST_DATA_DIR` (it contains conversations, documents, workspaces) — after step 1 and only if you are sure of the path.
5. Nothing else on the host was changed by the project; if you added your user to the `docker` group or edited `.env`/firewall rules/tunnel configuration yourself, undo those separately.

## B. Notebook GPU workers — Kaggle 2× T4 (never run)

Before anything: read the current Kaggle terms and notebook documentation; what they said on 2026-12-29 is in [rc8/KAGGLE_GPU.md](rc8/KAGGLE_GPU.md). No rule that
permits a worker was found there, so B1 applies only if you find one; jobs by hand need no worker.

| # | Check | Record |
|---|---|---|
| B1 | Enrollment and registration from the notebook | Worker appears under Admin → Workers |
| B2 | Model fit for each option (Qwen2.5-Coder-32B AWQ, Qwen3-Coder-30B-A3B GGUF, DeepSeek-Coder-V2-Lite GGUF) | Load success, GPU memory per device, max usable context |
| B3 | Throughput | Time to first token, tokens/s at 1 and 2 concurrent requests, for 1k- and 8k-token prompts |
| B4 | Stability | Errors or restarts over a full session; behaviour when the session ends (jobs failed or re-queued correctly) |
| B5 | Network path | Worker API exposure method; latency between server and notebook |

## C. Notebook TPU worker — Kaggle TPU (v5e-8 vs v3-8 unresolved)

| # | Check | Record |
|---|---|---|
| C1 | Which TPU generation is offered | Hardware name shown by the notebook |
| C2 | vLLM TPU package and version that installs | Exact package and version pinned |
| C3 | Qwen2.5-32B-Instruct load and first-request compile time | Minutes to ready |
| C4 | Throughput and stability | As B3–B4 |

## D. Colab (only if its terms permit your use)

Do not run until the current Colab terms for your plan are confirmed. Then as B1–B4 with a smaller GGUF.

## E. Future local inference laptop (Acer Aspire A14-52MT-701K)

Configuration only so far. Unknowns: available RAM and whether its GPU/NPU is usable by llama.cpp or
Ollama on the chosen OS.

| # | Check | Record |
|---|---|---|
| E1 | Which inference server runs (llama.cpp CPU/Vulkan/SYCL, Ollama) | Server and version |
| E2 | Largest coding model that fits with a useful context | Model, quantization, context |
| E3 | Tokens/s and time to first token | As B3 |
| E4 | Connection to the server | As `openai_compatible` (`local` or `private_remote`) or as a worker; privacy classification approved |
| E5 | Power and thermals during long generations | Throttling observed or not |

## F. Live providers (no hardware, but never exercised)

For each provider you decide to use: follow the checklist at the end of
[PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md), then run one streamed chat, one cancellation,
one model listing and (if used) one embedding request, with `public` test data only.
