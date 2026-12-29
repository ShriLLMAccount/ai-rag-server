# Embeddings

Keyword search always works and needs no model. An embedding model lets AIRAG also find passages that mean the same in other words.
Its provider is chosen on its own, so any combination is possible:

| Answers | Embeddings | Leaves the computer |
|---|---|---|
| local | none, or the built-in word hash | nothing |
| local | local | nothing |
| local | outside | **the text of every indexed document**, and every question |
| outside | local or none | the question and the passages found for it |
| outside | outside | both of the above |

A private or sensitive document is embedded only by a provider that is approved for its classification. The others stay searchable by
keyword.

## Choosing or changing a model

Admin → Embeddings, or in the configuration file. The model is tried first with three invented sentences. AIRAG then shows for every
project what a new index would mean: how many documents and characters, of which classification, to which provider and address.

* **Nothing is sent to a provider outside this computer before you agree**, per project. The agreement holds for this model at this
  address. If either changes, you are asked again. On the command line: `airag reindex --send-outside`.
* Vectors of different models are never compared. After a change, search by meaning pauses for a project until its index is complete, and
  the result says so. Keyword search goes on.
* A changed revision, prefix or dimension counts as another model. A changed address alone does not: the vectors stay valid, but you are
  asked again before anything is sent there.

## When something fails

| Event | What happens |
|---|---|
| Provider off, limit reached, or stopped half way | the keyword index is complete; the next run continues with the documents still waiting |
| A document that the model refuses, for example because a passage is too long | that document is found by keyword only and counted |
| Another number of dimensions than before | the old vectors are not used; the project has to be indexed again |
| Provider changed during a run | the vectors of that run are not used for the new one |

## Prefixes

Many models were trained with different beginnings for documents and questions, and find less without them.

| Model | Documents | Questions |
|---|---|---|
| nomic-embed-text v1.5 | `search_document: ` | `search_query: ` |
| E5 (multilingual-e5, e5-base) | `passage: ` | `query: ` |
| EmbeddingGemma | `title: none \| text: ` | `task: search result \| query: ` |
| Qwen3-Embedding | – | `Instruct: Given a question, retrieve passages that answer it\nQuery:` |

They come from the descriptions that the publishers give with the models. Only the first and the last were used in a real run here.

## What was tested

| Model | Server | Dimensions | Result |
|---|---|---|---|
| nomic-embed-text v1.5 F16 | llama.cpp and Ollama, real | 768 | sample project indexed (30 passages in 2.5 s), right document found first |
| Qwen3-Embedding 0.6B Q8_0 | llama.cpp, real | 1024 | same, after a change from the first model (9 s) |
| Gemini embeddings | simulator only | – | request and answer follow the published description; **never run for real** |
| Embeddings at OpenRouter | simulator only | – | only with a price of zero in the provider's own list; **never run for real** |

Interruptions, exchanged models, several projects, consent, empty documents and Unicode are covered by 27 tests with a prepared server
(`tests/integration/test_rc8_embeddings.py`).

An index of 2000 files and 40 000 passages took 8.1 s without a model. The time for embeddings comes on top and depends only on the model
server.
