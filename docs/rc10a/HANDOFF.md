# Handoff

For whoever continues: the owner, or an agent that brings the two reviews together.

| | |
|---|---|
| Reviewed | `9b72d872ca64fb5bd80943173f8c0432e879d9ab` (`0.1.0rc9`), frozen; compared with `a2778e1` (RC8) where something changed |
| Branch | `claude/serene-meitner-ywqvsw`: the frozen commit plus `docs/rc10a` and `review/rc10a`, nothing else |
| Changed in the application | nothing; no pull request, no merge, no release, no tag |
| The other independent review | not looked at |

## Read in this order

1. [EXECUTIVE_SUMMARY.md](EXECUTIVE_SUMMARY.md): result and the twenty verdicts
2. [FINDINGS.md](FINDINGS.md), for programs [findings.json](findings.json)
3. [REMEDIATION_PRIORITIES.md](REMEDIATION_PRIORITIES.md): the proposed order
4. [MACBOOK_TRIAL_PLAN.md](MACBOOK_TRIAL_PLAN.md): only for the owner, step by step
5. [COVERAGE_MATRIX.md](COVERAGE_MATRIX.md): what was looked at, how, and what was not

## Next steps

1. Bring the two reviews together. Compare by component and observed behaviour, not by number or severity. Where they disagree, run the script of the finding.
2. The owner decides what is corrected before the trial. Six cheap corrections are proposed; none is a condition.
3. One correction at a time, each with a test that fails first. Rules in REMEDIATION_PRIORITIES.
4. The trial on the laptop by its plan, with invented documents.

## Running the evidence again

[`review/rc10a/README.md`](../../review/rc10a/README.md) says for each script what it needs. They run against any checkout: set `AIRAG_SRC` (or `AIRAG_SOURCE` for the agent). Scripts that begin with "DEMONSTRATES AN EXISTING DEFECT" show the behaviour of RC9; after a correction they must end differently.

* Programs written by a model are run only in a container without internet (`review/rc10a/repro/agent/real_model_tasks.py` refuses to start without a switch).
* The questions in `review/rc10a/rag/corpus/heldout` have now been seen by whoever reads the reports. Do not tune the application with them. For a later comparison they can be run once more; for a claim about quality new questions are needed.
* Model files, databases and long logs are not in the repository.

## Known weak points of this review

* Everything ran on one shared cloud machine with 4 processors, x86-64. The laptop, ARM64, Windows, real cloud providers and notebook services were not tried.
* The collections of documents and the questions were written by a language model, and the answers of the models were read by the reviewer, a language model too. No person has read them.
* Every run with a real model is one run. Repeats would change single answers.
* P2 to P4 findings: those that carry "rechecked by lead" in findings.json were run or read a second time, the others were seen by one reviewer with a script or in the code.
* The P1 severities are a judgement: all three are about private data that stays in use after the owner has withdrawn it.
