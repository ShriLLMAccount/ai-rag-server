# Model and provider compatibility (RC4)

Changes and evidence since [rc3/PROVIDER_COMPATIBILITY.md](../rc3/PROVIDER_COMPATIBILITY.md). **No external service was
contacted with a credential, and no accelerator or notebook platform was used.**

## Models used for the measurements

All runs: llama.cpp built from the hash-checked source package of `llama-cpp-python` 0.3.38 (commit `f5e6915`), 4 virtual
CPUs, no GPU, context 4,096. Files come from Docker Hub's `ai/` namespace and were checked against the registry digests.
None is in the repository and none needs code from its author.

| Model | File | SHA-256 | Licence as shipped | Use |
|---|---|---|---|---|
| SmolLM2-1.7B-Instruct | Q4_K_M GGUF, 1.06 GB | `61b6f90d…` | none in the image; Apache-2.0 on the publisher's model card (seen through a web search, 2026-12-22) | RC3 baseline and RC4 |
| Granite 4.0 Micro (3B) | Q4_K_M GGUF | `c65ae1b2…` | licence text in the image | second family |
| Qwen3-1.7B | Q4_K_M GGUF | `b139949c…` | **none in the image**; copies of the model card say Apache-2.0, the publisher's own card was not seen | development checks |
| nomic-embed-text-v1.5 | f16 GGUF | `f7af6f66…` | Apache-2.0, in the image | embeddings (768 values) |

## What strict mode asks of a model

It should follow an instruction to answer in a small JSON object. Everything beyond that is optional:

| Server or model | Behaviour |
|---|---|
| supports a JSON schema | the schema is sent in the form the API documents; malformed output is rare |
| refuses the schema (HTTP 400/422) | asked once more without it; remembered for that model until the restart or a configuration change |
| ignores the schema | plain text is accepted and checked in the same way |
| reasoning models | thoughts are not part of the draft. Turn thinking off for small models: it uses the output limit |

| Adapter | How the schema is sent | Evidence |
|---|---|---|
| llama.cpp (`openai_compatible`) | `response_format: {type: json_schema, …}` | real local model |
| OpenRouter (`openai_compatible`) | the same; support differs per model and is reported by discovery | fixtures |
| Gemini | `generationConfig.responseMimeType` + `responseJsonSchema` | fixtures; field names from Google's API description |
| Ollama | `format` | fixtures; field names from the official Python package |
| worker pool, batch | the job says what is wanted; the worker sends `response_format` to its server | loopback |

## Review of the adapters against the official packages

The documentation pages of Google, OpenRouter and Ollama are blocked in this environment. The adapters were compared with
Google's machine-readable API description (`generativelanguage` `v1beta`, revision 20261221) and the official Python
packages `google-genai` 3.12.0, `openai` 3.74.1, `openrouter` 1.3.337 and `ollama` 0.6.5. That shows field names and
types, not the behaviour of the services.

| Finding | Effect before | RC4 |
|---|---|---|
| Gemini finish reason `CONTINUATION` | shown as blocked by policy | "stopped at the length limit" |
| Gemini `MALFORMED_RESPONSE`, `MALFORMED_FUNCTION_CALL`, `UNEXPECTED_TOOL_CALL`, `TOO_MANY_TOOL_CALLS`, `MISSING_THOUGHT_SIGNATURE` | shown as blocked by policy | provider failure |
| OpenRouter stream that ends with `finish_reason: "error"` | **stored as a complete answer** | provider failure |
| `finish_reason: "content_filter"` | **stored as a complete answer** | refusal by the provider |
| Ollama `think` in the model settings | sent among `options`, where it has no effect | sent as its own field |

Known and left as it is:

* Gemini marks the top-level `taskType` and `outputDimensionality` of an embedding request as deprecated in favour of
  `embedContentConfig`. Google's own package still sends the old fields to this API.
* `temperature` is accepted and ignored by Gemini 3.6 Flash and later, according to the API description.

## Settings that helped

* Qwen3 without its thinking phase: `generation = { chat_template_kwargs = { enable_thinking = false } }` for llama.cpp,
  `generation = { think = false }` for Ollama.
* nomic-embed-text needs its prefixes: `embedding_doc_prefix = "search_document: "`, `embedding_query_prefix = "search_query: "`

## Notebooks (Kaggle, Colab)

Reviewed, unchanged, **still never run on the platforms**. Batch mode is the default, runs are bounded, there is no
keepalive, and accelerators other than those named in the notebooks stay marked as experimental. Whether a platform's
terms permit the use is for the owner to check.
