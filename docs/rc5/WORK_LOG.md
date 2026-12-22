# RC5 work log

Newest entry last. Times are left out on purpose; the order and the commits matter.

## 1. Baseline

**What was checked.** RC1 to RC4 branches and `main` are at the commits named in the assignment. The RC5 branch starts at the
exact RC4 commit. GitHub Actions for RC4 (`fc3209a`): both runs successful, all five jobs. Draft pull request 4 is open and was
not touched.

**RC4 test suite in a new development container** (4 virtual CPUs, Python 3.13, Docker 29):

| Part | Result |
|---|---|
| unit | 786 passed, 2 failed, 1 skipped (needs a model file), 2 expected failures |
| integration | 439 passed; the two Docker modules were run separately: 15 passed |
| security | 135 passed |
| browser | 2 passed |

**The two failures are real, not noise.** `test_hostile_text_is_checked_in_bounded_time` measures CPU time, so a busy machine
does not explain them, and they fail alone on an idle machine too (4.8 s and 6.7 s against a limit of 4 s). They pass in
GitHub Actions because that CPU is faster. The cause is in `grounding/quantities.py`: for each of 20,000 numbers the rest of the
text is copied, and several patterns search text that contains no letters. To be fixed in milestone 4, not by raising the limit.

**Decision.** Architecture as in [ARCHITECTURE.md](ARCHITECTURE.md). Order of work: a thin but complete vertical path first
(specification to approved patch), then breadth.
