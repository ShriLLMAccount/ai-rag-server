# RC8 current state

Branch `claude/funny-knuth-efkleq`, based on RC7 `7f5260027f3485ac1445f72822a2e18c9bd0419e`. Target version `0.1.0rc8`.

* **Objective:** finish: a second look at what the reviews changed, then documents and the full regression.
* **Done:** milestones 1 to 6 (audit, adapters, notebooks and jobs, embeddings, real local models, interface), and all findings of the
  six internal reviews of commit `fb3c3c5`, each with a test that fails on that commit where a test is possible.
  Version `0.1.0rc8`, security review, known limits, integration report, compatibility matrix, changelog, README, status documents.
* **Remaining, in this order:** findings of the final internal review of the late changes; regression with containers and the upgrade from
  RC7; milestone 7 (documentation of the vendors); GEMINI_VALIDATION, OPENROUTER_VALIDATION, RC8_READINESS_REPORT, HANDOFF, PULL_REQUEST_DRAFT,
  the RC8 section of `docs/TEST_RESULTS.md`; CI on the final commit; remove temporary servers, models and copies.
* **Latest verified commit:** the one that contains this file; see the work log for the test runs.
* **Blockers:** the documentation sites of the vendors are not reachable from the development environment.

## Commands

```
.venv/bin/ruff check . && .venv/bin/python scripts/build_notebooks.py --check && python3 scripts/secret_scan.py --staged
.venv/bin/python -m pytest -q -ra
```

## Resume

Read this file, then [WORK_LOG.md](WORK_LOG.md), then continue with the objective above.
