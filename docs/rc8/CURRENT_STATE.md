# RC8 current state

Branch `claude/funny-knuth-efkleq`, based on RC7 `7f5260027f3485ac1445f72822a2e18c9bd0419e`. Target version `0.1.0rc8`.

* **Objective:** reached; the owner decides what comes next.
* **Done:** milestones 1 to 6 (audit, adapters, notebooks and jobs, embeddings, real local models, interface), and all findings of the
  six internal reviews of commit `fb3c3c5` and of the four later ones (two of `06f17d5`, `e340919`, `039f90e`), each with a test that fails on that commit where a test is possible.
  Version `0.1.0rc8`, security review, known limits, integration report, compatibility matrix, changelog, README, status documents.
  Full run on Python 3.13, real servers again, upgrade from RC7 in containers, comparison with RC7.
  Milestone 7: documentation of Google, OpenRouter, Ollama, Kaggle and Colab read in the original; what differed is corrected (`test_rc8_official_pages.py`).
  Temporary servers, models, containers and copies are removed.
* **Remaining:** nothing that can be done without the owner. Not opened: the pull request ([text](PULL_REQUEST_DRAFT.md)).
* **Latest verified commit:** `6d896b4`, the last one that changed code or tests ([run](https://github.com/ShriLLMAccount/ai-rag-server/actions/runs/52581520981), every job passed); after it only documents changed.
* **Blockers:** none. What needs a key, an account or hardware is for the owner: [OWNER_TEST_CHECKLIST.md](OWNER_TEST_CHECKLIST.md).

## Commands

```
.venv/bin/ruff check . && .venv/bin/python scripts/build_notebooks.py --check && python3 scripts/secret_scan.py --staged
.venv/bin/python -m pytest -q -ra
```

## Resume

Read this file, then [WORK_LOG.md](WORK_LOG.md), then the readiness report, sections 9 and 10.
