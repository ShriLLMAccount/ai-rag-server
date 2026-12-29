# RC8 current state

Branch `claude/funny-knuth-efkleq`, based on RC7 `7f5260027f3485ac1445f72822a2e18c9bd0419e`. Target version `0.1.0rc8`.

* **Objective:** milestone 3, notebooks and batch workflow ([IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)).
* **Done:** baseline audit; provider adapters; stored test results and capability report (the interface does not show them yet).
* **Remaining:** milestones 3–8.
* **Latest verified commit:** the one that contains this file; see the work log for the test runs.
* **Blockers:** the documentation sites of the vendors are not reachable from the development environment.

## Commands

```
.venv/bin/ruff check . && .venv/bin/python scripts/build_notebooks.py --check && python3 scripts/secret_scan.py --staged
.venv/bin/python -m pytest -q -ra
```

## Resume

Read this file, then [WORK_LOG.md](WORK_LOG.md), then continue with the objective above.
