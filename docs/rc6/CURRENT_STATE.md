# RC6 at a glance

**Now:** all parts of RC6 are written and reviewed, all 73 findings are corrected; measuring with real models. **Owner needed:** no.

| | |
|---|---|
| Branch | `claude/practical-einstein-e6w4x2` (assigned by the environment; the preferred name was not available), built on RC5 `fc962ef` |
| Last finished | milestones 1 to 8, and the engineering review with corrections ([ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md)) |
| In progress | development tasks with a real model (gpt-oss 20B, local). First results: 2 of 4 tasks solved, 16 of 17 requirements met, no wrong result was called "verified". Few tasks, and used to improve RC6, so not a final number |
| Finished numbers | a perfect model has to read a quarter fewer tokens than with RC5 (38 % fewer for the task in the middle): [CONTEXT_EFFICIENCY.md](CONTEXT_EFFICIENCY.md) |
| Still to do | final tasks (RC5, RC6 and a single request), speed and memory measurements, whole test suite on three Python versions, release documents |
| Last successful check | all five jobs of GitHub Actions for `d7a57bc` (whole test suite on Python 3.11 and 3.12, sandbox, browser, image, secret scan) |
| Blockers | none. Real models are slow here (5 to 35 minutes for a task on 4 CPU cores), so comparisons use subsets that are fixed beforehand |
| Next action | finish the development tasks, freeze that version, then the final tasks once: even numbers first (h-02, h-04, …), for each task RC5, RC6 and the single request |

Details: [WORK_LOG.md](WORK_LOG.md), how to continue: [HANDOFF.md](HANDOFF.md).
