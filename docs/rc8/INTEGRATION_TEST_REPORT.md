# Integration test report of RC8

Does everything work together, from an empty installation to an answer with sources? This is judged apart from whether the answers are good.
Everything ran in the development container (4 virtual cores, 16 GB, no GPU) on 2026-12-29 unless another place is named.

| Kind | Meaning |
|---|---|
| **Real model** | llama.cpp or Ollama with open weights computed the answer |
| **Prepared server** | a program of this repository answered over HTTP the way a provider's description says |
| **Simulated** | the built-in provider without a model |

## The way of a user

Data: an invented ferry company ("ferrydesk"), part of the package and offered in the browser as a sample project. Three documents, a small program with tests.

| Step | Real model | Browser |
|---|---|---|
| Import the project, build the index | yes | prepared server |
| Find passages, by keyword and by meaning | yes: 8 of 8 questions had the right file among the sources | prepared server |
| Ask, see the answer grow, see sources and what is confirmed | yes | prepared server |
| Questions without an answer in the documents | yes; one of two was answered with a guess in the assisted mode | – |
| Stop an answer, ask again | yes | prepared server |
| Choose a model, change the provider in the middle of a conversation, keep the history | yes, in the application without a browser | prepared server |
| Try an embedding model, use it, exchange it for one with other dimensions | yes: 768, then 1024 | prepared server |
| Agree before text goes to an embedding model elsewhere, take that back | – (no such service was contacted) | prepared server |
| Provider off, rate limit, refused message | off: yes | prepared server |
| Coding agent: requirements, plan, approval | plan with a real model: yes, right file in one of two runs | simulated |
| Coding agent: change, isolated tests, review of the patch, taking it back | not repeated; measured with real models in [RC6](../rc6/CODING_EVALUATION.md) | simulated, tests in Docker |
| Agent or review interrupted by a restart | – | prepared server; in tests that start from the state a crash leaves in the database, not in the browser |
| Job by hand: write it, look at it, answer it with the notebook script, import the result | yes, with sources, 9 s | prepared server |

`airag try` walks through most of this by itself and writes a report. Results of all runs: [LOCAL_INFERENCE.md](LOCAL_INFERENCE.md#results-with-real-models).

**Works together:** yes in every recorded run. **Quality:** 8 to 9 of 10 answers right with a model of 1.7 billion parameters, 4 of 10 shown in strict mode. Ten
questions show that the parts fit, not how good a model is.

## Repeated on the corrected state

After each round of corrections the tests with real servers ran again, the last time on the final code (`tests/live`, each time 10 passed, 3 skipped because they
need an outside service or a setting that was not given). `airag try` was repeated as well: 8 of 8 sources, 9 of 10 answers.

| | Result |
|---|---|
| Server killed while it answered | the message is `interrupted`, 101 to 155 characters were kept, the reason is shown |
| Question while it was off | error after 0.01 s with the reason |
| Question after the restart | answered; the earlier conversation went along. In the last run the small model said all the same that it cannot remember |
| Test with everything ticked | connection, list, answer, streaming, counts, context, given form, stop: passed. Tools and images: "this model cannot", which is true |
| Job by hand | the right answer with sources |
| Embedding model exchanged | 768 to 1024 dimensions; the right document first |
| Document longer than the embedding model takes | found by keyword only, the others by meaning too |
| Ollama | list, answer, counts, context, embeddings: passed |

## Container

The application in its container, llama.cpp on the host, reached over Docker's bridge: worked, 9 of 10 answers. Memory: application 60 MB, broker 39 MB,
llama.cpp 4.0 GB for answers and 0.5 GB for embeddings.

## Notebook

The Colab notebook was run from the first to the last cell on this computer. It downloaded llama.cpp and the model, checked both, built the program
(148 s), answered a job and wrote a result that the application accepted. Memory plans for GPUs, the CUDA build and everything about TPUs were **not** run:
[COLAB.md](COLAB.md), [KAGGLE_GPU.md](KAGGLE_GPU.md), [KAGGLE_TPU.md](KAGGLE_TPU.md).

## Do the tests notice the defects?

New tests were run against the old code, in a copy of it.

| Tests | Against | Result there | Now |
|---|---|---|---|
| Protocols of providers | RC7 | 53 of 69 fail | pass |
| Jobs | RC7 | 23 of 25 fail | pass |
| Embeddings | RC7 | 27 of 44 fail | pass |
| Reviews: costs | the reviewed commit | 32 of 36 fail | pass |
| Reviews: adapters and settings | the same | 74 of 83 fail | pass |
| Reviews: document search | the same | 26 of 26 fail | pass |
| Reviews: notebooks | the same | 18 of 18 fail | pass |
| Reviews: interface | the same | cannot be loaded, because a function they use did not exist; the browser steps below cover the same corrections | pass |
| Browser: providers | the same | most new steps fail; some of these only because an earlier step had failed | all steps pass |
| Two reviews of the corrected state | the commit that they looked at | 46 of 51 fail, and all 3 for notebooks | pass |
| Third review, of the last corrections | the commit that it looked at | 18 of 19 fail, one of them because a parameter is new; and one browser step | pass |
| `airag try` ended from outside | the same | 3 of 3 fail | pass |
| Vendors' documentation, and the review of that change | the commit before / the commit that was reviewed | 34 / 14 of 51 fail | pass |
| Result of a backup check on the status page | the commit before | 1 of 1 fails | pass |

The tests that pass on the old code too hold on to behaviour that must stay.

## Not tested

Gemini, OpenRouter, vLLM, LM Studio, Kaggle, Colab, any GPU or TPU, the target laptop, a second physical computer, days of use with a real model, a screen
reader. What the owner can try, in order: [OWNER_TEST_CHECKLIST.md](OWNER_TEST_CHECKLIST.md).
