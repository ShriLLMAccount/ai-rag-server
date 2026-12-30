# RC9 current state

Branch `claude/quirky-babbage-8603mm`, based on RC8 `a2778e1c2ae1a0524bec107c8b2054464c0174dd`. Target version `0.1.0rc9`.

* **Objective now:** the end of step 13 of [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md): full regression on the last commit with code, comparison of speed with RC8, final documents.
* **Done:** steps 1 to 12; the acceptance journeys A to T; eight internal reviews and two of the corrections ([REVIEW_FINDINGS.md](REVIEW_FINDINGS.md)); two real models measured.
* **Remaining:** `PERFORMANCE_COMPARISON.md`, `FUTURE_OPTIMIZATION.md`, `RC9_READINESS_REPORT.md`, `HANDOFF.md`, `PULL_REQUEST_DRAFT.md`, the status documents in `docs/`, GitHub Actions on the last commit.
* **Findings of reviews that are open:** none. What was left on purpose is in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
* **Blockers:** none.
* **Latest verified commit:** see the end of [WORK_LOG.md](WORK_LOG.md).

## Commands

```
.venv/bin/ruff check . && .venv/bin/python scripts/build_notebooks.py --check && python3 scripts/secret_scan.py --staged
.venv/bin/python -m pytest -q -ra            # the browser walks need Node, Playwright and Chromium
```

## Resume

Read this file, then [WORK_LOG.md](WORK_LOG.md), then the plan. `git log --oneline a2778e1..` shows the finished steps.
