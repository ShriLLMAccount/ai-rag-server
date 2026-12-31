# Text of the pull request

**Not opened. It waits for the owner's approval.**

**Title:** RC9: costs under control, conversations and a workspace for every day, and an evaluation of what it does

**Base:** `claude/funny-knuth-efkleq` (RC8, pull request 8) — **Head:** `claude/quirky-babbage-8603mm` — open as **draft**

---

## What this does

RC8 could connect a model and say what is proven about it. RC9 makes the platform complete enough to work with it every day, and corrects what RC8 promised about costs.

* **Costs and connections.** One gate and one record for every request that can cost something. *Unknown* is never counted as zero. Budgets hold for requests at the same time. A provider in the cloud gets nothing until an administrator has decided; one
  switch limits all connections to the own network or to this computer. **This is not a guarantee that nothing costs money**: AIRAG relies on what a provider says (`docs/rc9/COST_CONTROLS.md`).
* **Conversations**: earlier versions of a question, answers to choose from, search, pins, drafts, a memory of the project, and for every answer what it is based on.
* **Workspace**: search and replace, comparison side by side, acceptance of single files of a change, a bin, history of a file, questions about marked lines. Commands run only in the sandbox after approval, as before; there is no terminal of the host.
* **Documents**: a page with state and passages; XLSX, PPTX, notebooks; PDF and Office files are read in a limited process.
* **Long work**: specifications with milestones, one page with everything that runs or waits, reviews by several models with checked quotations. A requirement counts as satisfied when a test shows it, not when a model says so.
* **Evaluation**: 29 fixed situations of the application without a model, and six sets of questions and tasks for models, with intervals and an honest "within chance".
* **Optional and off**: questions to a search service, each approved word for word, for public projects only; reranking.
* Groq and Cloudflare as presets, written after their documentation and tested with imitations only.

**Defects of RC8 that are corrected**, each with a test (all: `CHANGELOG.md`, "Fixed"):

* Several requests at once could all pass a limit; the cost of a stopped answer was not seen; an entry without a key was asked for its models by itself.
* The cost limit of a review was accepted and ignored.
* A new answer deleted the old one; reading a run in the moment in which it ends was an internal error.
* A private key in a file given along could be sent in part.

The defaults stay: loopback only, no default account, no sandbox, no telemetry, no paid service, no web research, no provider without your doing.

## Results

| | |
|---|---|
| Tests on GitHub ([run 52876227487](https://github.com/ShriLLMAccount/ai-rag-server/actions/runs/52876227487)) | Python 3.12 with Docker sandbox: 3,851 passed on x86-64 and 3,851 on **native ARM64**; Python 3.11: 3,775 passed; browser: 20 passed; none failed |
| Whole journeys | 23 steps from a first conversation to a restored backup, with the real application, a real browser, real containers and played models |
| Fixed situations of the application | 29 of 29, twice the same, also inside the image |
| Moves and upgrades (containers) | from RC8, RC7 and RC6 92 of 92 checks each, from RC5 34 of 34, on x86-64 and ARM64 |
| Real local models | llama.cpp, two small models: 10 and 5 good answers of 14 about documents, 8 and 3 of 10 without; with so few questions the difference can be chance |
| Against RC8 | 4 MB more memory; some milliseconds more for a question; 100 to 160 KB more page code |
| Reviews | twelve internal ones by AI reviewers with contexts of their own, about 180 findings, each corrected with a test or listed in `docs/rc9/KNOWN_LIMITATIONS.md`. **No independent review yet** |

**Never tried:** Gemini, OpenRouter, Groq, Cloudflare, any search service, Kaggle, Colab, any GPU or TPU, the owner's computer.

Details: `docs/rc9/RC9_READINESS_REPORT.md`.

## Upgrade

```bash
git fetch && git checkout <this version>
./airagctl preflight && ./airagctl upgrade
```

The schema goes from 9 to 18. `./airagctl upgrade` makes a verified backup first; the way back restores it. **Different from RC8:** a provider in the cloud without `free_only` gets no request until an administrator has decided about costs. The rehearsal of
the upgrade names those providers. No new dependency.

## Please look at

* `docs/rc9/HANDOFF.md`, "For the independent review": the order in which a mistake would cost most
* `backend/airag/providers/costs.py`, `core/connections.py`: whether a request may leave
* `core/prompt.py`, `core/redaction.py`: what a model gets
* `workspace/`, `gitops/`: what changes files
* `docs/rc9/REVIEW_FINDINGS.md`, section 9: corrections that nobody has reviewed again

Not production-ready.
