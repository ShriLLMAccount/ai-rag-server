# Text of the pull request

**Not opened. It waits for the owner's approval.**

**Title:** RC6: a coding agent that shows for each requirement whether it is done

**Base:** `claude/stoic-lamport-7bolsc` (RC5) — **Head:** `claude/practical-einstein-e6w4x2` — open as **draft**

---

## What this does

RC5 could say "tests passed" while a requirement was missing. RC6 takes the task apart and keeps account of each requirement until the end.

* **Requirements.** The application finds the single points of a task itself, without a model, and shows where each comes from. You can correct, add or waive them.
* **Tests before the change.** A model writes tests from the task and the original code, in a request of its own that never sees the change. You approve them; then they have to fail without the change and pass with it.
* **Honest completion.** Each requirement is verified, implemented without proof, failed or open. A run says "verified" only if every requirement has a test that failed before and passes now. If tests and change come from
  the same model, the page says so.
* **Effort that fits the task.** *Quick*, *standard* and *thorough*; the application chooses one from the task and says why, and you can choose another.
* **Shorter requests**, a diagnosis of failures before a correction, memory of a project with sources, and search that also works in projects of 2,000 files.

Everything still needs your approval: plan, tests, change, each command, result. The sandbox stays off until you switch it on. No provider is chosen or replaced automatically.

## Results (real local models, invented tasks)

17 unseen tasks, gpt-oss 20B, 4 processor cores:

| | RC5 | RC6 | single request |
|---|---|---|---|
| solved | 2 | 8 | 4 |
| requirements met, of 85 | 43 | 58 | 40 |
| says "the tests pass", but is wrong | 4 of 5 | 6 of 13 | says nothing |
| input tokens, mean | 33,992 | 25,559 | 2,942 |

* The difference in solved tasks is not proven (p = 0.07). About every second result with passing tests was still wrong.
* This was the second round. In the first one, on 17 other tasks, an earlier version solved 3 and RC5 5, because wrong tests that the model had written itself spoiled right programs. That was corrected in between.
* More effort did not help measurably: on the 17 tasks *quick* solved 7 with a third of the tokens, *thorough* 7 with 41 % more. The tests from the task give evidence; that they make programs better is not shown.

Details: `docs/rc6/CODING_EVALUATION.md`, `docs/rc6/CONTEXT_EFFICIENCY.md`.

## Upgrade

Back up first: migration 0007 cannot be undone, and RC5 refuses to open the upgraded database. No new dependency and no new required setting. Runs that were made with RC5 stay readable.

## How it was tested

* Python 3.11, 3.12 and 3.13: 2,313 tests passed on each; Docker sandbox 18; browser five walks. GitHub Actions: all five jobs passed.
* A data directory and a backup written by RC5 were opened with RC6.
* Six reviewers with separate contexts found 105 defects in this branch, 12 of them critical; all were corrected with tests. That is not an independent audit.

## Please look at

* `backend/airag/agent/requirements.py` and `evidence.py`: what counts as a requirement and when it counts as verified
* `backend/airag/agent/author.py` and `acceptance.py`: tests from the task, and which are refused
* `backend/airag/agent/strategy.py`: when a task gets less effort
* `docs/rc6/KNOWN_LIMITATIONS.md`

Not production-ready: no external provider, no large model, no real project and not the target machine have been used.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_018uPxKktFfanahB9yV2ND8x
