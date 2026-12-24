# RC6 at a glance

**Now:** milestones 2 to 7: the backend is written and works with scripted models. **Owner needed:** no.

| | |
|---|---|
| Branch | `claude/practical-einstein-e6w4x2` (assigned by the environment; the preferred name was not available), built on RC5 `fc962ef` |
| Last finished | milestone 1: 66 new tasks written, reviewed and frozen |
| In progress | requirements, tests from the task before the change, evidence per requirement, strategies, diagnosis: code and first tests are there |
| Still to do | more recovery tests, page, memory, larger projects, measurements with real models, review, release documents |
| Last successful check | all 13 agent test files of RC5 and 50 new RC6 tests (simulated models, Python 3.13) |
| Blockers | none. Real models are slow here (5 to 25 minutes for a task on 4 CPU cores), so comparisons will use fixed subsets |
| Next action | measure RC6 against RC5 on development tasks, then the page |

Details: [WORK_LOG.md](WORK_LOG.md), how to continue: [HANDOFF.md](HANDOFF.md).
