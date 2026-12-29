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

Admin → Embeddings, or in the configuration file. The model is tried first with three invented sentences. AIRAG then shows
what a new index of all projects would mean: how many documents and characters, of which classification, to which provider and address. Before
a project is indexed, the same is shown for it alone.

* **Nothing is sent to a provider outside this computer before you agree**, per project. The agreement holds for this model at this
  address. If either changes, it ends and you are asked again, also if you later go back to the first one. On the command line:
  `airag reindex --send-outside`. Code → Search → *Stop sending* takes it back: from then on neither documents nor questions are sent.
* "This computer" means an address of this computer, whatever the provider is called. A provider with another address cannot be `local`.
* Vectors of different models are never compared. After a change, search by meaning pauses for a project until its index is complete, and
  the result says so. Keyword search goes on. The same is true while a single document waits for its vectors: a search that knows only some
  documents by meaning would push the others down without saying so.
* A changed revision, prefix or dimension counts as another model. A changed address alone does not: the vectors stay valid, but you are
  asked again before anything is sent there.

**After an upgrade from an earlier version.** Those versions did not ask. A project that was embedded by a provider elsewhere stays agreed for
exactly that model at exactly that place; it is not asked again until one of them changes. If `embedding_dimensions` or `embedding_task_type`
was set, the old vectors count as those of another model, because the earlier version did not record these settings: update the index once.
Agreements are only settled when the server starts or somebody changes a provider or the embedding model, never by a command.

## When something fails

| Event | What happens |
|---|---|
| Provider off, limit reached, or stopped half way | the keyword index is complete; the next run continues with the documents still waiting |
| A document that the model refuses, for example because a passage is too long | that document is found by keyword only and counted; *Try them again* sends it once more, for example after the server was started with a larger context |
| The server hangs | a question waits at most 10 seconds for it, then it is searched by keywords. The chat with the same provider is not affected |
| A document is deleted, its classification raised or an approval withdrawn during a run | it counts before the next part is sent, also in the middle of a long document |
| Another number of dimensions than before | the old vectors are not used; the project has to be indexed again |
| Provider changed during a run | the vectors of that run are not used for the new one |

## Prefixes

Many models were trained with different beginnings for documents and questions, and find less without them.

| Model | Documents | Questions |
|---|---|---|
| nomic-embed-text v1.5 | `search_document: ` | `search_query: ` |
| E5 (multilingual-e5, e5-base) | `passage: ` | `query: ` |
| EmbeddingGemma, `gemini-embedding-2` | `title: none \| text: ` | `task: search result \| query: ` |
| `gemini-embedding-001` | – | –; the setting `embedding_task_type` exists for this one only |
| Qwen3-Embedding | – | `Instruct: Given a question, retrieve passages that answer it\nQuery:` |

They come from the descriptions that the publishers give with the models. Only nomic and Qwen3 were used in a real run here.

`gemini-embedding-2` returns 3072 dimensions; `embedding_dimensions` of 768 or 1536 is enough according to Google and makes the index smaller. It reads 8192
tokens of a passage and `gemini-embedding-001` 2048; what is longer is cut off without a word ([Google](https://aistudio.google.com/docs/embeddings), read
2026-12-29). AIRAG's passages are far shorter.

## What was tested

| Model | Server | Dimensions | Result |
|---|---|---|---|
| nomic-embed-text v1.5 F16 | llama.cpp and Ollama, real | 768 | sample project indexed (30 passages in 2.5 s), right document found first |
| Qwen3-Embedding 0.6B Q8_0 | llama.cpp, real | 1024 | same, after a change from the first model (9 s) |
| Gemini embeddings | simulator only | – | request and answer follow the published description; **never run for real** |
| Embeddings at OpenRouter | simulator only | – | with "free models only" they are always refused, because its general list does not contain them; **never run for real** |

Interruptions, exchanged models, several projects, consent and its withdrawal, empty documents and Unicode are covered by tests with a prepared
server (`tests/integration/test_rc8_embeddings.py` and `test_rc8_review_retrieval.py`).

An index of 2000 files and 40 000 passages took 8.1 s without a model. The time for embeddings comes on top and depends only on the model
server.
