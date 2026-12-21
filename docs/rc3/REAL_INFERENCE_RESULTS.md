# Real inference results

Everything on this page was **executed** on 2026-12-21 in the development container unless it says otherwise.
"Real" means an actual pretrained language model produced the output through the application. It does **not**
mean large-model quality, a live external provider, or the target laptop.

## What was validated, and what was not

| Claim | Evidence level | Result |
|---|---|---|
| An actual pretrained LLM generated text through the application (register → discover → stream → persist → restart → RAG → cancel → errors) | **Real local model**, real HTTP, real application process | **Yes** (run 1 below) |
| A genuine semantic embedding model produced vectors that rank by meaning | **Real local model** (direct HTTP check; the application embedding path is covered in SEMANTIC_RETRIEVAL_EVALUATION.md) | Yes |
| Large-model (30B+) reasoning/coding quality | not tested | **No** — a 1.7B model proves the plumbing, not quality |
| Gemini, OpenRouter, Kaggle, Colab, Ollama | not reachable / no credentials | **No** — see PROVIDER_COMPATIBILITY.md |
| Target-laptop speed and memory | not tested | **No** |

## Models and runtime (provenance)

| Item | Value |
|---|---|
| LLM | SmolLM2-1.7B-Instruct, `Q4_K_M` GGUF, 1,055,609,504 bytes, 1.7 B dense parameters, 24 layers, trained context 8192 (served at 4096) |
| LLM source | Docker Hub OCI artifact `ai/smollm2:1.7b-q4_K_M` (Docker's `ai/` namespace). Manifest digest `sha256:20fce676…77d23`; weight-layer digest `sha256:61b6f90dd515fd3bffbd0f6ba716e87555dde77d9b0573a562c2c5e62afc4909`, **verified against the registry digest** by `scripts/fetch_oci_model.py` |
| LLM licence | Apache-2.0 (upstream model SmolLM2; the sibling tag `ai/smollm2:360M-Q4_K_M` carries the licence text as an OCI layer; the 1.7B tag carries none, so the 1.7B licence rests on the upstream model card, which could not be fetched here — Hugging Face is blocked) |
| Embedding model | nomic-embed-text-v1.5, F16 GGUF, 274,290,560 bytes, 137 M parameters, `nomic-bert`, 768-d, mean pooling, trained context 2048 |
| Embedding source | `ai/nomic-embed-text-v1.5:137M-F16`; manifest `sha256:653017dd…ef40d`; weight layer `sha256:f7af6f66802f4df86eda10fe9bbcfc75c39562bed48ef6ace719a251cf1c2fdb` (verified) |
| Embedding licence | Apache-2.0 (licence layer in the OCI manifest) |
| Runtime | llama.cpp `llama-server`, **built here** from the vendored source inside the `llama-cpp-python` 0.3.38 sdist (sdist SHA-256 `0570c973…1e23f` checked against PyPI). Version string `1.0.0-dev (build 1, commit f5e6915)`, GCC 13.3. Flags: `-DCMAKE_BUILD_TYPE=Release -DLLAMA_BUILD_SERVER=ON -DLLAMA_CURL=OFF -DLLAMA_OPENSSL=OFF -DLLAMA_USE_PREBUILT_UI=OFF -DGGML_NATIVE=ON -DBUILD_SHARED_LIBS=OFF` |
| Why not the official image / binaries | `ghcr.io` layers redirect to a blocked host; the llama.cpp GitHub releases are another repository and were not used |
| Weights in the repository | **none** (`*.gguf` is git-ignored; weights live outside the checkout) |

**The binary was built with `-march=native` on a CPU with AVX-512; it will not run on older CPUs.** For the 2015
laptop, rebuild with `-DGGML_NATIVE=OFF -DGGML_AVX2=ON -DGGML_FMA=ON` (Haswell-class and newer have AVX2/FMA; the
laptop's exact CPU is not verified from here).

## Hardware environment

4 vCPU Intel Xeon @ 2.10 GHz (AVX, AVX2, AVX-512, FMA, BMI2), 16 GB RAM, no GPU, Linux 6.18, Python 3.13.

## Measurements (llama-server, 4 threads, context 4096, one slot)

| Metric | Value |
|---|---|
| Start-up to `/health` = 200 (model files in page cache) | 1.6 s (cold-cache time not measured) |
| Peak resident memory, LLM server | 3.16 GB (weights ≈ 1.0 GB mmap + f16 KV cache for 4096 tokens + compute buffers) |
| Peak resident memory, embedding server | 0.52 GB |
| Peak resident memory, the application process (this run) | 113 MB |
| Decode speed (128 tokens, 3 runs) | 14.3 – 15.2 tokens/s (a short 8-token answer measured 19.8 tokens/s) |
| Prompt processing | 105 – 125 tokens/s; a 1,578-token prompt took 12.6 s to first token |
| Streaming | token-by-token SSE; the application relayed 6–7 `delta` events for a 7-token answer; first token 0.53 s after the request for a 86-token prompt |
| Embedding dimensions / norm | 768 / 1.0 (the server L2-normalises) |

These numbers describe this container, not the target laptop.

## Application-path smoke test (`scripts/real_inference_smoke.py`, run 1)

Full result: [results/real_inference_smoke_smollm2_run1.json](results/real_inference_smoke_smollm2_run1.json).
The application ran as its own process (`airag serve`), a recording proxy sat between it and `llama-server` so the
exact request bodies could be inspected, and the data directory was throw-away.

| # | Stage | Result | Evidence |
|---|---|---|---|
| 1 | Register provider (admin API) | pass | HTTP 200 |
| 2 | Health check + model discovery | pass | model id discovered; `context_length` was `null` (**gap, fixed in RC3**) |
| 3 | Real prompt, streamed | pass | "Two plus two equals four." — 6 delta events, usage 86/7 tokens |
| 4 | Restart the application process, reload the conversation | pass | same 2 messages before and after |
| 5a | Retrieval found the right document | pass | top citation `zephyr.md` lines 1-7 (both documents were cited: the corpus has only 2 files) |
| 5b | **Context delivered to the model** | pass | the request body seen by the model server contained the fact, the `SOURCE 1` delimiter and the untrusted-data preamble |
| 5c | Model generated an answer | pass | "The Zephyr-9 maintenance window is every second Tuesday at 03:40 UTC." |
| 5d | Answer correct (substring check, not a quality grade) | yes | |
| 5e | Top citation is the expected file | yes | |
| 6 | Negative question (answer absent) — recorded, not graded | "unknown based on the provided sources" | one sample from a 1.7B model; no robustness claim |
| 7 | Cancel mid-generation | pass | message `cancelled`; `llama-server` `/slots` showed no processing slot afterwards |
| 8a | Missing/invalid API key | pass | `auth: authentication failed (401)` |
| 8b | Unknown model id | recorded | llama-server answers with its single loaded model; no error (server behaviour) |
| 8c | Over-long prompt | **defect found** | the server returned `exceed_context_size_error` (HTTP 400); the application classified it as generic `bad_request` instead of `context_length` — fixed in RC3 with regression tests |

Retrieval, context delivery, generation, answer correctness and citation association are separate outcomes (5a–5e);
a pass in one does not imply another. A single 1.7B answer is an anecdote, not an evaluation.

## End-to-end RAG with a real LLM and a real embedding model

`scripts/real_rag_e2e.py`, executed 2026-12-21: SmolLM2-1.7B-Instruct Q4_K_M (answering) + nomic-embed-text-v1.5 F16
(retrieval), both real, both through the real application process, with recording proxies in front of each so the
exact requests are known. Knowledge base: 8 short documents of **invented** facts ("Kestrel-7 … 2,314 metres", "Loom-3
passphrase prefix tangerine-lattice", …) that no model can know. 9 questions with an answer in the corpus (one is a
paraphrase sharing no words with its source), 3 questions whose answer is **not** in it. Temperature 0, top-3 sources.
Raw: [results/rag_e2e_run3_final_prompt.json](results/rag_e2e_run3_final_prompt.json).

| Outcome (graded separately) | Result | What it does *not* show |
|---|---|---|
| Ingestion + chunking + embedding + index | 8 documents → 8 chunks, 100 % vector coverage, index built in 1.3 s | |
| **Retrieval** — the right document is among the sources | 9 / 9, and **9 / 9 at rank 1** (including the paraphrase "who looks over the logbook of the mountain weather facility each week" → the Kestrel-7 document) | a tiny corpus: with 8 documents, top-3 is easy |
| **Context delivery** — the fact text is in the request the model server received | 9 / 9 | that the model used it |
| **Generation** — a completed answer | 9 / 9 (4–8 s each on this CPU) | quality |
| **Correct answer** (the expected fact appears; substring check, not a grade) | 9 / 9 | reasoning; every question was a single-fact lookup |
| **Model-emitted citation** — the answer cites `[n]` and source n is the right file | **0 / 9** | The model ignored the "cite as [n]" instruction. The *sources list* the UI shows is built from retrieval, not from the model, and was right 9 / 9 — but that list is a statement about retrieval, not about what the model relied on |
| **Negative questions** (no answer in the corpus) | **0 / 3 abstained**: it invented "100 requests per minute" for the Zephyr-12 gateway (the corpus documents a *different* service's limit), a chief executive named after the company, and "the capital of Atlantis is Atlantis" | one run, three questions; a larger model would likely do better. The point is the *application* behaviour: the UI shows source cards next to a confident invention |
| Persistence | conversation and its 12 citation records identical after restarting the application process | |

**What to take from this:** the retrieval and context-delivery chain works end to end with genuine semantic
embeddings, and a 1.7 B model answers a single fact correctly when given it. It also shows what retrieval citations are
and are not: they say "these passages were retrieved", never "this answer is true". For a small model, retrieved sources
displayed beside an invented answer look like support. Mitigations the operator has today: use a larger model, set
`retrieval.min_vector_score` after calibrating it (SEMANTIC_RETRIEVAL_EVALUATION.md), and treat answers as unverified.

### A prompt change that looked better and was worse (kept as evidence)

A one-sentence "answer only from the sources above, cite [n], otherwise say you do not know" reminder placed *after* the
sources was tried to fix the negatives ([results/rag_e2e_run2_grounding_reminder_REVERTED.json](results/rag_e2e_run2_grounding_reminder_REVERTED.json)).
A naive grader scored it 9/9 correct, 9/9 cited, 2/3 abstained. Reading the answers showed the model **reprinted the
source block it was given, in the prompt's own delimiter format, and in one answer invented a source file that is not in
the knowledge base** (`atlantis_map.md`). Re-graded with the hardened grader (echoed blocks stripped, invented sources
flagged): 6 / 9 correct, 0 cited, 12 / 12 answers echoing the prompt, 1 invented source. **The change was reverted**; the
grader was hardened and has unit tests (`tests/unit/test_rag_e2e_grader.py`). Lesson: with small models a citation-shaped
string in the output is not evidence of anything.

## Defects that only real inference exposed

All fixed in RC3 with regression tests unless marked.

1. Context overflow mis-classified as `bad_request` (llama.cpp's wording has no "length") — fixed; verified against the
   real server by `tests/live`.
2. Discovery never produced a context length for llama.cpp (`context_length: null`) — fixed (`meta.n_ctx`, the served
   window, not `n_ctx_train`).
3. `configuration/providers.toml.example` could not be used: string entries in `models` crash the provider on first
   use (`AttributeError`). Found by loading the example, in the same "exercise it for real" pass — fixed.
4. An embedding failure during indexing escaped as an unhandled HTTP 500 — now 502 with a resumable message.
5. *Not a defect fix, a limitation:* small models invent answers for unanswerable questions and ignore the `[n]`
   citation instruction (above). Documented in KNOWN_ISSUES.

## Reproduce

```bash
python scripts/fetch_oci_model.py ai/smollm2:1.7b-q4_K_M --dest ~/airag-dev-models \
    --expect-digest sha256:61b6f90dd515fd3bffbd0f6ba716e87555dde77d9b0573a562c2c5e62afc4909
llama-server -m ~/airag-dev-models/SmolLM2-1.7B-Instruct-Q4_K_M.gguf --alias smollm2-1.7b-instruct-q4km \
    --host 127.0.0.1 --port 18081 -c 4096 -t 4 --parallel 1 --no-webui --api-key "$AIRAG_SMOKE_KEY"
AIRAG_SMOKE_KEY=... python scripts/real_inference_smoke.py --upstream http://127.0.0.1:18081/v1 \
    --model smollm2-1.7b-instruct-q4km --slots-url http://127.0.0.1:18081/slots --out result.json
```

(Use a throw-away key for the local server; it never leaves the machine.)
