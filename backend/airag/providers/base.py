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
import contextlib
import enum
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, TypeVar

T = TypeVar("T")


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


NOT_SENT = "Nothing was sent"  # in the text of an error that was found before the provider was asked
RETRYABLE = {ErrorCode.UNAVAILABLE, ErrorCode.TIMEOUT, ErrorCode.RATE_LIMITED, ErrorCode.CAPACITY}


def in_words(code: ErrorCode, message: str) -> str:
    """One line for people: the kind of the error and what was said about it."""
    kind = code.value.replace("_", " ")
    return message if message.lower().startswith(kind) else f"{kind}: {message}"


class ProviderError(Exception):
    def __init__(self, code: ErrorCode, message: str, *, provider_id: str = "", retryable: bool | None = None,
                 started_output: bool = False, retry_after_s: float | None = None, maybe_processed: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.provider_id = provider_id
        self.retryable = code in RETRYABLE if retryable is None else retryable
        self.started_output = started_output
        # The request had left when the error came, so the provider may have done the work, and charged for it.
        self.maybe_processed = maybe_processed or started_output
        self.answered = False  # an HTTP answer came, if only to say no
        # Seconds the provider asked us to wait (Retry-After header or a provider-specific retry hint).
        self.retry_after_s = clean_retry_after(retry_after_s)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "code": self.code.value,
            "message": self.message,
            "provider_id": self.provider_id,
            "retryable": self.retryable,
        }
        if self.retry_after_s is not None:
            d["retry_after_s"] = self.retry_after_s
        if self.maybe_processed:
            d["maybe_processed"] = True
        return d


class CostLimit(ProviderError):
    """The limit that the user set for this piece of work would be exceeded. Says nothing about the provider, and nothing was sent."""

    def __init__(self, message: str, *, provider_id: str = "") -> None:
        super().__init__(ErrorCode.POLICY, message, provider_id=provider_id, retryable=False)


class Withdrawn(ProviderError):
    """The provider was chosen, but may no longer get this text. Says nothing about the provider."""


#: What is asked at the last moment before a request that makes a model work leaves. It raises ``Withdrawn`` if the text may not go
#: there any more: an adapter can spend seconds with the list of models before that.
LAST_CHECK: ContextVar[Callable[[], None] | None] = ContextVar("last_check", default=None)


@contextlib.contextmanager
def last_check(check: Callable[[], None]) -> Iterator[None]:
    """For every request that is sent inside."""
    token = LAST_CHECK.set(check)
    try:
        yield
    finally:
        LAST_CHECK.reset(token)


def may_repeat(exc: ProviderError, locality: str) -> bool:
    """Whether the application may send a failed request again without asking.

    A cloud provider that may have processed the request may have charged for it as well: repeating it could cost twice, so that is for the user to
    decide. The same goes for a worker, whose time is limited. A server on a computer of the user costs nothing, and all that a request produces is text."""
    if not exc.retryable or locality == "local":
        return exc.retryable
    return not exc.started_output and not (exc.maybe_processed and locality in ("cloud", "worker_pool"))


_VARIANT = re.compile(r"-(?:instruct|chat|it|gguf|awq|gptq|fp16|bf16|(?:ud-)?i?q[0-9][a-z0-9]*(?:-[a-z0-9]{1,2}){0,2}|latest|free)$")


def same_model(asked: str, ran: str) -> bool:
    """Whether two names plausibly mean the same model. One may lack the organisation, the size of the numbers or the word "instruct"."""
    def bare(name: str) -> str:
        n = re.sub(r"\.gguf$", "", name.lower()).rsplit("/", 1)[-1]
        n = re.sub(r"[^a-z0-9.]+", "-", n).strip("-")
        while (m := _VARIANT.search(n)) is not None:
            n = n[:m.start()]
        return n

    a, b = bare(asked), bare(ran)
    return bool(a and b) and (a.replace("-", "") == b.replace("-", "") or a.startswith(b + "-") or b.startswith(a + "-"))


NOT_REPEATED = "the provider may already have processed the request, so it was not repeated automatically"


# A provider can ask us to wait arbitrarily long; we never sleep longer than this inside one request.
MAX_RETRY_WAIT_S = 30.0
DEFAULT_RETRY_PAUSE_S = 1.0


