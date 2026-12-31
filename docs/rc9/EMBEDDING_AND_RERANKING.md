# Embeddings, reranking, and which model fits which machine

Three slots that do not depend on each other: the model that **answers**, the model that turns text into numbers for the **search by meaning** (embedding), and, new in RC9, one that looks at the found passages again and puts them into
a better **order** (reranking). Every one of them can be off, or run at another place, without the others.

## Embeddings: unchanged since RC8

The rules of RC8 were read again and kept ([docs/rc8/EMBEDDING_COMPATIBILITY.md](../rc8/EMBEDDING_COMPATIBILITY.md), tests `test_rc8_embeddings.py`, `test_rc3_embedding_consistency.py`):

* Vectors are stored under a key made of provider, model, revision, dimensions, normalisation, prefixes, length limit and the format of the text. If one of them changes, the old vectors are not used for the new model and never compared with its vectors.
* A new embedding model outside this computer gets no text of a project before its owner has agreed for that project. The agreement holds for this model at this address, and it can be taken back.
* While the vectors are built again, search works with words. A document that has no vector yet is still found that way.
* A server that suddenly returns another number of dimensions is stopped. Its vectors are not mixed in.
* Without any model there is a built-in one (counts of parts of words). It finds other forms of a word, not its meaning.

## Reranking: a third slot, off by default, experimental

**Administration → Embeddings → Order of the passages**, or `PUT /api/admin/reranking`.

| Choice | What it does | What it needs |
|---|---|---|
| off (default) | the order of the search | nothing |
| words | counts how many important words of the question a passage has, and how close together | nothing |
| a model | asks a reranking model with `POST /v1/rerank` (llama.cpp, vLLM and others offer it) | a server **on this computer** that you start yourself. The application downloads nothing |

What it keeps to:

* The first 12 passages (2 to 40) are looked at again, each up to 2,000 characters, for at most 20 seconds. All three can be changed.
* **A search never fails because of it.** Too slow, broken, not approved, switched off: the order of the search stays, and the details of the answer say why. After three failures in a row it pauses for a minute.
* **Only providers on this computer.** The question and the best passages of a project would go there for every single question, and nobody agreed to that for a computer elsewhere. A service on the internet is intentionally
  unsupported; another computer of your own is deferred, because it would need the same agreement per project that embeddings have.
* The class of the project is checked at every question. A provider that lost its approval is not asked again.
* Failures of the reranking model do not take the same provider out of use for conversations.
* *Try it* on the page shows on invented passages what would move, before anything is changed.

## What it brings: measured

Real models on the shared development container (4 cores of an x86-64 server, no GPU, llama.cpp), 2026-12-30, with `scripts/eval_reranking.py`. Embeddings: `nomic-embed-text-v1.5` (F16, 0.27 GB file, 0.29 GB of memory). Reranking:
`qwen3-reranker` 0.6B (F16, 1.2 GB file, **1.7 GB** of memory). Two invented projects with frozen questions: *Tideline* (34) and *FleetDesk* (19). The numbers say in how many questions a right passage was first, among the first three, and the share
of right passages among the first five. "Better" and "worse" count questions whose first right passage moved. Other tests ran on the same computer, so the times are high rather than low. All numbers: [results/reranking.json](results/reranking.json).

| Search | Order | Tideline: first / first three / of five | better, worse | FleetDesk: first / first three / of five | better, worse | Time per question (middle, slowest twentieth) |
|---|---|---|---|---|---|---|
| words | as found | 0.88 / 0.94 / 0.93 |  | 0.83 / 0.89 / 0.85 |  | 2 ms, 2 ms |
| words | words | 0.88 / 0.94 / 0.93 | 2, 2 | 0.83 / 0.89 / 0.87 | 1, 1 | 2 ms, 3 ms |
| words | model | 0.94 / 0.97 / 0.95 | 3, 1 | 0.89 / 0.89 / 0.87 | 1, 0 | 2.8 s, 5.6 s |
| built-in vectors | as found | 0.62 / 0.78 / 0.84 |  | 0.72 / 0.89 / 0.87 |  | 1 ms, 2 ms |
| built-in, both | as found | 0.88 / 0.97 / 0.96 |  | 0.83 / 0.89 / 0.85 |  | 3 ms, 4 ms |
| built-in, both | words | 0.84 / 0.97 / 0.96 | 2, 3 | 0.83 / 0.89 / 0.87 | 1, 1 | 4 ms, 4 ms |
| built-in, both | model | 0.97 / 1.00 / 0.98 | 4, 1 | 0.94 / 0.94 / 0.93 | 2, 0 | 7.5 s, 26.0 s |
| embedding model | as found | 1.00 / 1.00 / 0.97 |  | 0.94 / 0.94 / 0.95 |  | 33 ms, 42 ms |
| embedding model, both | as found | 0.91 / 1.00 / 0.98 |  | 0.89 / 0.89 / 0.90 |  | 35 ms, 44 ms |
| embedding model, both | words | 0.84 / 1.00 / 0.96 | 0, 3 | 0.83 / 0.89 / 0.90 | 0, 1 | 38 ms, 55 ms |
| embedding model, both | model | 0.97 / 1.00 / 0.98 | 3, 1 | 1.00 / 1.00 / 0.95 | 2, 0 | 7.7 s, 17.3 s |

