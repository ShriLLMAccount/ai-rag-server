"""Protocol fixtures for the provider adapters.

PROVENANCE (read before trusting a test built on these):

* ``LLAMACPP_*`` were **captured from a real llama.cpp ``llama-server`` run** during RC3 (SmolLM2-1.7B, see
  docs/rc3/REAL_INFERENCE_RESULTS.md), including the context-overflow error body that exposed an adapter bug.
* ``GEMINI_*``, ``OLLAMA_*`` and ``OPENROUTER_*`` were **written from the public API documentation as remembered by
  the author**, not captured from the live services (``ai.google.dev``, ``ollama.com`` and ``openrouter.ai`` were not
  reachable and no credentials existed). A passing test here shows the adapter handles that *shape*; it does not show
  that the real service still behaves that way. Operators confirm with ``scripts/validate_provider.py``.
"""

from __future__ import annotations

import json
from typing import Any


def sse(*events: Any) -> bytes:
    """Server-sent events: dicts are JSON ``data:`` lines, strings are passed through verbatim."""
    return "".join(e if isinstance(e, str) else "data: " + json.dumps(e) + "\n\n" for e in events).encode()


def ndjson(*objs: Any) -> bytes:
    return "".join(json.dumps(o) + "\n" for o in objs).encode()


# ---------------------------------------------------------------------------------------------------------------
# llama.cpp (captured from a real server)
# ---------------------------------------------------------------------------------------------------------------
LLAMACPP_MODELS = {
    "models": [{"name": "smollm2-1.7b-instruct-q4km", "model": "smollm2-1.7b-instruct-q4km", "type": "model",
                "capabilities": ["completion"], "details": {"format": "gguf"}}],
    "object": "list",
    "data": [{
        "id": "smollm2-1.7b-instruct-q4km", "aliases": ["smollm2-1.7b-instruct-q4km"], "tags": [], "object": "model",
        "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}, "created": 1797838304,
        "owned_by": "llamacpp",
        "meta": {"vocab_type": 2, "n_vocab": 49152, "n_ctx": 4096, "n_ctx_train": 8192, "n_embd": 2048,
                 "n_params": 1711376384, "size": 1053827072, "ftype": "Q4_K - Medium"},
    }],
}
LLAMACPP_CONTEXT_OVERFLOW_400 = {
    "error": {"code": 400, "type": "exceed_context_size_error", "n_prompt_tokens": 20554, "n_ctx": 4096,
              "message": "request (20554 tokens) exceeds the available context size (4096 tokens), try increasing it"}}
LLAMACPP_UNAUTHORIZED_401 = {"error": {"message": "Invalid API Key", "type": "authentication_error", "code": 401}}


# ---------------------------------------------------------------------------------------------------------------
# Gemini native API (written from documentation)
# ---------------------------------------------------------------------------------------------------------------
def gemini_models_page(next_token: str = "") -> dict[str, Any]:
    page: dict[str, Any] = {"models": [
        {"name": "models/gemini-example-flash", "version": "001", "displayName": "Example Flash",
         "inputTokenLimit": 1048576, "outputTokenLimit": 8192,
         "supportedGenerationMethods": ["generateContent", "countTokens", "streamGenerateContent"]},
        {"name": "models/embedding-example", "displayName": "Example Embedding", "inputTokenLimit": 2048,
         "outputTokenLimit": 1, "supportedGenerationMethods": ["embedContent", "batchEmbedContents"]},
        {"name": 7, "garbage": True},  # junk entries must be ignored, not crash discovery
    ]}
    if next_token:
        page["nextPageToken"] = next_token
    return page


