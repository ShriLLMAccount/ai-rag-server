# CLAUDE.md

Follow **[AGENTS.md](AGENTS.md)** — it holds the rules, layout and commands for every AI agent working in
this repository. Start with `docs/HANDOFF.md` for the current state and next actions.

Quick reference:

* Checks: `.venv/bin/ruff check .`, `.venv/bin/python -m pytest -q -ra`,
  `.venv/bin/python scripts/build_notebooks.py --check`, `python3 scripts/secret_scan.py --staged`.
* Never commit secrets or personal/infrastructure details; inspect the staged diff before committing.
* Keep security defaults; never weaken a protection to make a test pass.
* Report test results truthfully, labelled by where they ran and what kind they are.
* No merges into `main`, pull requests, releases, tunnels or paid resources without the owner's approval.
* Record substantial work in `docs/WORK_LOG.md`.
