# RC6 at a glance

**Now:** the application parts of RC6 are written; measuring with real models and reviewing. **Owner needed:** no.

| | |
|---|---|
| Branch | `claude/practical-einstein-e6w4x2` (assigned by the environment; the preferred name was not available), built on RC5 `fc962ef` |
| Last finished | milestones 1 to 8: tasks, requirements, tests from the task, evidence, strategies, shorter requests, diagnosis, page, memory |
| In progress | comparison with RC5 on development tasks with a real model; five separate reviews of the difference to RC5 |
| Still to do | corrections from both, validation and final tasks, speed and memory measurements, whole test suite, release documents |
| Last successful check | the agent tests of RC5 and RC6 that belong to the last change (simulated models, Python 3.13) |
| Blockers | none. Real models are slow here (5 to 25 minutes for a task on 4 CPU cores), so comparisons use fixed subsets |
| Next action | tests written by a real model on the development tasks, then RC6 against RC5 |

Details: [WORK_LOG.md](WORK_LOG.md), how to continue: [HANDOFF.md](HANDOFF.md).
