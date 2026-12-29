# Provider compatibility

What works with which provider, and how that is known. The words for the evidence are those of [BASELINE_AUDIT.md](BASELINE_AUDIT.md): a prepared
server is not a real one, and an official document is not a run.

## Evidence

| Provider or runtime | Interface in AIRAG | Prepared server | Real model | Official material that was compared | Live service |
|---|---|---|---|---|---|
| llama.cpp | `openai_compatible`, preset `llama_cpp` | yes | **yes**: chat, embeddings, agent, stop, crash and restart | source code | – |
| Ollama | `ollama` (its own interface) | yes | **yes**: chat, embeddings, model list | its documentation, Python package 0.6.5 | – |
| Ollama | `openai_compatible`, preset `ollama` | yes | **yes**, short prompts | the same | – |
| Gemini (AI Studio) | `gemini` | yes | – | Google's documentation and machine-readable description (`v1beta`, revision 20261223), package `google-genai` 3.12.0 | **never** |
| Gemini | `openai_compatible`, preset `gemini` | yes, errors in its form too | – | – | **never** |
| OpenRouter, free only | `openai_compatible`, preset `openrouter`, `free_only` | yes | – | its documentation, its real list of models, package `openrouter` 1.3.337; [see there](OPENROUTER_VALIDATION.md) | **never**, apart from that public list |
| vLLM | `openai_compatible`, preset `vllm` | general, and its own model list | – | package metadata only | – |
| LM Studio, others | `openai_compatible` | general | – | – | – |
| Another computer of yours | any of the above as `private_remote` | yes | on one computer only, declared as another | – | – |
| Kaggle, one or two GPUs | job by hand, or worker | notebook steps with stand-ins | the runner with llama.cpp on a processor | registry and file headers of the models; Kaggle's documentation and rules | **never** |
| Kaggle TPU (experimental) | the same | the same | – | package metadata of `vllm-tpu`; Kaggle's documentation | **never** |
| Colab | the same | the same | **whole notebook, on a computer without a GPU** | Colab's FAQ | **never** |

"Prepared server" stands for tests of this repository in which a program answers the way the description says. They find mistakes in our half
of the conversation. They cannot find a mistake in the description, or a service that behaves differently.

## Operations

| | Chat, streaming | Stop | Model list | Token counts | Answers in a given form | Tool calls | Images | Embeddings |
|---|---|---|---|---|---|---|---|---|
| llama.cpp | real | real | real | real | real | adapter; depends on the model | prepared | real |
| Ollama (`ollama`) | real | real | real | real | prepared | prepared | prepared | real |
| Gemini | prepared | prepared | prepared | prepared | prepared | prepared | prepared | prepared |
| OpenRouter | prepared | prepared | prepared | prepared | prepared | prepared | prepared | prepared; refused with "free models only" |
| vLLM, LM Studio | general adapter | general | prepared | prepared | prepared | prepared | prepared | general |
| Job by hand | whole answer at once | cancel the job | catalogue in the notebook | from the result | no | no | no | no |

"Real": a real model did it on the development computer. What a model does with tools, forms and images depends on the model. *Admin →
Providers → Test*, with the second box ticked, tries it for the model that you use, and the card then says "tested". Until then it says who claims it.

Not supported anywhere: free-form JSON as a mode of its own, sending images or tools with a job by hand, image or sound output, fine-tuning,
reranking models, several answers at once.

## How AIRAG treats them

| | |
|---|---|
| Choosing | a conversation names its provider and model; others step in only if the conversation names them, and the answer says so |
| Costs | cannot be seen for Gemini and OpenAI. For OpenRouter use the entry "free models only" |
| Repeating | once after a refusal that names a wait of at most 30 seconds, or if nothing was sent; never after a cloud provider may have begun |
| Off or slow | the reason is shown, the text so far stays, other providers go on. After three failures in a row a provider is left alone for 30 seconds |
| Context too small | recognised in the words of llama.cpp, Ollama, vLLM, Gemini and OpenRouter; older messages and passages are left out and the notes say so |
| Settings that a provider refuses | `omit_params` for a model leaves out `temperature`, `top_p` and others. Gemini models after `gemini-2` never get the first two |
| Thinking | at Gemini 8192 tokens are allowed on top of the length of the answer; elsewhere the thoughts count towards the length, and an answer that got no further says so |

## Where to go on

| | Setup | Validation by you |
|---|---|---|
| llama.cpp, Ollama | [LOCAL_INFERENCE.md](LOCAL_INFERENCE.md) | [checklist A](OWNER_TEST_CHECKLIST.md) |
| Gemini | [guide](PROVIDER_SETUP_GUIDE.md#gemini) | [GEMINI_VALIDATION.md](GEMINI_VALIDATION.md) |
| OpenRouter | [guide](PROVIDER_SETUP_GUIDE.md#openrouter-free-models-only) | [OPENROUTER_VALIDATION.md](OPENROUTER_VALIDATION.md) |
| Notebooks | [BATCH_WORKFLOW.md](BATCH_WORKFLOW.md) | [KAGGLE_GPU.md](KAGGLE_GPU.md), [KAGGLE_TPU.md](KAGGLE_TPU.md), [COLAB.md](COLAB.md) |
| Embeddings | [EMBEDDING_COMPATIBILITY.md](EMBEDDING_COMPATIBILITY.md) | [checklist A8, B7](OWNER_TEST_CHECKLIST.md) |
