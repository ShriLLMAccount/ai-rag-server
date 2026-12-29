# Text of the pull request

> **Corrected by RC9:** where this text says or suggests that nothing can cost money by accident, or that at most one request can, it promises too much. Requests that ran at the
> same time could all cost something, and the cost of a stopped answer was not seen. The description of pull request 8 is right. What applies since RC9: [../rc9/COST_CONTROLS.md](../rc9/COST_CONTROLS.md).

**Not opened. It waits for the owner's approval.**

**Title:** RC8: connect a model, know what is proven about it, and know what leaves the computer

**Base:** `claude/relaxed-allen-nysc12` (RC7) — **Head:** `claude/funny-knuth-efkleq` — open as **draft**

---

## What this does

RC7 could be installed and moved, but connecting a model meant editing files, and nothing said whether it worked. With RC8 a provider is set up, tested, used
and exchanged in the browser, and every statement about it says how it is known.

* **Providers in the browser**: llama.cpp, Ollama, another computer, Google AI Studio, OpenRouter (free models only), notebooks. A test with real requests; "reachable", "key accepted" and
  "a model has answered" are different things.
* **Embedding model chosen apart from the answering model.** It is tried first. Text goes to one outside the computer only after the owner of the project agreed, and that can be taken back.
* **Nothing costs money by accident**: `free_only` checks the price list before every request and stops at the first reported cost; a request that a cloud provider may have processed is not repeated; nobody
  steps in who was not named.
* **Jobs for notebooks** that are carried by hand: see what is sent, run it on Kaggle or Colab, import a result that names the model. Three notebooks that refuse what does not fit before anything is downloaded.
* **`airag try`** and a sample project: ten questions through the whole application, and a report without private things.

**Defects of RC7 that are corrected**, each with a test (all: `CHANGELOG.md`, "Fixed"):

* An answer that broke off could be stored as complete; 53 of 69 new protocol tests fail on RC7.
* A provider with any address could be called "local" and then got `local_only` data.
* An index run went on sending documents after their approval was withdrawn.
* A request could be sent twice to a paid service; a review repeated a cloud step after a restart.
* Error texts could contain the key.

The defaults stay: loopback only, no default account, no sandbox, no telemetry, no paid service, no provider without your doing.

## Results

| | |
|---|---|
| Tests on GitHub | Python 3.12 with Docker sandbox: 3,083 passed on x86-64 and 3,083 on **native ARM64**; Python 3.11: 3,013 passed; browser: 7 passed; none failed |
| Do the new tests notice the defects? | On the RC7 code 53 of 69 fail for the protocols, 23 of 25 for batches, 27 of 44 for embeddings |
| Moves and upgrades (containers) | from RC7 and RC6 92 of 92 checks each, from RC5 34 of 34, on x86-64 and ARM64 |
| Real local models | llama.cpp and Ollama with a 1.7B model on four processor cores: 8 of 8 sources, 8 to 9 of 10 answers with assisted grounding, 4 of 10 strict with keyword search only |
| Colab notebook | all cells on the development computer, **not on Colab** |
| Against RC7 | as fast within the noise, 3 MB more memory |
| Reviews | ten, by AI reviewers with fresh contexts; findings corrected with tests, or listed in `docs/rc8/KNOWN_LIMITATIONS.md` |

**Never tried:** Gemini, OpenRouter, Kaggle, Colab, any GPU or TPU, the target laptop. The adapters were compared with the vendors' documentation (read on 2026-12-29) and tested against prepared servers.

Details: `docs/rc8/RC8_READINESS_REPORT.md`.

## Upgrade

```bash
git fetch && git checkout <this version>
./airagctl preflight && ./airagctl upgrade
```

The schema goes from 7 to 9. `./airagctl upgrade` makes a verified backup first; the way back restores it. Different from RC7: a provider at the address of another computer is no longer "local" and gets no `local_only`
data; unknown settings in `providers.toml` switch that provider off instead of being ignored. The rehearsal of the upgrade names both. No new dependency.

## Please look at

* `backend/airag/providers/registry.py` and `openai_compatible.py`: everything that decides whether a request may be sent
* `backend/airag/retrieval/service.py`: consent, and what is embedded where
* `workers/common/airag_runtime.py`: what the notebooks download and start
* `docs/rc8/SECURITY_REVIEW.md` and `docs/rc8/KNOWN_LIMITATIONS.md`

Not production-ready.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_018uPxKnP1KArQ7cmURNzgeM
