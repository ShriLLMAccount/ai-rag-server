# RC6 at a glance

**Now:** all parts of RC6 are written and reviewed, all 73 findings are corrected; measuring with real models. **Owner needed:** no.

| | |
|---|---|
| Branch | `claude/practical-einstein-e6w4x2` (assigned by the environment; the preferred name was not available), built on RC5 `fc962ef` |
| Last finished | milestones 1 to 8, and the engineering review with corrections ([ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md)) |
| In progress | comparison with RC5 and with a single request on real models |
| Still to do | validation and final tasks, speed and memory measurements, whole test suite on three Python versions, release documents |
| Last successful check | the agent tests of RC5 and RC6 and the browser walks (simulated models, Python 3.13) |
| Blockers | none. Real models are slow here (5 to 25 minutes for a task on 4 CPU cores), so comparisons use subsets that are fixed beforehand |
| Next action | run the development comparison, then validation, then the frozen final tasks once |

Details: [WORK_LOG.md](WORK_LOG.md), how to continue: [HANDOFF.md](HANDOFF.md).
