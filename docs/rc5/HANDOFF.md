# RC5 handoff

For the next person or agent. Status: [CURRENT_STATE.md](CURRENT_STATE.md). Full report: [RC5_READINESS_REPORT.md](RC5_READINESS_REPORT.md). General rules and commands:
[../../AGENTS.md](../../AGENTS.md), [../HANDOFF.md](../HANDOFF.md).

## Where things are

| Topic | Code | Document |
|---|---|---|
| states, what happens in each | `backend/airag/agent/states.py`, `engine.py` (start here: `drive`, then one handler per state) | [AGENT_STATE_MACHINE.md](AGENT_STATE_MACHINE.md) |
| what a person decides | `agent/service.py` (`decide`, `resume`, `take_over`), `api/routes_agent.py` | [APPROVAL_MODEL.md](APPROVAL_MODEL.md) |
| what a request contains | `agent/briefing.py`, `context.py`, `prompts.py` | [ARCHITECTURE.md](ARCHITECTURE.md) |
| how an answer is read and checked | `agent/protocol.py`, `proposal.py`, `workspace/patches.py` | [TOOL_INTERFACE.md](TOOL_INTERFACE.md) |
| "tests passed" | `agent/testing.py` (`read`, `judge`, `weakened`, `may_hide_tests`) | [APPROVAL_MODEL.md](APPROVAL_MODEL.md) |
| working copy, changes of the user | `agent/workcopy.py` | the same |
| finding files | `agent/repomap.py` | [CODING_EVALUATION.md](CODING_EVALUATION.md) |
| memory | `agent/memory.py` | [PROJECT_MEMORY.md](PROJECT_MEMORY.md) |
| page | `frontend/static/js/agent.js`, `diff.js` | [USER_GUIDE.md](USER_GUIDE.md) |
| benchmark | `scripts/coding_eval.py`, `tests/fixtures/coding_eval/` | [CODING_EVALUATION.md](CODING_EVALUATION.md) |
| speed | `scripts/bench_agent.py`, `bench_scale.py` | [PERFORMANCE_RESULTS.md](PERFORMANCE_RESULTS.md) |
| what reviewers found | | [ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md) |

Tests of the agent use `tests/fixtures/agent_harness.py`: scripted answers, and the tests of a small invented project really run.

## Repeat the benchmark

It needs Docker with the image `airag-sandbox:latest` and an OpenAI-compatible server, for example llama.cpp:

```bash
llama-server -m MODEL.gguf --host 127.0.0.1 --port 18080 -c 16384 -np 1 -t 4 --cache-ram 256 --jinja --alias granite
```

```bash
python scripts/coding_eval.py run --split dev --mode agent --llm-url http://127.0.0.1:18080/v1 --model granite --out agent.jsonl
```

```bash
python scripts/coding_eval.py table agent.jsonl
```

`--mode single` is the comparison: one request with all files, no tests, no correction. The runner approves everything by itself, which is why it only works on
temporary projects. `--one-step` leaves out the plan of the model. A run that was interrupted continues with the same command. Do not run anything else on the machine: a model on a CPU becomes
several times slower. Without `--cache-ram` the model server grows by up to 8 GB.

## Rules for further work

* **Never look at `tests/fixtures/coding_eval/heldout/` to improve the agent.** Its failures were read for the report, after the last change to the agent. So these tasks are used up: write new
  held-out tasks, best by somebody else, before the agent is improved with what was learned.
* An improvement for one model can harm another. Look at the requests in the `.trace` file next to a result before changing a prompt: most failures of small models that looked like bad
  programming had a cause in the request.
* Nothing that a model says may set a state, a verdict or a permission. If a new feature needs that, the design is wrong.
* A change of the working copy must go through `Engine.forget_tests`. Evidence that outlives its content was the most serious defect of the review.
* A new pattern over text from outside goes into `tests/unit/test_rc5_hostile_text.py`.
* A command that a person approved must not be changed, not even improved.

## Traps

* Several applications on one Docker engine remove each other's containers at start (`cleanup_orphans`).
* The state of a run is in the database only. `Harness.settle` drives a run until it needs a person; in the application the loop does that.
* `transition` compares `rev`. After any change of a run, load it again before the next one.
* Copies are owned by user 1000 in the sandbox. Tests as root need `_own_test_copy`; CI runs as an ordinary user.
