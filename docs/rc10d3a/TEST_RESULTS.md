# Test results of RC10D.3A

Everything here was measured; what was not is marked. **Overlapping runs are not added up.** Development container: 4 vCPU, 16 GB, Python 3.12.3, SQLite 3.45.1, Docker, headless Chromium. Simulated providers, invented people and content. No push left a machine, and no provider was asked.

## Everything

| | Unchanged `6d63082` | With this batch |
|---|---|---|
| Development container, without the browser | 4,673 passed, 16 skipped (two of them because ShellCheck was missing), 2 expected failures | **4,774 passed, 14 skipped, 2 expected failures** (1,350 + 1,428 + 863 + 1,133 passed), at `4f26411` |
| Development container, browser | not run as a whole here; GitHub has 22 passed | **23 passed** (7 + 8 + 8), at `4f26411` |
| GitHub, Python 3.12, x86-64 (numbers of RC10D.2C) | 4,675 passed, 14 skipped, 2 expected failures | **4,774 passed, 14 skipped, 2 expected failures** |
| GitHub, ARM64 | 4,675 / 14 / 2 | **4,774 / 14 / 2** |
| GitHub, Python 3.11 | 4,587 / 84 / 2 | 4,680 / 84 / 2 and **6 failed**: new tests that need git did not say so, and that job has none on purpose. They do now, and are skipped there like all others: 4,680 / 90 / 2 are expected (not a measurement) |
| GitHub, browser | 22 passed | **23 passed** |

The numbers of GitHub with this batch are those of run [53273868075](https://github.com/ShriLLMAccount/ai-rag-server/actions/runs/53273868075) at `4f26411`. Six of its seven jobs passed: both 3.12 jobs, browser, image, scan and audit, installation and moves on both architectures with 102 of 102 checks from RC8, RC7 and RC6 each, 34 of 34 for failed upgrades, and all 28 drills. After `4f26411` only the marker of those six tests and documents changed.
A commit cannot hold the result of its own run; that of the last one is on GitHub beside it.

The container runs in four parts at the same time, each with its own files; the numbers are the sum of these four, which have no test in common. 4,691 tests before and 4,790 now: 98 new ones, and one more case of the test that ends a restore at every step. The 14 that are skipped need a live provider or a larger machine.

## Against the baseline

The new tests, copied into a checkout of `6d63082`. Not every failure there is evidence of a fault, so they were looked through one by one: **52 of the 79 show wrong behaviour** (somebody gets in, pushes, gets work, is locked out). The other 27 need a command or a function that did not exist, `airag user confirm` for example; they describe what is new.

| | On `6d63082` | Now |
|---|---|---|
| Signing in, limits, sessions (29 tests) | 22 fail, 7 pass | 29 pass |
| Recovery (35) | 27 fail, 8 pass | 35 pass |
| Accounts, pushing, evaluations (17) | 16 fail, 1 passes | 17 pass |
| Workers (13) | 10 fail, 3 pass | 13 pass |
| `airagctl` (4) | 4 fail | 4 pass |
| **Together (98)** | **79 fail, 19 pass** | **98 pass** |
| In the browser, `tests/e2e/session_walk.cjs` | 16 of 17 steps fail. 11 of them show what was wrong; 5 need a command or a button that did not exist | 17 of 17 steps |

Those that pass on both are controls: what was right before has to stay so. Each finding in [FINDINGS.md](FINDINGS.md) that is called a fault has at least one test of the first kind.

## Mistakes put into the code on purpose

`tests/rc10d3a_mutations.py` makes a copy, puts in one mistake, and runs the tests that should notice it. **52 of 52 noticed**, 47 by tests of the server and 5 by the browser. In the first run it was 49:

| Not noticed | Why | What was done |
|---|---|---|
| another installation counts as the same one | nothing can happen because of it: its accounts have other numbers, and those are compared anyway | replaced by a mistake that matters: an account with the same *name* counts as the same one |
| asking about a name leaves something behind | the test asked with both functions, and the second cleaned up after the first | the test asks them apart; it fails on `6d63082` |
| coming back undoes the revocation of a worker | a second condition caught it | the mistake is now in the condition that decides |

## Ends, restarts, and the way back

| | Result |
|---|---|
| A restore, its repetition, its undo, and a restore on a fresh machine, ended before every step that changes something (`tests/integration/test_rc10d2b_crash.py`, in the run above) | always one side or the other; after each end, who should wait waits, and nobody else |
| Random sequences of restore, undo, change, confirm, disable and delete (six seeds, 20 steps each) | nobody gets in with a password that was given up; nobody waits without a reason |
| Recovery drills A to M with the real commands and server | 13 of 13. C, E and M end a process at 16 of 43, 17 of 35 and 15 of 33 steps; every step is the matter of the test above |
| Storage drills A to O | 15 of 15 |
| Moving an installation that RC8 wrote over three simulated machines, real images | 102 of 102 checks. In the first run on GitHub 100 of 102: the drill compared whole rows of accounts, in which the password now waits; it compares the passwords by themselves |
| Upgrades from RC5 that fail, and the way back, real images | 34 of 34 checks |
| The real RC10D.2C on data in which an administrator waits | refused (401), before and after this version had used the data. If RC10D.2C makes a restore itself, the password of the backup is valid: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), 2 |