What this says, and what it does not:

* **The built-in word order brings nothing.** It made more questions worse than better (11 to 6), and next to a real embedding model it only did harm. It stays, because it costs nothing and shows how the slot works, but it is off and labelled experimental.
  Its weights were not adjusted to these questions afterwards; that would only have made the table look better.
* **The model puts more right passages first**: in 15 cases a question got better, in 3 the same one got worse. It costs several seconds per question on a processor (2 to 8 in the middle, up to 26). On the target computer, an older laptop
  with four cores, expect more; that was not measured.
* **What it makes worse** is one question of Tideline (`x-stale`), every time: a passage that calls itself outdated sounds more like the question than the valid one.
* **A small embedding model brings most of that for a fraction of the time and memory.** Search by meaning alone had a right passage first for every question of Tideline and for 17 of 18 of FleetDesk, in about 35 ms. Only together with the
  reranking model were all 18 right. So: first an embedding model, and a reranking model only if an evaluation with your own questions shows that it is worth the seconds.
* Next to the embedding model, adding the search by words ("both") was a little worse here than meaning alone. The default of the application is still both: codes and names, which these questions ask for only sometimes, are found by words.
* 53 questions about two small invented projects are few (50 of them have an answer). One question is 3 to 6 points. This is no general statement about these models.

Repeat it with your own server: `python scripts/eval_reranking.py --help`. The page **Evaluation** has a box *Use the reranking of this installation* for quality runs, so that two runs with and without it can be compared.

## Which model fits which machine

`workers/common/airag_fit.py` calculates before you download anything. It needs only Python, contacts nothing and starts nothing.

```
python workers/common/airag_fit.py                                   # this computer, all models of the catalogue
python workers/common/airag_fit.py --on t4x2 --context 32768         # Kaggle's two GPUs
python workers/common/airag_fit.py --on ram:16 --beside 1.5          # 16 GB of memory, 1.5 of it for something else
python workers/common/airag_fit.py --on gpu:24,24 --model file.gguf  # a machine you think about; the head of your file is read
```

It counts the weights as they are stored (all of them, not only the active ones of a mixture of experts), the memory of the context for each answer at the same time, the buffers for calculating, and what else lies in the same memory. **Two graphics cards are
two memories, not one**: the largest share of a card decides, together with the reserve that every card needs.

| Word | What it rests on |
|---|---|
| measured | you measured it yourself on this hardware and gave the file with `--measured` |
| verified | a real run of the project showed that this model works on this kind of hardware; the numbers are still calculated |
| compatible, marginal | calculated: fits with room; fits barely, or would be slow |
| unsupported | calculated: does not fit, or the format is for other hardware |
| unknown | something that the calculation needs is not known |

**Nothing of this project was ever run on a GPU or a TPU**, so no entry for them says more than *compatible*. For a computer of 16 GB without a graphics card the table says: models of 1.5 to 4 billion parameters fit, 7 to 8 billion fit
but are slow, larger ones do not. The Colab entry assumes one T4; Colab promises no particular card, so run it with `--on this` in the notebook. The estimates of RC8 for the notebooks themselves are unchanged
([docs/rc8/HARDWARE_REQUIREMENTS.md](../rc8/HARDWARE_REQUIREMENTS.md)); this command uses the same calculation.

## Evidence

| What | Kind of evidence |
|---|---|
| Rules of the slot, privacy, failures, pause, evaluation | `tests/integration/test_rc9_reranking.py`, with imitated servers |
| The interface of the reranking server | real: llama.cpp `POST /v1/rerank` in the container |
| Table above | real models, one container; not the target computer |
| Hardware | calculated; `tests/unit/test_rc9_fit.py` checks the arithmetic, and one model was really run on a processor |
