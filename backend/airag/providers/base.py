"""Provider-agnostic inference interface.

Every inference backend (simulated, OpenAI-compatible HTTP servers such as
llama.cpp / vLLM / Ollama / OpenRouter / Gemini, and the distributed worker
pool used for Kaggle/Colab/local workers) implements :class:`Provider`.

The application never depends on a specific provider. All providers are
independently replaceable and may be offline at any time.
"""

from __future__ import annotations

import abc
import asyncio
import enum
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any


class ErrorCode(enum.StrEnum):
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    AUTH = "auth"
    BAD_REQUEST = "bad_request"
    CONTEXT_LENGTH = "context_length"
    CANCELLED = "cancelled"
    POLICY = "policy"
    CAPACITY = "capacity"
    INTERNAL = "internal"


RETRYABLE = {ErrorCode.UNAVAILABLE, ErrorCode.TIMEOUT, ErrorCode.RATE_LIMITED, ErrorCode.CAPACITY}


class ProviderError(Exception):
    def __init__(self, code: ErrorCode, message: str, *, provider_id: str = "", retryable: bool | None = None,
                 started_output: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.provider_id = provider_id
        self.retryable = code in RETRYABLE if retryable is None else retryable
        self.started_output = started_output

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code.value,
            "message": self.message,
            "provider_id": self.provider_id,
            "retryable": self.retryable,
        }


@dataclass
class Capabilities:
    streaming: bool = True
    tools: bool = False
    vision: bool = False
    json_mode: bool = False
    embeddings: bool = False
    max_context: int = 8192
    model_discovery: bool = False
    cancellation: bool = True

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class ModelInfo:
    id: str
    context_length: int | None = None
    capabilities: dict[str, Any] = field(default_factory=dict)
    source: str = "config"  # config | discovered | worker

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "context_length": self.context_length, "capabilities": self.capabilities,
                "source": self.source}


@dataclass
class GenerationParams:
    max_tokens: int = 1024
    temperature: float = 0.2
    top_p: float | None = None
    stop: list[str] | None = None
    seed: int | None = None

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> GenerationParams:
        d = d or {}
        p = cls()
        if "max_tokens" in d:
            p.max_tokens = max(1, min(int(d["max_tokens"]), 32768))
        if "temperature" in d:
            p.temperature = max(0.0, min(float(d["temperature"]), 2.0))
        if d.get("top_p") is not None:
            p.top_p = max(0.0, min(float(d["top_p"]), 1.0))
        if d.get("stop"):
            p.stop = [str(s)[:64] for s in list(d["stop"])[:8]]
        if d.get("seed") is not None:
            p.seed = int(d["seed"])
        return p

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class ChatRequest:
    messages: list[dict[str, Any]]
    model: str
    params: GenerationParams = field(default_factory=GenerationParams)
    classification: str = "private"
    request_id: str = ""
    timeout_s: float | None = None


@dataclass
class StreamEvent:
    type: str  # "delta" | "usage" | "done"
    text: str = ""
    usage: dict[str, Any] | None = None
    finish_reason: str | None = None


@dataclass
class HealthStatus:
    ok: bool
    detail: str = ""
    latency_ms: float | None = None
    models: list[ModelInfo] = field(default_factory=list)


@dataclass
class ProviderConfig:
    id: str
    kind: str
    display_name: str
    locality: str
    base_url: str = ""
    approved_classifications: list[str] = field(default_factory=lambda: ["public"])
    enabled: bool = True
    priority: int = 100
    config: dict[str, Any] = field(default_factory=dict)
    managed_by: str = "ui"

    # Convenience accessors with safe defaults
    @property
    def timeout_s(self) -> float:
        return float(self.config.get("timeout_s", 120))

    @property
    def connect_timeout_s(self) -> float:
        return float(self.config.get("connect_timeout_s", 10))

    @property
    def max_concurrency(self) -> int:
        return max(1, int(self.config.get("max_concurrency", 2)))

    @property
    def max_retries(self) -> int:
        return max(0, min(int(self.config.get("max_retries", 1)), 5))

    @property
    def models(self) -> list[dict[str, Any]]:
        return list(self.config.get("models", []))

    @property
    def default_model(self) -> str:
        if self.config.get("default_model"):
            return str(self.config["default_model"])
        models = self.models
        return str(models[0]["id"]) if models else ""

    def model_settings(self, model: str) -> dict[str, Any]:
        for m in self.models:
            if m.get("id") == model:
                return dict(m)
        return {}


class Provider(abc.ABC):
    """Base class. Subclasses must be safe to call concurrently."""

    kind: str = "abstract"

    def __init__(self, cfg: ProviderConfig) -> None:
        self.cfg = cfg

    @property
    def id(self) -> str:
        return self.cfg.id

    def capabilities(self) -> Capabilities:
        caps = Capabilities()
        c = self.cfg.config.get("capabilities", {})
        for k, v in c.items():
            if hasattr(caps, k):
                setattr(caps, k, v)
        return caps

    def configured_models(self) -> list[ModelInfo]:
        return [
            ModelInfo(id=str(m["id"]), context_length=m.get("context_length"), capabilities=m.get("capabilities", {}))
            for m in self.cfg.models
            if m.get("id")
        ]

    async def list_models(self) -> list[ModelInfo]:
        return self.configured_models()

    @abc.abstractmethod
    async def health(self) -> HealthStatus: ...

    @abc.abstractmethod
    def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        """Yield StreamEvents. Must stop promptly when ``cancel`` is set."""

    async def embed(self, texts: list[str], model: str) -> list[list[float]]:
        raise ProviderError(ErrorCode.BAD_REQUEST, "provider does not support embeddings", provider_id=self.id)

    async def aclose(self) -> None:  # pragma: no cover - default no-op
        return None


USAGE_KEYS = ("prompt_tokens", "completion_tokens", "total_tokens")


def clean_usage(usage: Any) -> dict[str, int]:
    """Reduce provider/worker-reported usage to bounded non-negative integers (never raises).

    Usage numbers come from remote systems: strings, nested objects, negative or astronomically large values
    must not break accounting or be persisted verbatim.
    """
    out: dict[str, int] = {}
    if not isinstance(usage, dict):
        return out
    for k in USAGE_KEYS:
        v = usage.get(k)
        if isinstance(v, bool) or not isinstance(v, int | float):
            continue
        try:
            n = int(v)
        except (ValueError, OverflowError):  # nan / inf
            continue
        out[k] = max(0, min(n, 10**12))
    return out
