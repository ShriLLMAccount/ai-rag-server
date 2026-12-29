# RC8 readiness report

**Status: experimental release candidate (`0.1.0rc8`), not production-ready.** Built with substantial AI assistance on the exact RC7 commit
`7f5260027f3485ac1445f72822a2e18c9bd0419e`. RC8 is about one question: *can somebody connect a model, know what is proven about it, use it, change
it, and know what leaves the computer, without touching the source?* No provider account, no GPU, no TPU, no notebook platform, no physical
machine of the owner and no real data was used, and nobody outside this project has reviewed it.

## 1. Summary

**With models on the own computer: yes.** llama.cpp and Ollama with real open weights went through the whole way: set up, tested, asked, with sources,
stopped, killed, started again, exchanged, with embeddings of 768 and of 1024 dimensions, and with a job carried by hand. Everything worked together in
every recorded run. A model of 1.7 billion parameters gave 8 to 9 right answers of 10; that shows that the parts fit, not that such a model is enough.

**With Gemini and OpenRouter: prepared, not proven.** The adapters were compared with the vendors' documentation, which led to a number of corrections, and pass
tests against servers that answer as described there. No request with a key was ever sent. The owner closes this gap in about 25 minutes with the [checklist](OWNER_TEST_CHECKLIST.md).

**Notebooks: prepared, one of three run for real, and not on its platform.** The Colab notebook ran from the first to the last cell on a computer without
a GPU: it built llama.cpp, downloaded and checked a model, answered a job, and AIRAG accepted the result. Kaggle with two GPUs and the TPU notebook exist,
their arithmetic and order of steps are tested, and nothing about CUDA or a TPU has ever been executed.

**RC7 had real defects here.** 53 of 69 new tests of provider protocols fail on it. An answer that broke off could be stored as complete, a request
could be sent twice to a paid service, a provider with any address could be called "local" and then got the most confidential data, and documents went on being
sent after their approval was withdrawn. These are corrected, each with a test that fails on the old code.

## 2. How to read the evidence

| Word | Meaning here |
|---|---|
| **real model** | open weights computed the answer, on this development computer |
| prepared server | a program of this repository answers the way a published description says |
| simulated | the built-in provider without a model |
| container tested | real containers, set up with `airagctl` |
| compared with official material | documentation, machine-readable description or package of the vendor, read on 2026-12-29; not a run |
| **never** | nobody has seen it work |

## 3. What the assignment asked for

| Goal | State | Evidence |
|---|---|---|
| P0 Local llama.cpp | done | real model; [LOCAL_INFERENCE.md](LOCAL_INFERENCE.md) |
| P0 OpenAI-compatible servers | done | real model (llama.cpp, Ollama), prepared servers for the rest; [PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md) |
| P0 Gemini (AI Studio) | implemented, **not validated live** | compared with Google's documentation, prepared server; [GEMINI_VALIDATION.md](GEMINI_VALIDATION.md) |
| P0 Kaggle, two GPUs, by hand | implemented, **never run there** | notebook steps with stand-ins; [KAGGLE_GPU.md](KAGGLE_GPU.md) |
| P0 Colab, by hand | implemented, run for real without a GPU, **never on Colab** | [COLAB.md](COLAB.md) |
| P1 OpenRouter, free only | implemented, fails closed, **not validated live** | compared with its documentation and its real list of models, prepared server; [OPENROUTER_VALIDATION.md](OPENROUTER_VALIDATION.md) |
| P1 Ollama | done | real model |
| P1 Own computer elsewhere (`private_remote`) | done | prepared server and one computer that was declared as another; no second machine |
| P1 Answers and embeddings from different providers | done | real models; [EMBEDDING_COMPATIBILITY.md](EMBEDDING_COMPATIBILITY.md) |
| P1 Kaggle TPU | experimental, **never run** | calculations only; [KAGGLE_TPU.md](KAGGLE_TPU.md) |
| P2 vLLM, LM Studio | general adapter | prepared server |
| Setup in the browser, levels of proof | done | browser tested, desktop and phone, light and dark |
| Say what leaves the computer, and ask first | done | [SECURITY_REVIEW.md](SECURITY_REVIEW.md) |
| Keep the history when the provider changes | done | real model, browser |
| Sample project and `airag try` | done | real models, container |
| Coding agent with these providers | works; a plan by the small model named the wrong file in one of two runs | real model for the plan only |
| Package for the owner's own tests | done | [OWNER_TEST_CHECKLIST.md](OWNER_TEST_CHECKLIST.md) |

## 4. Tests

