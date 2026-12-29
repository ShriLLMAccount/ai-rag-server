# RC8 current state

Branch `claude/funny-knuth-efkleq`, based on RC7 `7f5260027f3485ac1445f72822a2e18c9bd0419e`. Target version `0.1.0rc8`.

* **Objective:** correct what six internal reviews of commit `fb3c3c5` found, each with a test that fails on that commit. The list with
  its state is in [SECURITY_REVIEW.md](SECURITY_REVIEW.md) once complete; until then the commits name the groups.
* **Done:** milestones 1 to 6 (audit, adapters, notebooks and jobs, embeddings, real local models, interface); of the reviews: costs,
  adapters, settings and keys, jobs by hand.
* **Remaining, in this order:** findings about embeddings and search; notebooks; interface; milestone 7 (documentation of the vendors);
  documents per provider; regression on all Python versions, containers, upgrade from RC7; version; readiness report.
* **Latest verified commit:** the one that contains this file; see the work log for the test runs.
* **Blockers:** the documentation sites of the vendors are not reachable from the development environment.

## Commands

```
.venv/bin/ruff check . && .venv/bin/python scripts/build_notebooks.py --check && python3 scripts/secret_scan.py --staged
.venv/bin/python -m pytest -q -ra
```

## Resume

Read this file, then [WORK_LOG.md](WORK_LOG.md), then continue with the objective above.
