# RC8 current state

Branch `claude/funny-knuth-efkleq`, based on RC7 `7f5260027f3485ac1445f72822a2e18c9bd0419e`. Target version `0.1.0rc8`.

* **Objective:** finish: full regression on the final state, documents of the vendors, readiness report, green CI.
* **Done:** milestones 1 to 6 (audit, adapters, notebooks and jobs, embeddings, real local models, interface), and all findings of the
  six internal reviews of commit `fb3c3c5` and of the three later ones (`06f17d5`, `e340919`), each with a test that fails on that commit where a test is possible.
  Version `0.1.0rc8`, security review, known limits, integration report, compatibility matrix, changelog, README, status documents.
  Full run on Python 3.13, real servers again, upgrade from RC7 in containers, comparison with RC7.
* **Remaining, in this order:** enter the numbers of the final runs (`grep -rn "FILL:" docs`); milestone 7 (documentation of the vendors, if
  their sites become reachable); CI on the final commit; remove temporary servers, models and copies.
* **Latest verified commit:** the one that contains this file; see the work log for the test runs.
* **Blockers:** the documentation sites of the vendors are not reachable from the development environment.

## Commands

```
.venv/bin/ruff check . && .venv/bin/python scripts/build_notebooks.py --check && python3 scripts/secret_scan.py --staged
.venv/bin/python -m pytest -q -ra
```

## Resume

Read this file, then [WORK_LOG.md](WORK_LOG.md), then continue with the objective above.
