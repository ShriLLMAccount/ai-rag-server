# RC4 handoff

> **Update 2026-12-22:** RC4 is complete, its draft pull request is open. Work continues in RC5: [../rc5/HANDOFF.md](../rc5/HANDOFF.md).

For the next person or agent. Status and next step: [CURRENT_STATE.md](CURRENT_STATE.md). Full report:
[RC4_READINESS_REPORT.md](RC4_READINESS_REPORT.md). General rules and commands: [../../AGENTS.md](../../AGENTS.md),
[../HANDOFF.md](../HANDOFF.md).

## Where things are

| Topic | Code | Document |
|---|---|---|
| answer modes, precheck, drafting, streaming | `backend/airag/core/chat.py`, `core/prompt.py`, `grounding/modes.py` | [GROUNDING_ARCHITECTURE.md](GROUNDING_ARCHITECTURE.md) |
| draft → checked answer | `grounding/answer.py` (start here: `ground`), `draft.py`, `verify.py`, `binding.py` (what a value is about), `quantities.py`, `polarity.py`, `relevance.py` | the same |
| sources, sentences, outdated, injected text | `grounding/evidence.py`, `conflicts.py`, `text.py` | [CITATION_SYSTEM.md](CITATION_SYSTEM.md) |
| evidence panel | `frontend/static/js/evidence.js`, `chat.js` | the same |
| evaluation | `scripts/grounding_*.py`, `tests/fixtures/grounding_eval/` | [EVALUATION_METHODOLOGY.md](EVALUATION_METHODOLOGY.md) |
| speed and memory | `scripts/bench_scale.py` | [PERFORMANCE_RESULTS.md](PERFORMANCE_RESULTS.md) |

## Repeat the evaluation

Start two llama.cpp servers (a chat model on 18081 with `-c 4096`, nomic-embed-text on 18082 with `--embedding`), then:

```bash
python scripts/grounding_run.py --mode strict --split dev --llm-url http://127.0.0.1:18081/v1 --llm-model smollm2 --embed-url http://127.0.0.1:18082/v1 --cache ~/.cache/airag-eval --out strict.jsonl
```

```bash
python scripts/grounding_grade.py --split dev strict.jsonl
```

For RC3 add `--tree <checkout of ca37008> --mode rc3`. With `--cache`, a change of the check can be measured on the same
drafts in seconds.

## Rules for further work on grounding

* Tune on `dev` and `dev2` only, and do not expect much of it: a day of corrections that raised the right answers there hardly moved the
  held-out result. The held-out split has now been graded twice; for a further round of tuning a new one is needed. `heldout.sha256`
  notices changes, not reading.
* Test every change of the check with statements about documents it has not seen, and write them before running it. Fitted to known
  examples it looked right (0 errors) while 70 of 143 new wrong statements passed. Let somebody else look for harm: the fourth review
  found that a rule made to save right answers cut conditions off sentences.
* A rule that lets one more right answer through usually lets wrong ones through as well. Look at both numbers.
* Do not show a score. A share of matching words is not a probability.
* The raw draft of a strict answer must never be streamed, stored or logged. Only the sentences that failed the check are kept, in the report, as
  withheld. Tests in
  `tests/integration/test_grounding_modes.py` pin that.
