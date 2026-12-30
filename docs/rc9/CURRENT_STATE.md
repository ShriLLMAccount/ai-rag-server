# RC9 current state

Branch `claude/quirky-babbage-8603mm`, based on RC8 `a2778e1c2ae1a0524bec107c8b2054464c0174dd`. Target version `0.1.0rc9`.

* **Objective now:** step 11 of [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) (reranking, estimates for hardware).
* **Done:** audit of RC8; step 1 (costs, connections, offline mode, guard for the tests); steps 2 and 3 (conversations, project memory); step 4 (workspace); step 5 (files); step 6 (reviews); step 7 (specifications with milestones, page of tasks); step 8 (evaluation); step 9 (providers, routing, usage); step 10 (web research).
* **Remaining:** steps 11 to 13.
* **Findings of reviews that are open:** none yet; the internal reviews come after the steps.
* **Blockers:** none.
* **Latest verified commit:** see the end of [WORK_LOG.md](WORK_LOG.md).

## Commands

```
.venv/bin/ruff check . && .venv/bin/python scripts/build_notebooks.py --check && python3 scripts/secret_scan.py --staged
.venv/bin/python -m pytest -q -ra            # the browser walks need Node, Playwright and Chromium
```

## Resume

Read this file, then [WORK_LOG.md](WORK_LOG.md), then the plan. `git log --oneline a2778e1..` shows the finished steps.
