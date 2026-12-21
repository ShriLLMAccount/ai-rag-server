# Contributing

Thanks for your interest. This is an experimental project; please read
[docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) and [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) first.

## Development setup

Requirements: Linux, Python 3.11+ (3.12 and 3.13 are tested), git. Docker is optional (sandbox tests);
Node.js 20+ is optional (browser test).

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

Optional extras:

```bash
docker build -t airag-sandbox:latest sandbox/
```

```bash
cd tests/e2e && npm ci --ignore-scripts && npx playwright install chromium
```

## Checks to run before sending a change

```bash
.venv/bin/ruff check .
```

```bash
.venv/bin/python -m pytest -q -ra
```

```bash
.venv/bin/python scripts/build_notebooks.py --check
```

```bash
python3 scripts/secret_scan.py
```

Tests that need Docker, git or Playwright skip themselves when those are missing; CI runs all of them.
Markers: `docker`, `browser`, `perf`, `slow` (e.g. `-m "not browser"`).

Optional pre-commit hook that scans staged changes for secrets:

```bash
git config core.hooksPath scripts/git-hooks
```

## Rules for changes

* **No secrets, personal data or real infrastructure details** in code, tests, docs or commit messages.
  Use fictional hosts under `example.invalid` and clearly marked placeholders. Build secret-shaped test
  values at runtime (see `tests/security/test_secret_scan.py`).
* Keep security defaults: loopback binding, no default credentials, sandbox disabled, no implicit
  provider fallback, explicit approval for patches and model-originated commands. Never weaken a
  protection to make a test pass.
* Add or update tests with every behaviour change; add a regression test for every bug fix.
* Never claim a test passed unless it ran. Label simulated, mocked and containerized results as such.
* Notebook templates are generated: edit `scripts/build_notebooks.py`, then run it without `--check`.
  Never add keepalive, anti-idle or quota-avoidance code.
* Update `docs/WORK_LOG.md` for substantial work, and the relevant status documents
  (`docs/PROJECT_STATUS.md`, `docs/KNOWN_ISSUES.md`, `docs/TEST_RESULTS.md`).
* CI must stay free of third-party actions and secrets; see the header of `.github/workflows/ci.yml`.

## Pull requests

Describe what changed, why, how it was tested (and where), and any security impact. Pull requests are
reviewed by the owner; nothing is merged into `main` automatically.

## Licence

By contributing you agree that your contributions are licensed under the MIT licence of this project.
