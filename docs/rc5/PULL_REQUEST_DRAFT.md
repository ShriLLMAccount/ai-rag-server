# Text of the pull request

**Not opened. It waits for the owner's approval.**

**Title:** RC5: a coding agent that asks before every step, measured with small local models

**Base:** `claude/elegant-davinci-6vs6b0` (RC4) — **Head:** `claude/stoic-lamport-7bolsc` — open as **draft**

---

## What this does

Adds coding runs. You describe a task or import a specification written with another AI. The application looks at a copy of the project, finds the files, and asks a model for a plan, a change, and corrections
when tests fail. You decide about the plan, each change, each command and the result; only then does your project change, as one patch that can be reverted.

* A run is a state in the database, not a chat: pause, restart the server, change the model, continue.
* "Tests passed" means: on exactly this content. The page adds what that shows, for example that no test is new. What a model says about its work is shown as a claim and compared with its change.
* Works with every configured provider, also with a notebook that you serve by hand. No provider is chosen or replaced automatically; a local-only project stays local.
* Nothing runs unless the sandbox is switched on, and then only after you approved the exact command.

Also: limits of RC4 (two wrong confirmations, slow patterns, search speed), and defects that RC4 has as well (line ends and executable bit in patches, a hang at shutdown on Python 3.11).

## Results (real local models, invented tasks)

| Granite 4.1 3B, 24 held-out tasks | agent | one request to the same model |
|---|---|---|
| solved | 10 | 7 |
| broke tests that had passed before | 0 | 6 |
| tests passed, but wrong | 11 of 21 | |
| requests for each task | 7.3 | 1 |

The lead in solved tasks can be chance. Passed tests do not mean that the change is right: small models do not test what they overlooked. Details: `docs/rc5/CODING_EVALUATION.md`.

## Upgrade

Back up first: migration 0006 cannot be undone. No new dependency, no new setting is required, nothing has to be indexed again.

## How it was tested

* 1,811 passed tests on Python 3.11, 3.12 and 3.13; 18 more with real Docker containers; 4 browser walks; all five jobs of GitHub Actions.
* 21 of the 63 new tests for defects of RC4 fail on RC4 and pass here.
* Three reviewer agents with separate contexts found 64 defects in this branch; all were corrected with tests. That is not an independent audit.
* 42 invented coding tasks with one real local model, 8 of them also with two others. All runs: `docs/TEST_RESULTS.md`.

## Please look at

* `backend/airag/agent/states.py` and `service.py` (`decide`): who may cause which step
* `backend/airag/agent/testing.py` (`judge`): when tests count as passed
* `backend/airag/agent/engine.py` (`ask`, `candidate`): what is sent to which provider
* `docs/rc5/KNOWN_LIMITATIONS.md`

Not production-ready: no external provider, no large model, no real project and not the target machine have been used.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