GitHub Actions on commit `6d896b4`, the last one that changed code or tests: every job passed ([run 52581520981](https://github.com/ShriLLMAccount/ai-rag-server/actions/runs/52581520981)). The commits after it change documents only.

| Where | Passed | Skipped | Expected failures | Failed |
|---|---|---|---|---|
| GitHub, x86-64, Python 3.12, with Docker sandbox | 3,083 | 14 | 2 | 0 |
| GitHub, **native ARM64**, Python 3.12, with Docker sandbox | 3,083 | 14 | 2 | 0 |
| GitHub, x86-64, Python 3.11 in a container without git and Docker | 3,013 | 66 | 2 | 0 |
| GitHub, browser (headless Chromium, simulated provider) | 7 | 0 | 0 | 0 |
| Development container, Python 3.13, everything including sandbox and browser, commit `e991a10` | 3,087 | 16 | 2 | 0 |
| Development container, real llama.cpp and Ollama | 10 | 3 | 0 | 0 |

After the run on Python 3.13 the order of two steps in the status page was corrected, with one new test; the complete run was not repeated there, only the two test files about it
(42 passed). The reason was a test that failed once on GitHub (`e991a10`) and was right: [WORK_LOG.md](WORK_LOG.md). RC7 had 2,553 tests, RC8 has 3,106.

**Skipped:** 13 need a real model server or an outside account, 1 needs a model file; on 3.13 two more need `shellcheck`, which runs on GitHub. In the
container without git and Docker the tests of those are skipped as well. **Expected failures:** two known gaps in checking statements against
sources, unchanged since RC5.

| Moving and upgrading, in containers | x86-64 | ARM64 |
|---|---|---|
| Move over three machines, from RC7 and from RC6 | 92 of 92 checks each | 92 of 92 checks each |
| Upgrade from RC5, with failures and kills in between | 34 of 34 checks | 34 of 34 checks |

Also passed: image build and smoke test, secret scan of the files and the whole history, `pip-audit`, `ruff`, `shellcheck`, notebooks up to date.

## 5. Real inference

| | Result |
|---|---|
| Right file among the sources | 8 of 8 questions that have one, in every run |
| Right answers, SmolLM2 1.7B | assisted: 8, 9, 9 and 9 of 10; strict with keyword search only: 4 of 10 shown |
| Time per question | 1 to 13 s, one of 30 s; up to 22 s while other tests were running (four virtual cores, no GPU) |
| Speed | 22 tokens per second |
| Memory | application 60 MB, sandbox broker 39 MB, model 4.0 GB, embedding model 0.5 GB |
| Server killed while answering | the text so far is kept and marked; the next question fails at once with the reason; after the restart the conversation goes on |
| Notebook on this computer | build 148 s, download 15 s, start 7 s; result accepted |

### Compared with RC7

Three rounds each with `scripts/bench_server.py`, 1,000 documents, no model; the median, in brackets the smallest and the largest
([raw data](results/bench-server.json)). RC8 is as fast as RC7 within the noise of this machine and needs 3 MB more.

| | RC7 | RC8 |
|---|---|---|
| Start until the first answer | 0.77 s (0.72–0.90) | 0.79 s (0.75–0.84) |
| Memory when idle / after indexing / after all requests | 78 / 88 / 108 MB | 79 / 91 / 111 MB |
| Index 1,000 documents | 2.5 s (2.3–2.5) | 2.7 s (2.4–2.8) |
| Search | 8.2 ms (7.8–9.1) | 9.0 ms (8.9–12.8) |
| Answers per second, 20 browsers at once | 248 (245–248) | 241 (233–243) |
| Backup / restore | 1.0 / 0.4 s | 1.0 / 0.4 s |

## 6. Defects

Corrected: the list under "Fixed" in the [changelog](../../CHANGELOG.md); about ninety findings of six internal reviews and 34 of two more on the
corrected state ([SECURITY_REVIEW.md](SECURITY_REVIEW.md), [WORK_LOG.md](WORK_LOG.md)). A ninth look at only these last corrections found
eight more, five of them made by the corrections; a tenth, after the vendors' documentation had been read, eleven. They are corrected as well.

Known and left: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md). The ones that matter most:

* Nothing was tried with a real account. The first real answer of Gemini or OpenRouter can show a difference that no prepared server knows.
* A free price is at most ten minutes old when it is relied on. If a price is introduced within that time, one request can cost something; then the provider is stopped.
* Whether a Gemini key belongs to a paid project cannot be seen by AIRAG.
* A Gemini model that thinks may use, and cost, up to 8192 output tokens more than the length that you set; `max_output_tokens` of the model limits both.
* A job by hand holds one question.
* *Assisted* shows guesses of a model next to confirmed statements; read the sources.

## 7. Architectures and hardware

x86-64 and ARM64 are built, installed and tested natively in CI. Local models were run on x86-64 only. What fits where: [HARDWARE_REQUIREMENTS.md](HARDWARE_REQUIREMENTS.md);
all numbers for GPUs and TPUs in it are calculations. On the target laptop with 16 GB, a model of 1.7 to 4 billion parameters plus an embedding model fits; larger ones
belong into a notebook or onto another computer.

## 8. Is it ready for the laptop?

**Ready for a trial with a local model and invented or public documents**, following the checklist from A1. For Gemini and OpenRouter: ready for the
validation by the owner, not for relying on it. For private documents: only with a model on the own computer, until the owner has read the terms of a provider and
approved it for that classification.

## 9. Decisions for the owner

1. **Open the pull request?** The text is in [PULL_REQUEST_DRAFT.md](PULL_REQUEST_DRAFT.md); it has not been opened. RC7 is not merged either, so it would go against the RC7 branch.
2. **Which data may leave the computer?** The suggestion for every service outside is `public` only.
3. **Gemini: a project without billing?** Only that rules out costs. AIRAG cannot see it.
4. **Do the rules of Kaggle and Colab allow your use?** They were read ([KAGGLE_GPU.md](KAGGLE_GPU.md#what-kaggles-pages-say), [COLAB.md](COLAB.md#what-googles-page-says)):
   Kaggle allows personal, non-commercial use around data science; Colab forbids workers in free sessions. Jobs by hand are not forbidden by name. The decision is yours.
   The same goes for Gemini: its terms want adults and "professional or business purposes, not … consumer use".
5. **Which model for daily use?** After checklist A, try a model of 4 billion parameters on the laptop, or a larger one by hand in a notebook, and compare with `airag try`.

## 10. Next steps

1. Checklist A on the laptop, about an hour.
2. Checklist B and C with keys of your own, 25 minutes. Put the shape of the real answers, without texts and keys, into the prepared servers.
3. One notebook on two T4, with the small model first. Write down times and memory; the estimates have never been compared with a real GPU.
4. Only then private documents, and only with a model on the own computer.
