# RC9 current state

Branch `claude/quirky-babbage-8603mm`, based on RC8 `a2778e1c2ae1a0524bec107c8b2054464c0174dd`. Target version `0.1.0rc9`.

* **Objective now:** step 12 of [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) (first use, demonstration, interface). The demonstration and the page *First steps* work; the review of the interface at four sizes and `DEMONSTRATION_GUIDE.md` remain.
* **Done:** audit of RC8; step 1 (costs, connections, offline mode, guard for the tests); steps 2 and 3 (conversations, project memory); step 4 (workspace); step 5 (files); step 6 (reviews); step 7 (specifications with milestones, page of tasks);
  step 8 (evaluation, with two real models); step 9 (providers, routing, usage); step 10 (web research); step 11 (reranking, estimates for hardware).
* **Remaining:** the rest of step 12, step 13 (acceptance journeys, internal reviews, regression, performance, final documents).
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
