# RC6 at a glance

**Now:** all parts of RC6 are written and reviewed, all 73 findings are corrected; measuring with real models. **Owner needed:** no.

| | |
|---|---|
| Branch | `claude/practical-einstein-e6w4x2` (assigned by the environment; the preferred name was not available), built on RC5 `fc962ef` |
| Last finished | milestones 1 to 8, and the engineering review with corrections ([ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md)) |
| In progress | runs with a real coding model on the development tasks; they already led to one correction (marks around files in an answer) |
| Finished numbers | a perfect model has to read a quarter fewer tokens than with RC5 (38 % fewer for the task in the middle): [CONTEXT_EFFICIENCY.md](CONTEXT_EFFICIENCY.md) |
| Still to do | final tasks (RC5, RC6 and a single request), speed and memory measurements, whole test suite on three Python versions, release documents |
| Last successful check | the agent tests of RC5 and RC6 and the browser walks (simulated models, Python 3.13) |
| Blockers | none. Real models are slow here (5 to 25 minutes for a task on 4 CPU cores), so comparisons use subsets that are fixed beforehand |
| Next action | finish the development runs, then the frozen final tasks once |

Details: [WORK_LOG.md](WORK_LOG.md), how to continue: [HANDOFF.md](HANDOFF.md).
