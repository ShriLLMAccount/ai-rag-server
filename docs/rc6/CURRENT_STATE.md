# RC6 at a glance

**Now:** the first comparison with RC5 is finished and RC6 was **not better**: on 17 held-out tasks with a real model it solved 3, RC5 solved 5 (this can be chance, p = 0.62). The causes are being analysed. State of 25 December, 18:35 UTC. **Owner needed:** no.

| | |
|---|---|
| Branch | `claude/practical-einstein-e6w4x2` (assigned by the environment; the preferred name was not available), built on RC5 `fc962ef` |
| Last finished | all tests on Python 3.11, 3.12 and 3.13 (2,224 passed each, none failed), Docker sandbox (18), browser (all five walks); speed and memory measured against RC5 |
| Result of the comparison | gpt-oss 20B, 17 tasks. Solved: RC5 5, RC6 3, single request 3. Requirements met: 55, 57 and 55 of 88. Wrong results that say "tests pass": 3, 4 and 0. RC6 called one result "verified", and it was wrong. Input tokens: 13 % fewer than RC5 (interval: 27 % fewer to 6 % more). Raw data: [results/coding](results/coding) (`heldout-gptoss-*`) |
| In progress | reading what went wrong in these runs, then corrections. The other 17 held-out tasks are still unseen; RC5 already runs on them, so that a corrected RC6 can be compared fairly |
| Known from development | the model solved 3 of 9 development tasks (newest version tried on each). None of the wrong results was called "verified" as a whole, but 3 of 19 single points that RC6 called verified, and that could be checked, were wrong: their tests checked too little |
| Finished numbers | a perfect model has to read a quarter fewer tokens than with RC5 (38 % fewer for the task in the middle): [CONTEXT_EFFICIENCY.md](CONTEXT_EFFICIENCY.md). Start, memory and search are as fast as in RC5 |
| Still to do | results of the comparison, and with them the open parts of the [readiness report](RC6_READINESS_REPORT.md) and of the text for a pull request |
| Last successful check | all five jobs of GitHub Actions for `b4602df` |
| Blockers | none. Real models are slow here (5 to 35 minutes for a task on 4 CPU cores), so comparisons use subsets that are fixed beforehand |
| Next action | when the comparison is finished: write its results into [CODING_EVALUATION.md](CODING_EVALUATION.md), then the readiness report |

Details: [WORK_LOG.md](WORK_LOG.md), how to continue: [HANDOFF.md](HANDOFF.md).
