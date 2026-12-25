# RC6 at a glance

**Now:** RC6 is written, reviewed and frozen; the final comparison with RC5 is running. State of 25 December, 14:50 UTC. **Owner needed:** no.

| | |
|---|---|
| Branch | `claude/practical-einstein-e6w4x2` (assigned by the environment; the preferred name was not available), built on RC5 `fc962ef` |
| Last finished | all tests on Python 3.11, 3.12 and 3.13 (2,224 passed each, none failed), Docker sandbox (18), browser (all five walks); speed and memory measured against RC5 |
| In progress | the final comparison: held-out tasks with a real model (gpt-oss 20B, local), each with RC5, RC6 and a single request to the model. 44 of 51 runs are done, no errors. The container was restarted at about 10:40 UTC; nothing finished was lost and the comparison goes on. Probably until some time between 17:00 and 19:00 UTC. No results are looked at before the end |
| Known from development | the model solved 3 of 9 development tasks (newest version tried on each). None of the wrong results was called "verified" as a whole, but 3 of 19 single points that RC6 called verified, and that could be checked, were wrong: their tests checked too little |
| Finished numbers | a perfect model has to read a quarter fewer tokens than with RC5 (38 % fewer for the task in the middle): [CONTEXT_EFFICIENCY.md](CONTEXT_EFFICIENCY.md). Start, memory and search are as fast as in RC5 |
| Still to do | results of the comparison, and with them the open parts of the [readiness report](RC6_READINESS_REPORT.md) and of the text for a pull request |
| Last successful check | all five jobs of GitHub Actions for `b4602df` |
| Blockers | none. Real models are slow here (5 to 35 minutes for a task on 4 CPU cores), so comparisons use subsets that are fixed beforehand |
| Next action | when the comparison is finished: write its results into [CODING_EVALUATION.md](CODING_EVALUATION.md), then the readiness report |

Details: [WORK_LOG.md](WORK_LOG.md), how to continue: [HANDOFF.md](HANDOFF.md).