The mistakes of RC10D.2B that lie in code changed here (11 of 46) were put in again: 11 of 11 noticed.

For this, the images in the development container were built on `python:3.12` with git already in it, because the sources of Debian cannot be reached from here. GitHub builds the real ones.

## What failed on the way

| Where | What it was |
|---|---|
| 17 older tests in the first full run | they expected that a password of a backup works at once on another machine, or that the only administrator can be disabled. [REMEDIATION_REPORT.md](REMEDIATION_REPORT.md#older-tests-that-were-changed-and-why) |
| GitHub, `56300c3`, four of seven jobs | the drill above (two jobs); ShellCheck in an older and stricter version; the acceptance journey confirmed before the older data had been brought up to date |
| GitHub, `7f108e4`, browser | AUTH-16 in [FINDINGS.md](FINDINGS.md), a mistake from before, corrected |
| Development container, second full run | one test of RC10D.2C that reads the log. An evaluation of the application had silenced it in the same process. The same order fails on `6d63082`. The evaluation now puts the log back; in the server it always was a process of its own |
| GitHub, `4f26411`, Python 3.11 | the six tests without the marker, see above. Tried again in the same image, without git: 153 passed and 6 skipped, in the files concerned |
| A browser walk about routing, under load | the walk waited for something that was there before. Corrected in the walk |

## What it costs

`tests/rc10d3a_measure.py`, the real server as a process of its own; both versions in turn, three times each. Median of the three, in brackets the lowest and the highest. Times in milliseconds.

| | `6d63082` | Now |
|---|---|---|
| Memory at rest / at most | 91.7 / 158.8 MB | 91.9 / 159.0 MB |
| Start until it answers | 833 (831–862) | 855 (829–856) |
| Sign-in | 86.0 (85.0–88.5) | 87.8 (87.4–88.2) |
| 36 sign-ins, six at a time, together | 1,632 (1,584–1,648) | 1,632 (1,624–1,656) |
| `/healthz` meanwhile, median / slowest | 1.1 / 6.8 | 1.1 / 7.4 |
| Another writer waits meanwhile, at most | 8.4 (4.9–8.5) | 6.3 (3.2–8.3) |
| "Who am I" (the check of a session) | 1.27 (1.27–1.29) | 1.38 (1.35–1.42) |
| A list, as the page asks for it | 1.47 (1.43–1.48) | 1.60 (1.47–1.64) |
| A small change | 2.52 (2.33–2.54) | 2.54 (2.54–2.88) |
| Upload of 8 MB | 29.4 (29.3–29.4) | 30.3 (30.1–31.5) |
| **8 MB from somebody who is not signed in** | 20.9 (20.4–24.9) | **2.2** (2.0–2.4) |
| Backup / restore over the same installation / undo / restore on a fresh machine | 723 / 386 / 135 / 377 | 730 / 391 / 137 / 379 |
| Browser: from "Sign in" until the page can be used | 220 (220–222) | 215 (214–217) |
| Browser: load the page again | 43 (41–43) | 44 (42–45) |
| Browser: from "Sign out" until the sign-in page | 101 (99–103) | 130 (129–137) |

Each request costs about a tenth of a millisecond more. Signing out takes 30 ms longer, because the page is loaded anew: that is what empties the memory of the tab. Everything else is within the scatter. Sign-ins are slow on purpose; two passwords are checked at a time, 32 MB each, as before.

**The job with Python 3.11 took 54 of its 60 minutes** in that run, 36 and 38 before. Tests that did not change took 1.4 times as long in it, and the jobs with 3.12 did not get slower (41 minutes, before 38 and 45), so that was the machine. The limit was not changed; on a slow machine it can be met.

Not measured: the laptop of the owner. It has an older processor, so a sign-in takes longer there; how much is not known. Many accounts: every table here had fewer than ten.