def gemini_chunk(text: str = "", *, finish: str | None = None, usage: dict[str, int] | None = None,
                 thought: bool = False) -> dict[str, Any]:
    part: dict[str, Any] = {"text": text}
    if thought:
        part["thought"] = True
    cand: dict[str, Any] = {"content": {"role": "model", "parts": [part]}, "index": 0}
    if finish:
        cand["finishReason"] = finish
    out: dict[str, Any] = {"candidates": [cand], "modelVersion": "gemini-example-flash"}
    if usage:
        out["usageMetadata"] = usage
    return out


GEMINI_USAGE = {"promptTokenCount": 11, "candidatesTokenCount": 5, "totalTokenCount": 16}


def gemini_error(code: int, status: str, message: str, *details: dict[str, Any]) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "status": status, "details": list(details)}}


GEMINI_RETRY_INFO = {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "33s"}
GEMINI_QUOTA_PER_DAY = {
    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
    "violations": [{"quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                    "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}
GEMINI_KEY_INVALID = gemini_error(
    400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key.",
    {"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "API_KEY_INVALID",
     "domain": "googleapis.com"})
GEMINI_KEY_EXPIRED = gemini_error(
    400, "INVALID_ARGUMENT", "API key expired. Please renew the API key.",
    {"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "API_KEY_INVALID"})
GEMINI_TOO_LONG = gemini_error(
    400, "INVALID_ARGUMENT", "The input token count (2000000) exceeds the maximum number of tokens allowed (1048576).")
GEMINI_MODEL_NOT_FOUND = gemini_error(
    404, "NOT_FOUND", "models/nope is not found for API version v1beta, or is not supported for generateContent.")
GEMINI_OVERLOADED = gemini_error(503, "UNAVAILABLE", "The model is overloaded. Please try again later.")


# ---------------------------------------------------------------------------------------------------------------
# Ollama native API (written from documentation)
# ---------------------------------------------------------------------------------------------------------------
OLLAMA_TAGS = {"models": [
    {"name": "example-chat:3b", "model": "example-chat:3b", "size": 1900000000,
     "details": {"family": "llama", "parameter_size": "3.2B", "quantization_level": "Q4_K_M"}},
    {"name": "example-embed:latest", "model": "example-embed:latest",
     "details": {"family": "nomic-bert", "parameter_size": "137M", "quantization_level": "F16"}},
    {"unexpected": "entry"},
]}
OLLAMA_SHOW = {"details": {"family": "llama"}, "model_info": {"general.architecture": "llama",
                                                              "llama.context_length": 131072},
               "capabilities": ["completion", "tools"]}


def ollama_chunk(text: str = "", *, done: bool = False, reason: str = "stop") -> dict[str, Any]:
    c: dict[str, Any] = {"model": "example-chat:3b", "created_at": "2026-01-01T00:00:00Z",
                         "message": {"role": "assistant", "content": text}, "done": done}
    if done:
        c.update({"done_reason": reason, "total_duration": 123456789, "prompt_eval_count": 26, "eval_count": 8})
    return c


# ---------------------------------------------------------------------------------------------------------------
# OpenRouter (written from documentation)
# ---------------------------------------------------------------------------------------------------------------
OPENROUTER_MODELS = {"data": [
    {"id": "example/free-model:free", "name": "Example (free)", "context_length": 65536,
     "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
     "pricing": {"prompt": "0", "completion": "0", "request": "0", "image": "0"},
     "top_provider": {"context_length": 65536, "max_completion_tokens": 8192},
     "supported_parameters": ["max_tokens", "temperature", "tools"]},
    {"id": "example/paid-model", "name": "Example (paid)", "context_length": 131072,
     "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
     "pricing": {"prompt": "0.0000005", "completion": "0.0000015"},
     "supported_parameters": ["max_tokens", "response_format"]},
    {"id": "example/no-pricing"},
]}
OPENROUTER_402 = {"error": {"code": 402, "message": "Insufficient credits. Add more using https://example.invalid"}}
OPENROUTER_429 = {"error": {"code": 429, "message": "Rate limit exceeded: free-models-per-day",
                            "metadata": {"retry_after_seconds": 7}}}
