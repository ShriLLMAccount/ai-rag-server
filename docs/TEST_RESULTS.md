# Test results

Only tests that actually ran are listed. Each entry says **where** it ran and **what kind** of test it is
(see the evidence terms in [PROJECT_STATUS.md](PROJECT_STATUS.md)). No result here was obtained on the
target laptop, a GPU, a TPU, or against a live inference provider.

## Environments

| Name | Details |
|---|---|
| Dev container | Cloud development container: 4 vCPU, 15 GB RAM, Linux 6.x, Python 3.13.18, SQLite 3.53.1, Node 22.23, Docker Engine 29.9 (started inside the container), git 2.43, Playwright 1.63 with Chromium. Restricted network (no Debian mirrors, no kaggle.com / colab). |
| Py3.11 container | `python:3.11-slim` (digest-pinned) inside the dev container and in CI; no git, no Docker inside. |
| GitHub runner | `ubuntu-24.04` hosted runner, Python 3.12.3, Docker, non-root user `runner`. |

## Latest results (2026-12-21)

### Full suite — dev container, Python 3.13, Docker available

`pytest -q -ra` → **238 passed, 0 skipped** (76.7 s). `ruff check .` clean.

| Directory | Tests | Kind |
|---|---|---|
| `tests/unit` | 32 | Unit: privacy rules and routing, parsing/chunking/redaction/embeddings/fusion, notebook templates and config examples |
| `tests/integration` | 121 | In-process API with simulated provider; loopback HTTP (worker client ↔ server ↔ fake inference; OpenAI-compatible adapter ↔ fake server); mocked HTTP transport; **real Docker containers** (11 sandbox isolation tests); backup/restore |
| `tests/security` | 83 | Auth/session/CSRF/Origin/Host/rate limits/headers/body limits; workspace attacks (traversal, symlinks, archive bombs, special files); hostile git repositories; secret scanner and pre-commit hook; cross-user authorization matrix over 64 route/method pairs |
| `tests/e2e` | 1 | **Browser**: headless Chromium walks 19 UI steps — login; chat streaming, model output not rendered as HTML, rename; new project, file edit + save, patch proposed from an assistant message, approve, revert, sandbox-disabled message, git init + commit, index + search; review run and handoff record; five admin tabs (status, providers, workers, jobs, audit); logout — simulated provider |
| `tests/perf` | 1 | Performance measurement (below) |

### CI — GitHub Actions, run `50710887724` on commit `cb02b8f` (first run, all jobs green)

| Job | Result |
|---|---|
| Lint and tests (Python 3.12, Docker sandbox) | ruff clean; **218 passed**, 1 deselected (browser test runs in its own job), 0 skipped — Docker sandbox tests ran as the non-root runner user |
| Tests on Python 3.11 | **177 passed, 31 skipped** (git- and Docker-dependent tests skip in that image) |
| Browser end-to-end | **1 passed** (Playwright 1.63.0 from the lockfile, Chromium installed by Playwright) |
| Secret scan and dependency audit | Secret scan: 0 findings in tracked files and full history; `pip-audit`: no known vulnerabilities; `npm audit`: 0 vulnerabilities |
| Image build and smoke test | Default build (includes git 2.47.3); container healthy read-only, cap-drop ALL, uid 1000; worker routes absent on the UI port |

The CI run predates the OpenAI-compatible adapter tests and the image-attachment test added afterwards
(+19 tests); they ran in the dev container (full suite above).

### Other runs in the dev container

| What | Kind | Result |
|---|---|---|
| Python 3.11 compatibility | Py3.11 container | 172 passed, 30 skipped (before the last additions); ruff `--target-version py311` clean |
| Docker sandbox tests as non-root (uid 1001 in the docker group) | Containerized | 11 passed |
| Compose stack with `sandbox` profile | Containerized | App and broker healthy; real execution app → broker → container: `pytest` exit 0, uid 1000, network blocked, rootfs read-only |
| Hardened single container | Containerized | Healthy; UI only on 8080; worker API only on 8081 |
| Documented backup → verify → restore | Containerized | Post-backup changes rolled back; previous state kept in `pre-restore-*`; login works |
| `actionlint` 1.7.7 + shellcheck on the workflow | Static | Clean |
| `secret_scan.py` (tree, staged, history) | Static | 0 findings (two synthetic test fixtures reviewed and fingerprinted in `.secret-scan-ignore`) |
| `pip-audit --skip-editable` | Dependency audit | No known vulnerabilities |
| `scripts/build_notebooks.py --check` | Static | Notebooks match the generator |

## Performance — dev container only (NOT the target laptop)

`tests/perf/test_perf.py`, 150 Python files + 150 Markdown files through the HTTP API, simulated
provider, hash embeddings:

| Measurement | Result |
|---|---|
| Full index (300 files → 2,250 chunks) | 1.75 s (~170 files/s) |
| Re-index, nothing changed | 21 ms |
| Re-index, 5 files changed | 63 ms |
| Search p50 / p95 — keyword | 6.4 ms / 8.5 ms |
| Search p50 / p95 — vector | 3.1 ms / 5.1 ms |
| Search p50 / p95 — hybrid | 6.0 ms / 12.1 ms |
| One non-streamed chat turn with retrieval | p50 364 ms (mostly the simulated provider's per-token delay) |
| Peak RSS of the test process | 110 MB |
| Database size | 5.0 MB |

These numbers only show that nothing is pathologically slow. Measure on the real machine (see
[HARDWARE_VALIDATION_REQUIRED.md](HARDWARE_VALIDATION_REQUIRED.md), A5).

## Not tested

* Any live inference provider or hosted API; any real model; semantic embedding quality.
* Kaggle, Colab, GPUs, TPUs; the future local inference laptop.
* The target Debian 13 laptop; rootless Docker; gVisor.
* Cloudflare Tunnel, Tailscale, reverse proxies.
* Real GitHub pushes from the application (push guards are tested against local repositories only).
* Independent security review, fuzzing, long-running soak tests.

## History

Earlier milestones (see [WORK_LOG.md](WORK_LOG.md)): 207 passed at commit `750da11`; 219 passed at
`cb02b8f` before the adapter tests.
