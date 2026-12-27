# RC6 at a glance

**Now:** the development of RC6 is finished; all measurements are evaluated. On 17 unseen tasks with a real local model the final version of RC6 solved **8, RC5 2** and a single request 4. That is a clear direction, but not a proof (p = 0.07). **About half of the RC6 results with passing tests were
still wrong**: read every change. State of 27 December, 04:20 UTC. **Owner needed:** only to decide about the pull request ([text](PULL_REQUEST_DRAFT.md)).

| | |
|---|---|
| Branch | `claude/practical-einstein-e6w4x2` (assigned by the environment; the preferred name was not available), built on RC5 `fc962ef` |
| Measured version | `8ccd7bd`; after it only documents and results were changed |
| Second comparison | gpt-oss 20B, 17 tasks. Requirements met: RC6 58, RC5 43, single request 40 of 85. Wrong results that say "the tests pass": 6 of 13 and 4 of 5. RC6 called no wrong result "verified" as a whole; of single points called verified, 4 of 28 were wrong. Input tokens: 25 % fewer than RC5 (6 to 42 %). [CODING_EVALUATION.md](CODING_EVALUATION.md) |
| First comparison | an earlier version on 17 other tasks: RC6 3, RC5 5. The model's own wrong tests spoiled right programs; that was corrected in between |
| Reviewed | six separate reviewer contexts, 105 findings, all corrected with tests ([ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md)). Not an external audit |
| Strategies | the same 17 tasks with fixed effort: *quick* solved 7 with a third of the tokens, *thorough* 7 with 41 % more, the automatic choice 8. That more effort helps is not shown ([section](CODING_EVALUATION.md#strategies-does-more-effort-help)) |
| In progress | nothing |
| Next | the owner decides about the pull request and tries RC6 on a copy of a real project; RC7 starts only with the owner's word ([priorities](RC6_READINESS_REPORT.md#24-priorities-for-rc7)) |
| Last successful check | complete tests on 26 December: 2,313 passed with each of Python 3.11, 3.12 and 3.13; Docker sandbox 18; all five browser walks; GitHub Actions |
| Blockers | none |

Details: [WORK_LOG.md](WORK_LOG.md), how to continue: [HANDOFF.md](HANDOFF.md).
