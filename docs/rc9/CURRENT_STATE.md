# RC9 current state

Branch `claude/quirky-babbage-8603mm`, based on RC8 `a2778e1c2ae1a0524bec107c8b2054464c0174dd`. Target version `0.1.0rc9`.

* **State:** the work on RC9 is finished. Nothing is in progress.
* **Done:** all steps of [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md); the journeys A to T; twelve internal reviews ([REVIEW_FINDINGS.md](REVIEW_FINDINGS.md)); regression; comparison with RC8. Result: [RC9_READINESS_REPORT.md](RC9_READINESS_REPORT.md).
* **Not started on purpose:** independent reviews, a test on the owner's computer, optimization, RC10. The pull request is written ([PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md)) and not opened.
* **Findings of reviews that are open:** none. What was left on purpose is in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
* **Waits for the owner:** the decisions in section 11 of the readiness report.
* **Last commit with code or tests:** `8cb16c8`, all seven jobs of GitHub Actions passed. Later commits change documents only.

## Commands

```
.venv/bin/ruff check . && .venv/bin/python scripts/build_notebooks.py --check && python3 scripts/secret_scan.py --staged
.venv/bin/python -m pytest -q -ra            # the browser walks need Node, Playwright and Chromium
```

## Resume

Read this file, then [HANDOFF.md](HANDOFF.md). `git log --oneline a2778e1..` shows the finished steps.
