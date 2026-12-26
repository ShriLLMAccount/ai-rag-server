# RC6 at a glance

**Now:** in the first comparison with RC5, RC6 was **not better**: on 17 unseen tasks with a real model it solved 3, RC5 solved 5 (this can be chance, p = 0.62). The main cause is corrected, the corrected version is frozen (`8ccd7bd`), and the second comparison is running. State of 26 December, 00:13 UTC. **Owner needed:** no.

| | |
|---|---|
| Branch | `claude/practical-einstein-e6w4x2` (assigned by the environment; the preferred name was not available), built on RC5 `fc962ef` |
| Result of the first comparison | gpt-oss 20B, 17 tasks. Solved: RC5 5, RC6 3, single request 3. Requirements met: 55, 57 and 55 of 88. Wrong results that say "tests pass": 3 and 4. RC6 called one result "verified", and it was wrong. Input tokens: 13 % fewer than RC5 (interval: 27 % fewer to 6 % more). Table and causes: [CODING_EVALUATION.md](CODING_EVALUATION.md) |
| Main cause | the first change of RC6 was right in 6 tasks, the final result only in 3. Tests that the model had written from the task were mostly wrong themselves (44 of 55 that failed), and RC6 trusted them |
| Corrected | such a test may steer a correction only after its value was worked out again without seeing it; otherwise you decide. Corrections that do not help are taken back. If the model says that something is missing in the task, you are asked |
| Reviewed | a sixth reviewer context found 19 faults in the first version of this correction, and in a second look at the new version 13 more (3 critical ones each time). All are corrected, with tests ([ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md), section F) |
| Trial | version `8ccd7bd` solved both known tasks it was tried on (h-02, h-26); the version before had failed on both. RC5 had solved them too, so this shows only that the correction works, not that RC6 is better |
| In progress | **second comparison** of `8ccd7bd` with RC5 and a single request on the 17 other held-out tasks, which nobody has looked at; all three task by task. 8 of 51 runs were finished at the start (00:12 UTC), about 16 hours remain |
| Next | when all 51 runs exist: open the results, judge them by the rules written down before |
| After that | fill in the open parts of the [readiness report](RC6_READINESS_REPORT.md) and of the [text for a pull request](PULL_REQUEST_DRAFT.md), final checks |
| Last successful check | GitHub Actions for `8ccd7bd`. Here: complete tests with Python 3.11 and 3.12, with 3.13 one test had to be adapted afterwards (complete run follows at the end); Docker sandbox, all five browser walks |
| Blockers | none. Real models are slow here (5 to 55 minutes for a task on 4 CPU cores) |

Details: [WORK_LOG.md](WORK_LOG.md), how to continue: [HANDOFF.md](HANDOFF.md).
