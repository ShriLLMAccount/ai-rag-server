# Scripts of the RC10A review

They examine the frozen commit `9b72d87` and change nothing in it. All data is invented. None of them contacts anything outside the computer.

> A script marked **DEMONSTRATES EXISTING DEFECTS** ends with an error, or prints `DEFECT`, on RC9. That is the expected result. These are not tests of the project's own suite, and pytest does not collect them.

## Set-up

```bash
git worktree add /tmp/airag-rc9 9b72d872ca64fb5bd80943173f8c0432e879d9ab
```
```bash
python3.12 -m venv /tmp/rc10a && /tmp/rc10a/bin/pip install -e '/tmp/airag-rc9[dev]'
```
```bash
export AIRAG_SRC=/tmp/airag-rc9 PYTHONPATH=/tmp/airag-rc9/backend
```

Then `/tmp/rc10a/bin/python review/rc10a/repro/<area>/<script>.py`. The first lines of every script say what it does, what it needs and what it prints.

| Folder | About | Also needed |
|---|---|---|
| `repro/delta` | changes from RC8 to RC9 | Node 22 for `proxy_errors.mjs` |
| `repro/arch` | settings, documents, module structure | – |
| `repro/sec` | permissions, sessions, redaction, sandbox | Docker and the sandbox image for `sandbox_policy.py` |
| `repro/prov` | providers, costs, connection switch | – |
| `repro/db` | database and deletion | root or an own mount namespace for the full-disk scripts |
| `repro/conc` | concurrency, abrupt ends (`run.sh` starts one or all) | – |
| `repro/dr` | backup and restore | – |
| `repro/rag` | files, search, evidence check | openpyxl, python-docx, python-pptx for two scripts |
| `repro/ui` | the page in Chromium: `python run.py <script>.cjs` | Node, Playwright; axe-core for `axe.cjs` |
| `repro/agent` | coding agent with scripted models; `real_model_tasks.py` with a real one, **only in a container without internet**, because it runs code that a model wrote | pytest |
| `repro/tests` | mutants, determinism, order, network guard; `deterministic_runner.py` can be used again for later versions | – |
| `realmodel` | behaviour with a real local model: streaming, stop, interruption, restart | `llama-server` and a model file |
| `perf` | the application in a container with limits of memory and processors | Docker and an image of RC9 |
| `rag` | the evaluation with its frozen collection | an OpenAI-compatible server for `answers`; optional for `retrieval` |
| `tools` | makes `docs/rc10a/FINDINGS.md` from `findings.json` | – |

Do not run scripts that measure time beside others.

## The evaluation of search and answers

```bash
python review/rc10a/rag/evaluate.py retrieval --corpus review/rc10a/rag/corpus/dev --out /tmp/retrieval.json
```

Judgements of the reader: `rag/human_reading.json` (3B model, all questions) and `rag/samples_reading.json` (1.7B and 7B, samples of 30).

`corpus/heldout` is the held-out set. Every run on it has to be told in the report; it must not be used to adjust anything. `evaluate.py answers` asks a real model, `evaluate.py score` counts, and `rag/drafts.py` compares what the model wrote with what strict mode showed. `rag/totals.py` counts again after the reading in `rag/human_reading.json`. The rules are in `rag/corpus/SCORING.md`; `rag/corpus/validate.py` checks the collection.