def clean_retry_after(value: Any) -> float | None:
    """A non-negative, finite number of seconds, or ``None`` (never raises; the value comes from a remote system)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        f = float(value)
    except OverflowError:  # a whole number with hundreds of digits
        return None
    if f != f or f in (float("inf"), float("-inf")) or f < 0:
        return None
    return min(f, 86400.0)


def retry_delay(exc: ProviderError, *, cap: float = MAX_RETRY_WAIT_S) -> float | None:
    """How long to wait before the one bounded retry, or ``None`` if the provider asked for more than ``cap``.

    Without a hint the fixed default pause is used. A hint longer than the cap means the request fails now with a
    message that says how long the provider wants us to wait, instead of holding a user's request open.
    """
    if exc.retry_after_s is None:
        return DEFAULT_RETRY_PAUSE_S
    if exc.retry_after_s > cap:
        return None
    return max(exc.retry_after_s, 0.0)


@dataclass
class Capabilities:
    """What the *application* can do with this provider (not merely what the remote server advertises).

    ``tools`` and ``json_mode`` stay ``False``: the chat path never asks for tool calls or free-form JSON, so they are
    never advertised even if a server offers them (see ``report``). ``structured_output`` means that the adapter can ask
    for an answer that follows a schema (strict grounding does); a server may still refuse it, and the request is then
    repeated without. ``sources`` records where
    each value came from: ``adapter`` (the adapter implements it), ``configured`` (the operator declared it),
    ``discovered`` (the server reported it) or ``not_implemented``.
    """

    streaming: bool = True
    tools: bool = False
    vision: bool = False
    json_mode: bool = False
    embeddings: bool = False
    max_context: int = 8192
    model_discovery: bool = False
    cancellation: bool = True
    usage_reporting: bool = False
    structured_output: bool = False
    sources: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)

    def report(self) -> dict[str, dict[str, Any]]:
        """Per-capability ``{supported, source}``; unsupported ones say why, so the UI can show it truthfully."""
        out: dict[str, dict[str, Any]] = {}
        for name in ("streaming", "vision", "embeddings", "model_discovery", "cancellation", "usage_reporting",
                     "structured_output"):
            out[name] = {"supported": bool(getattr(self, name)), "source": self.sources.get(name, "adapter")}
        for name in ("tools", "json_mode"):
            out[name] = {"supported": False, "source": "not_implemented",
                         "detail": "the chat path has no request support for this; it is never advertised"}
        out["max_context"] = {"supported": True, "value": self.max_context,
                              "source": self.sources.get("max_context", "default")}
        return out


@dataclass
class ModelInfo:
    id: str
    context_length: int | None = None
    capabilities: dict[str, Any] = field(default_factory=dict)
    source: str = "config"  # config | discovered | worker
    max_output_tokens: int | None = None
    free: bool | None = None  # None = unknown; set only from provider-reported pricing (e.g. OpenRouter)
    price: Any = None         # ``costs.Price`` from the same list, if it can be read

    def to_dict(self) -> dict[str, Any]:
        d = {"id": self.id, "context_length": self.context_length, "capabilities": self.capabilities,
             "source": self.source}
        if self.max_output_tokens is not None:
            d["max_output_tokens"] = self.max_output_tokens
        if self.free is not None:
            d["free"] = self.free
        return d


@dataclass
class GenerationParams:
    max_tokens: int = 1024
    temperature: float = 0.2
    top_p: float | None = None
    stop: list[str] | None = None
    seed: int | None = None

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> GenerationParams:
        """Clamp request parameters to supported ranges. Raises ``ValueError`` for values that are not numbers."""
        d = d or {}
        p = cls()
        for k in ("max_tokens", "temperature", "top_p", "seed"):
            v = d.get(k)
            if v is None and k in ("max_tokens", "temperature") and k in d:
                raise ValueError(f"parameter {k} must be a number")
            if v is not None and (isinstance(v, bool) or not isinstance(v, int | float) or v != v
                                  or v in (float("inf"), float("-inf"))):
                raise ValueError(f"parameter {k} must be a number")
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
    # JSON schema the answer should follow. A wish, not a guarantee: the caller must cope with any text.
    response_schema: dict[str, Any] | None = None
    # Functions the model may call (coding agent, and only for a provider with ``native_tools``). The adapter returns calls
    # as text, one JSON object ``{"tool": …, "arguments": …}`` each; nothing is ever called by the adapter.
    tools: list[dict[str, Any]] | None = None
    # The messages describe functions in words. Some servers still take a call out of the model's text and deliver it separately;
    # the adapter then returns it as text in the same way, otherwise the answer would be empty.
    described_tools: bool = False
    purpose: str = "chat"  # chat | review | agent | test | evaluation: for the record of what it cost
    ref: str = ""          # what the request belongs to, for example ``review:run_…``: its costs are added up for that
    max_cost_usd: float | None = None  # the most that all requests with this ``ref`` may cost together
    ticket: Any = None     # that record (``costs.Ticket``); set by the adapter


@dataclass
class StreamEvent:
    type: str  # "delta" | "usage" | "done"
    text: str = ""
    usage: dict[str, Any] | None = None
    finish_reason: str | None = None
    model: str = ""  # with "done": the model that the provider says has answered, if it says so


async def or_cancelled(aw: Awaitable[T], cancel: asyncio.Event, *, grace_s: float = 0.0) -> T:
    """Await ``aw``, but raise ``ProviderError(CANCELLED)`` as soon as ``cancel`` is set.

    ``grace_s``: how long ``aw`` may take to notice the event itself before it is cancelled (providers that tell a
    remote worker to stop do so from their own cancellation path).
    """
    work = asyncio.ensure_future(aw)
    stop = asyncio.ensure_future(cancel.wait())
    try:
        await asyncio.wait({work, stop}, return_when=asyncio.FIRST_COMPLETED)
        if not work.done() and grace_s > 0:
            await asyncio.wait({work}, timeout=grace_s)
        if work.done():
            return work.result()
        raise ProviderError(ErrorCode.CANCELLED, "cancelled")
    finally:
        stop.cancel()
        if not work.done():
            work.cancel()
            with contextlib.suppress(BaseException):
                await work


async def stream_until_cancelled(events: AsyncIterator[StreamEvent], cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
    """Relay provider events and stop promptly on cancel, even while the model has not produced its next token.

    Adapters check the event between tokens only; a CPU server can read a long prompt for a minute before the first
    one. Leaving the adapter's generator closes its HTTP stream, which is what makes the server stop working.
    """
    it = events.__aiter__()
    try:
        while True:
            try:
                ev = await or_cancelled(it.__anext__(), cancel, grace_s=0.3)
            except StopAsyncIteration:
                return
            yield ev
    finally:
        aclose = getattr(it, "aclose", None)
        if aclose is not None:
            with contextlib.suppress(RuntimeError):
                await aclose()


@dataclass
class HealthStatus:
    ok: bool
    detail: str = ""
    latency_ms: float | None = None
    models: list[ModelInfo] = field(default_factory=list)
    code: ErrorCode | None = None  # why it is not ok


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
        """Configured models as dicts. A bare string is shorthand for ``{"id": <string>}`` (the shipped example
        configuration uses it); anything else is ignored rather than crashing the provider on first use."""
        out: list[dict[str, Any]] = []
        for m in self.config.get("models", []) or []:
            if isinstance(m, str) and m:
                out.append({"id": m})
            elif isinstance(m, dict) and m.get("id"):
                out.append(m)
        return out

    @property
    def default_model(self) -> str:
        if self.config.get("default_model"):
            return str(self.config["default_model"])
        models = self.models
        return str(models[0]["id"]) if models else ""

    MODEL_SETTINGS = ("id", "name", "context_length", "num_ctx", "max_output_tokens", "capabilities", "generation", "vision", "native_tools",
                      "omit_params")

    def model_settings(self, model: str) -> dict[str, Any]:
        same = (lambda name: str(name).removeprefix("models/")) if self.kind == "gemini" else str  # Google's list writes it before each name
        for m in self.models:
            if same(m.get("id")) == same(model):
                return dict(m)
        return {}

    def unused_settings(self, model: str) -> list[str]:
        """Keys in the entry of a model that nothing reads, for example ``context_window`` instead of ``context_length``."""
        return sorted(str(k) for k in self.model_settings(model) if k not in self.MODEL_SETTINGS)


class Provider(abc.ABC):
    """Base class. Subclasses must be safe to call concurrently."""

    kind: str = "abstract"
    # The provider's output is a notice for the user; the model's answer is supplied later (batch jobs).
    deferred: bool = False

    def __init__(self, cfg: ProviderConfig) -> None:
        self.cfg = cfg
        self.schema_refused: set[str] = set()  # models whose server rejected a request with a schema
        self.tools_refused: set[str] = set()   # the same for tools
        self.tools_needed: set[str] = set()    # models whose server swallowed a call because the request declared no tools
        # Set by the registry for adapters that make requests: called before each one that can cost something or count against a
        # limit (it may refuse it with a ``ProviderError``), and when a provider that may only be used for free reports a cost.
        self.on_request: Callable[[], None] | None = None
        self.on_charge: Callable[[str], None] | None = None
        self.on_limits: Callable[[Any], None] | None = None  # the headers of every answer: some providers say there what is left
        self.is_stopped: Callable[[], str] | None = None  # why nothing more is sent, after such a cost
        self._charged = ""
        self.on_connect: Callable[..., Awaitable[None]] | None = None  # called before every request, also one that costs nothing: may it leave at all?
        self.ledger: Any = None  # ``costs.CostLedger``: the record of what may cost money

    @property
    def charged(self) -> str:
        return self.is_stopped() if self.is_stopped is not None else self._charged

    @property
    def id(self) -> str:
        return self.cfg.id

    def accepts_schema(self, model: str) -> bool:
        return bool(self.capabilities().structured_output) and model not in self.schema_refused

    TOOL_REQUESTS = False   # the adapter knows how to send ``ChatRequest.tools``

    def accepts_tools(self, model: str) -> bool:
        """Off unless the operator set ``native_tools``: servers advertise tools for models that hardly manage them. Without a
        setting they are also on for a model that writes calls of its own, which its server otherwise throws away."""
        want = self.cfg.model_settings(model).get("native_tools", self.cfg.config.get("native_tools"))
        return self.TOOL_REQUESTS and (want is True or want is None and model in self.tools_needed) and model not in self.tools_refused

    # Only capabilities the application actually implements may be declared by configuration. ``tools`` and
    # ``json_mode`` have no request path in the chat service, so a configuration that claims them is ignored.
    CONFIGURABLE_CAPABILITIES = ("streaming", "vision", "embeddings", "max_context", "usage_reporting",
                                 "cancellation", "structured_output")
    SCHEMA_REQUESTS = False   # the adapter knows how to send ``ChatRequest.response_schema``

    def capabilities(self) -> Capabilities:
        caps = Capabilities(structured_output=self.SCHEMA_REQUESTS)
        c = self.cfg.config.get("capabilities", {})
        for k in self.CONFIGURABLE_CAPABILITIES:
            if k in c:
                setattr(caps, k, c[k])
                caps.sources[k] = "configured"
        if "max_context" not in c and (n := self.cfg.config.get("max_context")):  # the same setting, without the group
            caps.max_context, caps.sources["max_context"] = int(n), "configured"
        return caps

    def model_vision(self, model: str) -> bool:
        """Does ``model`` accept images? Its own setting, else the provider's; adapters add what the server reports."""
        mc = self.cfg.model_settings(model)
        if "vision" in mc or "vision" in (mc.get("capabilities") or {}):
            return bool(mc.get("vision", (mc.get("capabilities") or {}).get("vision")))
        return bool(self.capabilities().vision)

    def lacks(self, capability: str, model: str) -> str | None:
        """Why ``model`` cannot be used for something that needs ``capability``; ``None`` if it can."""
        if capability == "vision":
            return None if self.model_vision(model) else (
                f"model {model!r} is not known to accept images; choose another one, or set vision = true in its settings if it does")
        return None if getattr(self.capabilities(), capability, False) else f"provider lacks capability {capability!r}"

    def context_window(self, model: str) -> int:
        """Tokens (prompt + answer) the application may use with ``model``: configured, else reported by the server,
        else the provider-wide default."""
        discovered = getattr(self, "context_length_for", None)
        configured = self.cfg.model_settings(model).get("context_length")
        return int(configured or (discovered(model) if callable(discovered) else 0) or self.capabilities().max_context
                   or 8192)

    def window_source(self, model: str) -> str:
        """Who says so: ``you``, the ``provider``, or nobody (``assumed``)."""
        if self.cfg.model_settings(model).get("context_length"):
            return "you"
        discovered = getattr(self, "context_length_for", None)
        if discovered(model) if callable(discovered) else False:
            return "provider"
        return "you" if self.capabilities().sources.get("max_context") == "configured" else "assumed"

    def configured_models(self) -> list[ModelInfo]:
        return [
            ModelInfo(id=str(m["id"]), context_length=m.get("context_length"), capabilities=m.get("capabilities", {}))
            for m in self.cfg.models
            if m.get("id")
        ]

    def listed(self, model: str) -> ModelInfo | None:
        """What the provider's own list says about ``model``; None if it says nothing."""
        return None

    async def loaded_context(self, model: str) -> int | None:
        """The context the provider really runs ``model`` with, if it can be found out."""
        return None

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

    async def retire(self) -> None:
        """New settings have taken the place of this instance. Answers that are arriving may be finished."""
        await self.aclose()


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
