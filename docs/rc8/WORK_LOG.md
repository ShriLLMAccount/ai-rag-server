# RC8 work log

Newest last. Dates are UTC. Tests ran in the development container unless stated otherwise.

## 2026-12-29 — baseline

* Branch set to the RC7 commit `7f526002`; its CI run was green.
* Baseline: 2553 tests, 2540 passed, 11 skipped, 2 expected failures (Python 3.13, x86_64, Docker available).
* Audit written; 24 findings.

## 2026-12-29 — provider adapters, repeated requests, capabilities (milestones 1 and 2)

* All adapters for HTTP providers now go through one guarded path. The guard for `free_only`, the check that a model stays where the
  provider is declared to be, the handling of broken streams and of half characters exist once (P1–P4, P6, P12).
* A request that a cloud provider may have processed is not repeated automatically, in the chat, the coding agent and the reviews (P5).
* Image input is decided per model (P7). Settings that a model refuses can be left out (`omit_params`).
* Results of tests are kept per provider and model (migration `0008`) and are dropped when the provider is changed. The diagnosis can
  also try structured output, tool calls, image input and cancellation. Every statement about a capability names its source (P8).
* Gemini: reasons for an early end and retired models are explained (P10). Ollama no longer shortens texts for embedding (P11).
* Two older tests expected the defective behaviour and were rewritten: a name ending in `:free` as a proof of price, and skipped stream
  events. The fake Ollama servers of the older tests now answer the request for the list of models.
* New tests: 69 in `test_rc8_provider_protocols.py`, 24 in `test_rc8_provider_status.py`. Against the RC7 code 53 of the 69 fail; the
  other 16 pin behaviour that was right before.
* Whole suite on a snapshot with the adapter changes: 2624 tests, 2610 passed, 1 failed (one more fake Ollama without a list, since
  corrected), 13 skipped or expected.
