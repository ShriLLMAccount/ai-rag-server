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
| `rag` | the evaluation with its frozen collection | an OpenAI-compatible server for `answers`; optional for `retrieval` |
| `tools` | makes `docs/rc10a/FINDINGS.md` from `findings.json` | – |

Do not run scripts that measure time beside others.

## The evaluation of search and answers

```bash
python review/rc10a/rag/evaluate.py retrieval --corpus review/rc10a/rag/corpus/dev --out /tmp/retrieval.json
```

`corpus/heldout` is the held-out set. Every run on it has to be told in the report; it must not be used to adjust anything. The rules are in `rag/corpus/SCORING.md`; `rag/corpus/validate.py` checks the collection.
