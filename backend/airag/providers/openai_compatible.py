"""Adapter for OpenAI-compatible chat-completions servers.

Covers (via presets / configuration):

* llama.cpp ``llama-server`` (``/v1/chat/completions``, ``/v1/models``)
* vLLM OpenAI-compatible server
* Ollama (``/v1`` compatibility API, with native ``/api/tags`` discovery)
* LM Studio, LocalAI, text-generation-inference (Messages API)
* OpenRouter (``https://openrouter.ai/api/v1``)
* Google AI Studio / Gemini OpenAI-compatibility endpoint
* OpenAI itself or any other compatible endpoint

Live compatibility with each server is NOT verified in CI; see
``docs/PROVIDER_COMPATIBILITY.md``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from typing import Any
from urllib.parse import quote, urlparse, urlsplit

import httpx

from ..config import resolve_secret
from ..core import netpolicy
from ..core.redaction import contains_secret, redact
from . import limits
from .base import (
    NOT_SENT,
    Capabilities,
    ChatRequest,
    ErrorCode,
    HealthStatus,
    ModelInfo,
    Provider,
    ProviderConfig,
    ProviderError,
    StreamEvent,
    clean_retry_after,
)
from .costs import TASK, TICKET, UNDECIDED, Price, Ticket, cost_of, owner_price, rule_of, size_of, tokens_in
from .http_common import (
    MAX_BODY_BYTES,
    MAX_ERROR_BYTES,
    MAX_LINE_BYTES,
    TextJoiner,
    bounded_lines,
    clock,
    ended_early,
    field,
    http_answer,
    json_error_body,
    json_events,
    load_json,
    looks_like_context_overflow,
    parse_reset,
    parse_retry_after,
    read_limited,
    transport_error,
    unreadable,
)

__all__ = ["MAX_BODY_BYTES", "MAX_ERROR_BYTES", "MAX_LINE_BYTES", "PRESETS", "OpenAICompatibleProvider",
           "validate_base_url", "validate_extra_headers"]

log = logging.getLogger("airag.providers")

MAX_MODELS = 5000  # of one list; OpenRouter's has several hundred entries

PRESETS: dict[str, dict[str, Any]] = {
    "llama_cpp": {"base_url": "http://127.0.0.1:9931/v1", "locality": "local"},
    "ollama": {"base_url": "http://127.0.0.1:11434/v1", "locality": "local", "native_tags": True},
    "vllm": {"base_url": "http://127.0.0.1:8000/v1", "locality": "local"},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "locality": "cloud"},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "locality": "cloud"},
    "openai": {"base_url": "https://api.openai.com/v1", "locality": "cloud"},
    # By their documentation, not tried with a real account: docs/rc9/PROVIDER_COMPATIBILITY.md
    "groq": {"base_url": "https://api.groq.com/openai/v1", "locality": "cloud"},
    "cloudflare": {"base_url": "https://api.cloudflare.com/client/v4/accounts/ACCOUNT_ID/ai/v1", "locality": "cloud"},
}


def validate_base_url(url: str, locality: str) -> str:
    """Validate a provider endpoint.

    Local and private inference servers may live on loopback/private/CGNAT addresses. No provider may point at
    link-local (cloud instance metadata), unspecified or multicast addresses or a metadata host name, and a
    ``cloud`` provider must not point at an internal address or ``localhost``. Host names are not resolved here
    (DNS may change); see docs/SECURITY_MODEL.md for the residual DNS risk of admin-configured URLs.
    """
    if "ACCOUNT_ID" in url:
        raise ValueError("the address contains the ID of your account there: write it in place of ACCOUNT_ID")
    p = urlparse(url)
    if p.scheme not in {"http", "https"} or not p.hostname:
        raise ValueError("base_url must be an http(s) URL with a host")
    if p.username or p.password:
        raise ValueError("base_url must not embed credentials; use api_key_ref")
    if p.query or p.fragment or url.endswith(("?", "#")):  # everybody who may choose a provider sees its address
        raise ValueError("base_url must end with the path: what follows a ? or # would not reach the provider, and a key there would be shown; use api_key_ref")
    if locality == "cloud" and p.scheme != "https":
        raise ValueError("cloud providers must use https")
    try:
        _ = p.port
    except ValueError:
        raise ValueError("the port in base_url must be a number up to 65535") from None
    host = p.hostname.lower().rstrip(".")
    if host in netpolicy.METADATA_HOSTS:
        raise ValueError("base_url must not point at a cloud metadata service")
    ip = netpolicy.parse_host_literal(host)
    if ip is not None:
        if netpolicy.is_link_local_or_unusable(ip):
            raise ValueError("base_url must not use a link-local, unspecified or multicast address")
        if locality == "cloud" and netpolicy.is_internal_address(ip):
            raise ValueError("a cloud provider must not use a loopback, private or otherwise internal address;"
                             " declare it as local or private_remote instead")
    elif locality == "cloud" and (host == "localhost" or host.endswith(".localhost")):
        raise ValueError("a cloud provider must not use localhost; declare it as local instead")
    return url.rstrip("/")


_CREDENTIAL_HEADER = re.compile(
    r"(?i)(^|[-_])(authorization|auth|api[-_]?key|apikey|key|token|secret|password|passwd|cookie|session|credentials?)s?($|[-_])")


def is_credential_header(name: str) -> bool:
    return bool(_CREDENTIAL_HEADER.search(name))


def validate_extra_headers(headers: Any) -> None:
    """``extra_headers`` is for non-secret metadata (e.g. OpenRouter attribution), never credentials."""
    if headers is None:
        return
    if not isinstance(headers, dict) or len(headers) > 16:
        raise ValueError("extra_headers must be an object with at most 16 entries")
    for k, v in headers.items():
        if not isinstance(k, str) or not isinstance(v, str | int | float):
            raise ValueError("extra_headers must map header names to simple values")
        if is_credential_header(k):
            raise ValueError(f"extra_headers must not carry credentials ({k!r}); use api_key_ref instead")
        if contains_secret(str(v)):
            raise ValueError(f"extra_headers value for {k!r} looks like a credential; use api_key_ref instead")
        if any(c in str(k) + str(v) for c in "\r\n\x00"):
            raise ValueError("extra_headers must not contain control characters")


_read_limited = read_limited
_bounded_lines = bounded_lines


def _retry_hint(headers: Any, body: str) -> float | None:
    """Seconds the provider asked us to wait: ``Retry-After`` first, then the body hints some providers use."""
    hint = parse_retry_after(headers.get("retry-after") if headers is not None else None)
    if hint is not None:
        return hint
    err = json_error_body(body) or {}
    meta = err.get("metadata") if isinstance(err.get("metadata"), dict) else {}
    for src in (err, meta):
        for key in ("retry_after", "retry_after_seconds", "retry_after_s"):
            v = src.get(key)
            if isinstance(v, int | float) and not isinstance(v, bool):
                return clean_retry_after(v)
    return None


_USED_UP = re.compile(r"daily free allocation|requires? (?:a|the) (?:workers )?paid plan|upgrade to (?:the |a )?(?:cloudflare'?s? )?(?:workers )?paid", re.I)
_MODERATED = re.compile(r"moderation|flagged|content[ _-]?(?:policy|filter)|safety|request blocked|prompt injection", re.I)


@http_answer
def _map_status(status: int, body: str, provider_id: str, started: bool = False,
                headers: Any = None) -> ProviderError:
    """Map an HTTP error from any OpenAI-compatible server to a typed error (never raises)."""
    # Only the message: other fields can hold the text the model wrote (``failed_generation``), which a strict answer
    # must not show unchecked.
    err = json_error_body(body)
    snippet = body[:300] if err is None else (
        " ".join(str(err[k]) for k in ("message", "code") if isinstance(err.get(k), str | int))[:300] or "no error message")
    low = body.lower()
    hint = _retry_hint(headers, body)
    if status == 429 and hint is None and headers is not None:
        hint = parse_reset(headers.get("x-ratelimit-reset"))
    meta = err.get("metadata") if err else None
    source = str(meta.get("limit_source")) if isinstance(meta, dict) else ""
    if status == 402 and "in_flight" in source:  # OpenRouter: too much is being answered at the moment; the balance is not empty
        return ProviderError(ErrorCode.RATE_LIMITED, f"rate limited: {snippet}", provider_id=provider_id, retry_after_s=hint)
    if status == 403 and re.search(r"budget|key_limit", source) or status == 400 and "blocked_api_access" in low:
        # OpenRouter, and with 400 Groq: a limit that the owner of the account has set. The key is a good one.
        return ProviderError(ErrorCode.POLICY, f"a spending limit of the account (quota) is reached ({status}): {snippet}", provider_id=provider_id,
                             retryable=False)
    if status in (403, 429) and _USED_UP.search(body):  # Cloudflare: the free share of the day, or a model that is not part of the free plan
        return ProviderError(ErrorCode.POLICY, f"the plan of the account (quota) does not allow this ({status}): {snippet}", provider_id=provider_id,
                             retryable=False)
    if status == 403 and _MODERATED.search(body):
        return ProviderError(ErrorCode.POLICY, f"the provider refused the content of the request (403): {snippet}", provider_id=provider_id,
                             retryable=False)
    if status in (401, 403):
        return ProviderError(ErrorCode.AUTH, f"authentication failed ({status})" + (f": {snippet}" if status == 403 else ""), provider_id=provider_id)
    if status == 402:
        # OpenRouter and others: out of credits. Never retried, never an invitation to spend money.
        return ProviderError(ErrorCode.POLICY, "provider reports that payment or credits are required (402);"
                             " no request was retried", provider_id=provider_id, retryable=False)
    if status == 429:
        if "insufficient_quota" in low:  # the word "billing" also stands in messages about a limit per minute
            return ProviderError(ErrorCode.POLICY, f"provider quota exhausted: {snippet}", provider_id=provider_id,
                                 retryable=False)
        too_large = headers is not None and str(headers.get("x-should-retry")).lower() == "false"  # this request will never fit into the limit
        return ProviderError(ErrorCode.RATE_LIMITED, f"rate limited: {snippet}", provider_id=provider_id,
                             retry_after_s=hint, retryable=False if too_large else None)
    if status in (400, 413, 500) and looks_like_context_overflow(body):
        return ProviderError(ErrorCode.CONTEXT_LENGTH, f"context length exceeded: {snippet}",
                             provider_id=provider_id)
    if status == 408:
        return ProviderError(ErrorCode.TIMEOUT, "provider reported a request timeout (408)", provider_id=provider_id,
                             started_output=started, retry_after_s=hint, maybe_processed=True)
    if status == 501 or status == 500 and re.search(r"(?:is|does) not support", str(snippet), re.I):
        # llama.cpp answers so if it was started without what the request needs: asking again would end the same way.
        return ProviderError(ErrorCode.BAD_REQUEST, f"not supported by this server as it was started ({status}): {snippet}",
                             provider_id=provider_id)
    if status in (400, 404, 410, 413, 422):  # 410: Cloudflare for a model that it no longer has
        return ProviderError(ErrorCode.BAD_REQUEST, f"bad request ({status}): {snippet}", provider_id=provider_id)
    if status in (502, 503, 504, 529):
        # 503 and 529 refuse the request; behind 502 and 504 is a gateway that lost sight of it.
        return ProviderError(ErrorCode.UNAVAILABLE, f"upstream unavailable ({status})", provider_id=provider_id,
                             started_output=started, retry_after_s=hint, maybe_processed=status in (502, 504))
    return ProviderError(ErrorCode.INTERNAL, f"unexpected status {status}: {snippet}", provider_id=provider_id,
                         retryable=status >= 500, started_output=started, retry_after_s=hint, maybe_processed=status >= 500)


def _all_zero(v: Any) -> bool:
    """Is every price in ``v`` zero? OpenRouter writes prices as decimal strings, and nests some. What is no number is no zero."""
    if isinstance(v, dict | list):
        return all(_all_zero(x) for x in (v.values() if isinstance(v, dict) else v))
    try:
        return not isinstance(v, bool) and float(v) == 0.0
    except (TypeError, ValueError):
        return False


def _is_free(pricing: Any) -> bool | None:
    """Free only if the prices for prompt and completion are given and every price is zero, whatever it is for.

    ``None``: the server gives no prices. ``discount`` is a share, not a price."""
    if not isinstance(pricing, dict) or pricing.get("prompt") is None or pricing.get("completion") is None:
        return None
    if isinstance(pricing["prompt"], dict | list) or isinstance(pricing["completion"], dict | list):
        return False  # no number for the two that matter most, and an empty list is not zero
    return all(_all_zero(v) for k, v in pricing.items() if v is not None and k != "discount")


def _price_of(pricing: Any) -> Price | None:
    """The three prices that an estimate needs, in dollars per token and per request, as OpenRouter lists them."""
    try:
        p = Price(float(pricing["prompt"]), float(pricing["completion"]), float(pricing.get("request") or 0))
    except (TypeError, KeyError, ValueError, AttributeError):
        return None
    return p if all(0 <= x < 1e6 for x in (p.prompt, p.completion, p.request)) else None  # -1 stands for "it depends"


def ollama_models(data: Any) -> list[ModelInfo]:
    """The answer of Ollama's ``/api/tags``. ``remote_host`` marks a model that this server only passes on."""
    out: list[ModelInfo] = []
    models = data.get("models") if isinstance(data, dict) else None
    for m in (models if isinstance(models, list) else [])[:MAX_MODELS]:
        name = m.get("name") or m.get("model") if isinstance(m, dict) else None
        if not isinstance(name, str) or not name:
            continue
        det = m.get("details") if isinstance(m.get("details"), dict) else {}
        caps: dict[str, Any] = {k: det[k] for k in ("family", "parameter_size", "quantization_level") if isinstance(det.get(k), str)}
        if isinstance(m.get("capabilities"), list):  # recent servers
            caps |= ollama_capabilities(m["capabilities"])
        if m.get("remote_host") or m.get("remote_model"):
            caps["remote_host"] = str(m.get("remote_host") or "ollama.com")[:200]
        out.append(ModelInfo(id=name, source="discovered", capabilities=caps))
    return out


def ollama_capabilities(names: list[Any]) -> dict[str, bool]:
    return {"vision": "vision" in names, "embeddings": "embedding" in names, "server_reports_tools": "tools" in names}


def _model_info_from_entry(m: dict[str, Any]) -> ModelInfo | None:
    """Build a ModelInfo from one ``/models`` entry, keeping only what the server really reported."""
    mid = m.get("id")
    if not mid or not isinstance(mid, str):
        return None
    meta = m.get("meta") if isinstance(m.get("meta"), dict) else {}
    top = m.get("top_provider") if isinstance(m.get("top_provider"), dict) else {}
    ctx: Any = (meta.get("n_ctx") or m.get("context_length") or m.get("max_model_len")  # the last: vLLM
                or m.get("context_window")  # Groq
                or top.get("context_length") or meta.get("n_ctx_train"))
    ctx = ctx if isinstance(ctx, int) and not isinstance(ctx, bool) and ctx > 0 else None
    out_tokens = top.get("max_completion_tokens") or m.get("max_completion_tokens")
    out_tokens = out_tokens if isinstance(out_tokens, int) and not isinstance(out_tokens, bool) else None
    caps: dict[str, Any] = {}
    arch = m.get("architecture") if isinstance(m.get("architecture"), dict) else {}
    modalities = arch.get("input_modalities")
    if isinstance(modalities, list):
        caps["vision"] = "image" in modalities
    params = m.get("supported_parameters")
    if isinstance(params, list):  # reported by the server; the application does not use these yet
        caps["server_reports_tools"] = "tools" in params
        caps["server_reports_structured_output"] = bool({"response_format", "structured_outputs"} & set(params))
    return ModelInfo(id=mid, context_length=ctx, capabilities=caps, source="discovered",
                     max_output_tokens=out_tokens, free=_is_free(m.get("pricing")), price=_price_of(m.get("pricing")))


# With ``free_only``, of the settings an operator adds to a request only these are sent. Everything else could choose another
# model or a paid extra (``models``, ``route``, ``plugins``, ``web_search_options``, …), and such fields are added by providers
# at any time: so this is a list of what is known to be harmless.
FREE_ONLY_SETTINGS = frozenset({
    "top_k", "top_p", "min_p", "top_a", "typical_p", "temperature", "seed", "stop", "frequency_penalty", "presence_penalty",
    "repetition_penalty", "repeat_penalty", "logit_bias", "reasoning", "reasoning_effort", "include_reasoning", "verbosity",
    "max_completion_tokens"})
LIST_MAX_AGE_S = 600.0  # names change; an older list has to be fetched again before it can vouch for where a model runs
PRICE_MAX_AGE_S = 60.0  # and prices. Between the list and the request there is always a moment in which a price can change

# What some servers and models refuse; ``omit_params`` of a model leaves them out.
OMITTABLE = ("temperature", "top_p", "stop", "seed", "stream_options", "max_tokens")


def ollama_cloud_name(model: str) -> bool:
    """Does Ollama run a model of this name on ollama.com, although one asks the server on one's own computer?

    The rule of its source (``internal/modelref``): the part after the last colon is ``cloud`` or ends with ``-cloud``."""
    tag = model.strip().rpartition(":")[2].strip().lower() if ":" in model else ""
    return tag == "cloud" or tag.endswith("-cloud") and "/" not in tag


def ollama_name(model: str) -> str:
    """The full name of a model at an Ollama server: ``x`` is ``x:latest`` there, and upper and lower case are the same."""
    name = model.strip().lower().removeprefix("registry.ollama.ai/").removeprefix("library/")
    return name if ":" in name.rpartition("/")[2] else f"{name}:latest"


class _ToolCalls:
    """Puts the pieces of streamed tool calls together. Bounded; whatever is malformed is passed on as it is and refused by
    the reader of the answer, which also validates every call."""

    MAX_CALLS = 16
    MAX_CHARS = 600_000

    def __init__(self) -> None:
        self.parts: dict[int, dict[str, Any]] = {}
        self.chars = 0
        self.at: dict[Any, int] = {}  # the place of a call by the ``index`` that the server uses
        self.last = -1

    def add(self, deltas: Any) -> None:
        for d in deltas if isinstance(deltas, list) else []:
            f = d.get("function") if isinstance(d, dict) else None
            if not isinstance(f, dict):
                continue
            # Not every server numbers the calls, and some give all of them the same number. A new id begins a new call if a name comes
            # with it or the call before is complete (some servers put a new id on every piece); a piece without a usable number
            # belongs to the call before it.
            index, new = d.get("index"), d.get("id")
            index = index if isinstance(index, int) and not isinstance(index, bool) else None
            i = self.at.get(index, -1) if index is not None else self.last
            other = new and self.parts[i]["id"] and new != self.parts[i]["id"] if i >= 0 else False
            if i < 0 or (other and (f.get("name") or index is None or self._complete(i))) or index is None and not new and f.get("name") and self.parts[i]["name"]:
                if len(self.parts) >= self.MAX_CALLS:
                    continue
                i = len(self.parts)
                self.parts[i] = {"name": "", "arguments": [], "id": ""}
                if index is not None:
                    self.at[index] = i
            self.last, p = i, self.parts[i]
            p["id"] = p["id"] or (str(new)[:200] if new else "")
            if isinstance(f.get("name"), str) and not p["name"]:
                p["name"] = f["name"][:100]
            args = f.get("arguments")
            if isinstance(args, dict):   # some servers send an object instead of its text
                args = json.dumps(args)
            if isinstance(args, str) and self.chars + len(args) <= self.MAX_CHARS:
                p["arguments"].append(args)
                self.chars += len(args)

    def _complete(self, i: int) -> bool:
        try:
            return isinstance(load_json("".join(self.parts[i]["arguments"])), dict)
        except ValueError:
            return False

    def text(self) -> str:
        out = []
        for _, p in sorted(self.parts.items()):
            raw = "".join(p["arguments"])
            if not p["name"] and not raw.strip():
                continue   # an empty piece is no call
            try:
                args = load_json(raw or "{}")
            except ValueError:
                args = {"unreadable": raw[:200]}
            out.append(json.dumps({"tool": p["name"], "arguments": args}, ensure_ascii=False))
        return "\n" + "\n".join(out) if out else ""


class OpenAICompatibleProvider(Provider):
    kind = "openai_compatible"
    SCHEMA_REQUESTS = True
    TOOL_REQUESTS = True
    OLLAMA_SERVER = False

    def __init__(self, cfg: ProviderConfig, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(cfg)
        if cfg.config.get("preset") == "groq":
            # Its documentation: no "structured outputs" for an answer that is streamed, and here every one is. So the form is described in words from
            # the start, instead of a request that is refused each time.
            self.SCHEMA_REQUESTS = False
        self.base_url = validate_base_url(cfg.base_url, cfg.locality)
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._known: dict[str, ModelInfo] = {}  # last discovery result, by model id
        self._known_at: float | None = None     # when that was (``clock``)
        self._answering = 0                     # streams that are open
        self._retired = False
        ignored = [str(k) for k in (cfg.config.get("extra_headers") or {}) if is_credential_header(str(k))]
        if ignored:  # configurations written before credential headers were refused keep working, but visibly
            log.warning("provider %s: extra_headers %s look like credentials and are NOT sent; use api_key_ref"
                        " (Authorization: Bearer) instead", cfg.id, ignored)

    def _key(self) -> str | None:
        """The credential, only ever for a header of a request to ``base_url``."""
        ref = self.cfg.config.get("api_key_ref") or None
        key = resolve_secret(ref)
        if ref and not key:
            raise ProviderError(ErrorCode.AUTH, f"the key is missing: {ref} has no value for this server. {NOT_SENT}", provider_id=self.id)
        if key and not (key.isascii() and key.isprintable()):
            raise ProviderError(ErrorCode.AUTH, f"the value of {ref} cannot be a key: it contains a line break or characters such as typographic"
                                f" quotes. {NOT_SENT}", provider_id=self.id)
        return key

    def _without_key(self, exc: ProviderError) -> ProviderError:
        """Some providers repeat the key in the text of an error, and those texts are stored and shown."""
        text = exc.message
        with contextlib.suppress(ValueError):
            if (key := resolve_secret(self.cfg.config.get("api_key_ref") or None)) and len(key) >= 6:
                text = text.replace(key, "[key]")
        exc.message = redact(text)[0]
        exc.args = (exc.message,)
        return exc

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if key := self._key():
            headers["Authorization"] = f"Bearer {key}"
        for k, v in (self.cfg.config.get("extra_headers") or {}).items():
            # Only non-secret, explicitly configured headers (e.g. OpenRouter attribution).
            if not is_credential_header(str(k)):
                headers[str(k)] = str(v)
        return headers

    def _trust_env(self) -> bool:
        """Use HTTP(S)_PROXY from the environment? Only for cloud providers unless explicitly configured.

        Traffic to local/private inference servers must never be handed to a proxy by default: that would send
        ``local_only`` prompts to whatever the proxy is.
        """
        configured = self.cfg.config.get("trust_env_proxy")
        if configured is None:
            return self.cfg.locality == "cloud"
        return bool(configured)

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=httpx.Timeout(self.cfg.timeout_s, connect=self.cfg.connect_timeout_s),
                transport=self._transport,
                follow_redirects=False,
                trust_env=self._trust_env(),
                event_hooks={"request": [self._count], "response": [self._heard]},
            )
        return self._client

    async def _heard(self, response: httpx.Response) -> None:
        if self.on_limits is not None:
            model = ""
            with contextlib.suppress(ValueError, AttributeError, httpx.RequestNotRead):  # a list of models has no body, and no model
                model = str(json.loads(response.request.content).get("model") or "")[:200]
            self.on_limits(response.headers, model)

    async def limits_of_key(self) -> dict[str, Any]:
        """What the provider says about the key itself. Only OpenRouter has a known address for that; asking costs nothing."""
        if not self._is_openrouter:
            raise ProviderError(ErrorCode.BAD_REQUEST, "no way is known to ask this provider for the limits of a key", provider_id=self.id)
        status, data = await self._get_json(f"{self.base_url}/key")
        if status != 200:
            raise self._map_error(status, str(data))
        return limits.of_key(data)

    async def _count(self, request: httpx.Request) -> None:
        """Every request passes here directly before it leaves. Those that make a model work count, whatever they are for: also a repeated
        one, and one of a test. Without a record of what it may cost, none of them leaves for a provider that may charge."""
        if self.on_connect is not None:
            await self.on_connect(request.url.host)
        if request.method != "POST" or request.url.path.endswith("/api/show"):
            return
        ticket = TICKET.get()
        if self.ledger is not None and rule_of(self.cfg) != "none" and (ticket is None or ticket.ended):
            raise ProviderError(ErrorCode.INTERNAL, f"a request without a record of its cost was held back. {NOT_SENT}", provider_id=self.id, retryable=False)
        if self.on_request is not None:
            self.on_request()
        if ticket is not None:
            ticket.sent += 1

    async def _reserve(self, model: str, purpose: str, prompt_tokens: int, max_tokens: int, cancel: asyncio.Event | None = None,
                       timeout_s: float | None = None, ref: str = "", limit: float | None = None) -> Ticket | None:
        """The record of a request that is about to be made, with its rules (see ``costs``). None: nothing about it can cost money."""
        if self.ledger is None or rule_of(self.cfg) == "none":
            return None
        if self.free_only:
            await self._look_up_costs()
        price = Price(0, 0) if self.free_only else owner_price(self.cfg, model) or await self._list_price(model, wanted=limit is not None)
        ticket: Ticket = await self.ledger.reserve(self.cfg, model, purpose, price=price, prompt_tokens=prompt_tokens, max_tokens=max_tokens, cancel=cancel,
                                                   timeout_s=timeout_s or self.cfg.timeout_s, ref=ref, limit=limit)
        return ticket

    async def _list_price(self, model: str, *, wanted: bool = False) -> Price | None:
        """Asks for the list only if a budget or a limit depends on it. A price that was right an hour ago vouches for nothing."""
        if (wanted or self._has_budget) and (self._known_at is None or clock() - self._known_at > PRICE_MAX_AGE_S):
            try:
                await self.discover_models()
            except ProviderError as exc:
                log.info("provider %s: no fresh price: %s", self.id, exc.message)
                return None  # and without a price the budget refuses the request
        known = self.listed(model)
        return known.price if known else None

    @property
    def _has_budget(self) -> bool:
        return any(self.cfg.config.get(k) is not None for k in ("daily_budget_usd", "monthly_budget_usd"))

    async def _look_up_costs(self) -> None:
        """An answer that was cut off brought no cost with it. OpenRouter tells it afterwards, if one asks with the name of the answer."""
        if not self._is_openrouter:
            return
        for row, name, model in self.ledger.to_look_up(self.cfg):
            try:
                status, data = await self._get_json(f"{self.base_url}/generation?id={quote(name, safe='')}")
            except ProviderError:
                return  # it stays unknown
            found = data.get("data") if status == 200 and isinstance(data, dict) else None
            if not isinstance(found, dict):
                continue
            usage = {"cost": found.get("total_cost"), "is_byok": found.get("is_byok"), "cost_details": {"upstream_inference_cost": found.get("upstream_inference_cost")}}
            if (cost := cost_of(usage)) is None:  # nothing that can be read, or a key of another company and not what that one charges
                continue
            tokens = [v if isinstance(v := found.get(k), int) and not isinstance(v, bool) else None for k in ("native_tokens_prompt", "native_tokens_completion")]
            self.ledger.settle(row, "reported" if cost > 0 else "confirmed_zero", cost, tuple(tokens), "asked for afterwards")
            self._charge({"cost": cost}, model)

    def _answer_room(self, req: ChatRequest) -> int:
        """The longest answer that will be paid for, or answers: settings of the owner can ask for several, or for a longer one."""
        settings, length = self.cfg.model_settings(req.model), req.params.max_tokens
        more = settings.get("generation") or {}
        if self.cfg.config.get("preset") == "gemini":
            from .gemini import thinking_room
            length += thinking_room(req.model, more)
        number = {k: int(v) for k in ("max_completion_tokens", "n", "best_of", "candidateCount") if isinstance(v := more.get(k), int | float) and 0 < v < 10**8}
        length = max(min(length, int(settings.get("max_output_tokens", 32768))), number.pop("max_completion_tokens", 0))
        return length * max(number.values(), default=1)

    @staticmethod
    def _end(ticket: Ticket | None, exc: ProviderError | None = None, *, before_sending: bool = False) -> None:
        """What a failure says about the cost."""
        if ticket is None:
            return
        if not ticket.sent or before_sending and ticket.sent == 1:
            ticket.end("not_sent")
        elif exc is not None and exc.answered and not exc.maybe_processed and ticket.sent == 1:
            ticket.end("refused", exc.code.value)
        else:
            ticket.end("broken", "cancelled" if exc is None or exc.code == ErrorCode.CANCELLED else exc.code.value)

    def _charge(self, usage: Any, model: str) -> None:
        """The list said that the model is free, and the provider says that it charged for it. Then the list is not to be trusted."""
        if self.free_only and (cost := cost_of(usage)) and not self.charged:
            self._charged = f"the provider reported a cost of {cost:g} for {model!r}, although its list gave no price"
            log.warning("provider %s: %s; free_only is set, so nothing more is sent", self.id, self._charged)
            if self.on_charge is not None:
                self.on_charge(self._charged)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def retire(self) -> None:
        self._retired = True
        if not self._answering:
            await self.aclose()

    @contextlib.asynccontextmanager
    async def _busy(self) -> AsyncIterator[None]:
        self._answering += 1
        try:
            yield
        finally:
            self._answering -= 1
            if self._retired and not self._answering:
                await self.aclose()

    def capabilities(self) -> Capabilities:
        caps = super().capabilities()
        caps.model_discovery = True
        caps.sources["model_discovery"] = "adapter"
        if "usage_reporting" not in caps.sources:
            # Usage is requested with stream_options.include_usage; whether a given server honours it is only
            # known after a real request, so this is the adapter's intent, not a guarantee.
            caps.usage_reporting = bool(self.cfg.config.get("stream_usage", True))
            caps.sources["usage_reporting"] = "adapter"
        return caps

    @property
    def is_ollama(self) -> bool:
        """An Ollama server, whichever of its two interfaces is used."""
        tags = self.cfg.config.get("native_tags")
        return self.OLLAMA_SERVER or bool(tags if tags is not None else urlsplit(self.base_url).port == 11434)

    def listed(self, model: str) -> ModelInfo | None:
        """The entry for ``model`` in the server's own list, as of the last discovery."""
        known = self._known.get(model)
        if known is None and self.is_ollama:
            known = next((m for name, m in self._known.items() if ollama_name(name) == ollama_name(model)), None)
        return known or self._known.get(f"{model}:latest")

    async def loaded_context(self, model: str) -> int | None:
        """The context that the server really runs ``model`` with, if it says so. Ask after a request: Ollama loads a model then."""
        if not self.is_ollama:
            known = self.listed(model)
            return known.context_length if known else None
        status, data = await self._get_json(f"{self._ollama_root()}/api/ps")
        running = data.get("models") if status == 200 and isinstance(data, dict) else None
        for m in running if isinstance(running, list) else []:
            if isinstance(m, dict) and ollama_name(str(m.get("name"))) == ollama_name(model) and isinstance(m.get("context_length"), int):
                return int(m["context_length"])
        return None

    def _ollama_root(self) -> str:
        return self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url

    def context_length_for(self, model: str) -> int | None:
        """Configured context length, else the one the server reported at the last discovery."""
        configured = self.cfg.model_settings(model).get("context_length")
        if isinstance(configured, int) and configured > 0:
            return configured
        known = self.listed(model)
        return known.context_length if known else None

    def model_vision(self, model: str) -> bool:
        """Image input: configured per model, else what the server reported for the model, else configured for all."""
        mc = self.cfg.model_settings(model)
        known = self.listed(model)
        if known and "vision" in known.capabilities and "vision" not in mc and "vision" not in (mc.get("capabilities") or {}):
            return bool(known.capabilities["vision"])
        return super().model_vision(model)

    async def list_models(self) -> list[ModelInfo]:
        configured = self.configured_models()
        try:
            discovered = await self.discover_models()
        except ProviderError:
            discovered = []
        known = {ollama_name(m.id) if self.is_ollama else m.id for m in configured}
        return configured + [m for m in discovered if (ollama_name(m.id) if self.is_ollama else m.id) not in known]

    @property
    def list_needs_key(self) -> bool:
        """Does the provider refuse its list of models without a valid key? Several give it to everybody (OpenRouter)."""
        return self.cfg.config.get("preset") in ("openai", "gemini")

    @property
    def free_only(self) -> bool:
        return bool(self.cfg.config.get("free_only"))

    @property
    def _is_openrouter(self) -> bool:
        host = (urlsplit(self.base_url).hostname or "").rstrip(".")
        return self.cfg.config.get("preset") == "openrouter" or host == "openrouter.ai" or host.endswith(".openrouter.ai")

    async def _check_model(self, model: str) -> None:
        """May a request for ``model`` be sent at all? Called for every request of every adapter, before it is made. ``_check_free`` comes
        later, when it is the turn of this request: waiting for the one before can take longer than a price may be old."""
        if self.ledger is not None and rule_of(self.cfg) == "undecided":
            raise ProviderError(ErrorCode.POLICY, f"{UNDECIDED}. {NOT_SENT}", provider_id=self.id, retryable=False)
        await self._check_stays_here(model)

    async def _check_free(self, model: str) -> None:
        """``free_only``: the provider's own list, not older than a minute, must give no price but zero for ``model``.

        A name that ends in ``:free`` proves nothing alone. Without such a list nothing is sent: no other model is taken instead."""
        why = ""
        if self.charged:
            raise ProviderError(ErrorCode.POLICY, f"free_only is set, and {self.charged}. The request was not sent. Look at your account there,"
                                " and confirm that under Admin, Costs, to go on using it", provider_id=self.id, retryable=False)
        if self._known_at is None or clock() - self._known_at > PRICE_MAX_AGE_S:
            try:
                await self.discover_models()
            except ProviderError as exc:
                why = f"the list of models could not be fetched ({exc.message})"
        known = self.listed(model) if self.is_ollama else self._known.get(model)  # a price is that of exactly this name
        if not why:
            if known is None:
                why = "the provider's list does not contain it"
            elif known.free is None:
                why = "OpenRouter promises that only for names that end in ':free', and lists their price as zero" if self._is_openrouter \
                    else "the provider reports no prices, so nothing can show that it is free"
            elif not known.free:
                why = "the provider reports a price for it"
            else:
                return
        raise ProviderError(ErrorCode.POLICY, f"free_only is set and model {model!r} is not known to be free: {why}. The request"
                            " was not sent", provider_id=self.id, retryable=False)

    def _runs_elsewhere(self, model: str) -> str | None:
        """The host a server on this computer or network passes requests for ``model`` on to, if it does (Ollama)."""
        known = self.listed(model)
        if host := known.capabilities.get("remote_host") if known else None:
            return str(host)
        return "ollama.com" if ollama_cloud_name(model) else None

    async def _check_stays_here(self, model: str) -> None:
        """A server declared as local or private must not be a way out: its approvals were given for data that stays there."""
        if self.cfg.locality == "cloud":
            return
        if self.is_ollama and not ollama_cloud_name(model):
            # An own name for a remote model shows only in the server's list, and what a name stands for can change.
            if self.listed(model) is None or self._known_at is None or clock() - self._known_at > LIST_MAX_AGE_S:
                await self.discover_models()
            if self.listed(model) is None:
                raise ProviderError(
                    ErrorCode.BAD_REQUEST, f"this server does not list a model {model!r}, so nothing shows that it would run there and not at"
                    f" ollama.com. The request was not sent. It lists: {', '.join(list(self._known)[:8])[:300] or 'none'}", provider_id=self.id)
        if host := self._runs_elsewhere(model):
            raise ProviderError(
                ErrorCode.POLICY, f"model {model!r} does not run on this server: Ollama passes the request on to {host}, but this"
                f" provider is declared as {self.cfg.locality}. The request was not sent. Choose a model that runs there, or add a"
                " second provider with locality 'cloud' and the approvals you want to give it", provider_id=self.id, retryable=False)

    async def _get_json(self, url: str) -> tuple[int, Any]:
        """GET with a bounded body. Returns (status, parsed JSON or error text)."""
        try:
            async with self.client.stream("GET", url, headers=self._headers(), timeout=10) as r:
                body = await _read_limited(r, MAX_BODY_BYTES if r.status_code == 200 else MAX_ERROR_BYTES,
                                           strict=r.status_code == 200, provider_id=self.id)
                status = r.status_code
        except httpx.HTTPError as exc:
            err = transport_error(exc, self.id, "model discovery")
            err.maybe_processed = False  # listing models may be repeated at any time
            raise err from exc
        if status != 200:
            return status, body.decode("utf-8", "replace")
        try:
            return status, load_json(body)
        except ValueError as exc:
            raise ProviderError(ErrorCode.INTERNAL, "provider returned malformed JSON", provider_id=self.id) from exc

    async def _discover(self) -> list[ModelInfo]:
        if self.is_ollama:
            status, data = await self._get_json(f"{self._ollama_root()}/api/tags")
            if status == 200 and isinstance(data, dict):
                return ollama_models(data)
        status, data = await self._get_json(f"{self.base_url}/models")
        if status in (404, 405, 501):
            raise ProviderError(ErrorCode.BAD_REQUEST, f"it answers, but gives no list of models at this address ({status}). Check the address; if it is"
                                " right, enter the names of the models yourself", provider_id=self.id)
        if status != 200:
            raise self._map_error(status, str(data))
        items = data.get("data", []) if isinstance(data, dict) else []
        out = []
        for m in (items if isinstance(items, list) else [])[:MAX_MODELS]:
            info = _model_info_from_entry(m) if isinstance(m, dict) else None
            if info is not None:
                out.append(info)
        return out

    async def discover_models(self) -> list[ModelInfo]:
        """Ask the server for its models and remember the answer. Raises ``ProviderError``."""
        try:
            models = await self._discover()
        except ProviderError as exc:
            raise self._without_key(exc) from exc.__cause__
        known: dict[str, ModelInfo] = {}
        for m in models:  # of two entries for one name, the one with a price counts
            if self._is_openrouter and m.free and not (m.id.endswith(":free") or m.id == "openrouter/free"):
                m.free = None  # its list gives the price of one of the companies that serve the model; another one may cost money
            if m.id not in known or m.free is not True:
                known[m.id] = m
        self._known, self._known_at = known, clock()
        return models

    def _map_error(self, status: int, body: str, headers: Any = None) -> ProviderError:
        if self.cfg.config.get("preset") == "gemini":  # Google's own errors, also behind its imitation of this interface
            from .gemini import map_gemini_error
            return map_gemini_error(status, body, self.id, headers=headers)
        return _map_status(status, body, self.id, headers=headers)

    async def health(self) -> HealthStatus:
        t0 = time.monotonic()
        try:
            models = await self.discover_models()
        except ProviderError as exc:
            return HealthStatus(ok=False, detail=exc.message, latency_ms=(time.monotonic() - t0) * 1000, code=exc.code)
        return HealthStatus(ok=True, detail="reachable", latency_ms=(time.monotonic() - t0) * 1000,
                            models=models)

    def _payload(self, req: ChatRequest, stream: bool) -> dict[str, Any]:
        model_settings = self.cfg.model_settings(req.model)
        length, sampling = req.params.max_tokens, True
        if self.cfg.config.get("preset") == "gemini":  # the same models behind another interface; what gemini.py says about them holds here
            from .gemini import takes_sampling, thinking_room
            length, sampling = length + thinking_room(req.model, model_settings.get("generation") or {}), takes_sampling(req.model)
        payload: dict[str, Any] = {
            "model": req.model,
            "messages": req.messages,
            "stream": stream,
            "max_tokens": min(length, int(model_settings.get("max_output_tokens", 32768))),
        }
        if sampling:
            payload["temperature"] = req.params.temperature
        if req.params.top_p is not None and sampling:
            payload["top_p"] = req.params.top_p
        if req.params.stop:
            payload["stop"] = req.params.stop
        if req.params.seed is not None:
            payload["seed"] = req.params.seed
        if stream and self.cfg.config.get("stream_usage", True):
            payload["stream_options"] = {"include_usage": True}
        if req.response_schema:
            payload["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "answer", "strict": True, "schema": req.response_schema}}
        if req.tools:
            payload["tools"] = req.tools
        # Model-specific generation settings from configuration (non-secret).
        for k, v in (model_settings.get("generation") or {}).items():
            if not self.free_only or k in FREE_ONLY_SETTINGS:
                payload.setdefault(k, v)
        if self.free_only and self._is_openrouter:
            # Its documentation: this "prevents your request from running when no endpoint is within your price limits". So the last check of
            # the price is made there, at the moment that counts, and not only by the list that was read here a moment ago.
            payload["provider"] = {"max_price": {"prompt": 0, "completion": 0, "request": 0, "image": 0}}
        elif self._is_openrouter and (t := TICKET.get()) is not None and t.price is not None and (self._has_budget or req.max_cost_usd is not None):
            # One name can stand for several companies with different prices. What was held against the budget is the price of the list.
            own = payload.get("provider") if isinstance(payload.get("provider"), dict) else {}
            most = {"prompt": round(t.price.prompt * 1e6, 9), "completion": round(t.price.completion * 1e6, 9), "request": t.price.request}  # per million tokens
            asked = own["max_price"] if isinstance(own.get("max_price"), dict) else {}
            payload["provider"] = {**own, "max_price": {**asked, **{k: min(v, asked[k]) if isinstance(asked.get(k), int | float) else v for k, v in most.items()}}}
        for k in model_settings.get("omit_params") or []:
            if k in OMITTABLE and (v := payload.pop(k, None)) is not None and k == "max_tokens":
                payload.setdefault("max_completion_tokens", v)  # the newer name; an answer is never left without a limit
        return payload

    def _leave_out(self, model: str, settings: dict[str, Any], names: dict[str, str]) -> None:
        """``omit_params`` for adapters with names of their own. The limit of an answer always stays."""
        for k in self.cfg.model_settings(model).get("omit_params") or []:
            settings.pop(names.get(k, ""), None)

    async def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        """What every adapter of this family has in common; the protocol itself is in ``_chat``."""
        started = finished = False
        text = TextJoiner()
        ticket: Ticket | None = None
        try:
            await self._check_model(req.model)
            ticket = await self._reserve(req.model, req.purpose, size_of(req), self._answer_room(req), cancel, req.timeout_s, req.ref, req.max_cost_usd)
            if self.free_only:
                await self._check_free(req.model)
            req = replace(req, ticket=ticket)
            TICKET.set(ticket)  # seen by the HTTP client, which is asked in the same step
            async with self._busy(), contextlib.aclosing(self._chat(req, cancel)) as events:
                async for ev in events:
                    if cancel.is_set():
                        raise ProviderError(ErrorCode.CANCELLED, "cancelled", provider_id=self.id)
                    if ev.type == "delta":
                        ev.text = text.add(ev.text)
                        if not ev.text:
                            continue
                        started = True
                    elif ev.type == "usage":
                        if ticket is not None:
                            ticket.saw(ev.usage)
                        self._charge(ev.usage, req.model)
                    elif ev.type == "done":
                        finished = True
                        if rest := text.rest():
                            yield StreamEvent(type="delta", text=rest)
                        # What comes after the last piece changes nothing, and the reader may not ask for more.
                        if ticket is not None:
                            ticket.end("complete")
                    yield ev
            if not finished:
                raise ended_early(self.id, started)
        except ProviderError as exc:
            if started:
                exc.started_output = exc.maybe_processed = True
                exc.retryable = False
            self._without_key(exc)
            self._end(ticket, exc)
            raise
        except httpx.HTTPError as exc:
            err = transport_error(exc, self.id)
            err.started_output = started
            self._end(ticket, err, before_sending=not err.maybe_processed and not started)
            raise err from exc
        finally:
            TICKET.set(None)
            self._end(ticket)  # nobody wants the rest of the answer any more

    async def _chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
        """One request. Yields ``done`` only if the server said that the answer is complete."""
        payload = self._payload(req, stream=True)
        finish_reason: str | None = None  # None: the server has not said yet that the answer is complete
        served = ""
        calls = _ToolCalls() if req.tools or req.described_tools else None
        timeout = req.timeout_s or self.cfg.timeout_s
        async with self.client.stream(
            "POST", "/chat/completions", json=payload, headers=self._headers(),
            timeout=httpx.Timeout(timeout, connect=self.cfg.connect_timeout_s),
        ) as resp:
            if resp.status_code != 200:
                body = (await _read_limited(resp, MAX_ERROR_BYTES, strict=False,
                                            provider_id=self.id)).decode("utf-8", "replace")
                raise self._map_error(resp.status_code, body, headers=resp.headers)
            if req.ticket is not None and self._is_openrouter:
                req.ticket.named(resp.headers.get("x-generation-id"))
            async for chunk in json_events(resp, self.id, timeout_s=timeout):
                if chunk is None:
                    finish_reason = finish_reason or "stop"
                    break
                if req.ticket is not None and self._is_openrouter:
                    req.ticket.named(chunk.get("id"))
                usage = chunk.get("usage") or (x["usage"] if isinstance(x := chunk.get("x_groq"), dict) and "usage" in x else None)
                if isinstance(usage, dict) and usage:  # first: what failed can have cost something too
                    yield StreamEvent(type="usage", usage=usage)
                if chunk.get("error") is not None:
                    raise self._stream_error(chunk["error"])
                if isinstance(chunk.get("model"), str):
                    served = chunk["model"][:200]
                for choice in (field(chunk, "choices", list, self.id) or [])[:1]:
                    if not isinstance(choice, dict):
                        raise unreadable(self.id)
                    # A server that does not stream sends one document, and calls the part ``message``.
                    delta = field(choice, "delta" if "delta" in choice else "message", dict, self.id) or {}
                    if text := self._text_of(delta):
                        yield StreamEvent(type="delta", text=text)
                    if calls is not None:
                        calls.add(delta.get("tool_calls"))
                    if choice.get("finish_reason"):  # keep reading: a trailing usage chunk may follow
                        finish_reason = str(choice["finish_reason"])
        if finish_reason is None:
            return
        if finish_reason == "error":  # OpenRouter: the model behind it failed; what arrived is not an answer
            raise ProviderError(ErrorCode.INTERNAL, "the provider reported an error while answering",
                                provider_id=self.id, retryable=False, maybe_processed=True)
        if finish_reason == "content_filter":  # as for Gemini: a filtered answer is not a complete one
            raise ProviderError(ErrorCode.POLICY, "the provider stopped the answer (content_filter)",
                                provider_id=self.id, retryable=False, maybe_processed=True)
        if calls is not None and (text := calls.text()):
            yield StreamEvent(type="delta", text=text)
        yield StreamEvent(type="done", finish_reason=finish_reason, model=served)

    def _text_of(self, delta: dict[str, Any]) -> str:
        """The text of one piece. Some servers send a list of parts, and a model that declines may do so in ``refusal``."""
        content = delta.get("content")
        if isinstance(content, list):
            content = "".join(str(x.get("text") or "") for x in content if isinstance(x, dict) and x.get("type") == "text")
        elif content is not None and not isinstance(content, str):
            raise unreadable(self.id)
        return (content or "") + (field(delta, "refusal", str, self.id) or "")

    def _stream_error(self, err: Any) -> ProviderError:
        """An error object delivered *inside* an answer that began well (OpenRouter does this): classify it by its own code.

        The provider had accepted the request then, whatever the code says, and a model may have worked on it."""
        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
        code = err.get("code") if isinstance(err, dict) else None
        if isinstance(code, int) and not isinstance(code, bool) and 400 <= code < 600:
            exc = self._map_error(code, json.dumps({"error": err}, default=str)[:2000])
            exc.maybe_processed = True
            return exc
        return ProviderError(ErrorCode.INTERNAL, f"provider error: {str(msg)[:300]}", provider_id=self.id,
                             retryable=False, maybe_processed=True)

    async def embed(self, texts: list[str], model: str) -> list[list[float]]:
        vectors = await self._scored(model, sum(map(tokens_in, texts)) + len(texts), lambda: self._embed(texts, model), "embedding")
        if len(vectors) != len(texts):
            raise ProviderError(ErrorCode.INTERNAL, "embedding count mismatch", provider_id=self.id)
        return vectors

    async def rerank(self, question: str, passages: list[str], model: str) -> list[float]:
        """How well each passage fits the question, in the order of ``passages``. ``POST /rerank`` is no part of OpenAI's interface; llama.cpp, vLLM and others have it."""
        size = sum(map(tokens_in, passages)) + (tokens_in(question) + 1) * len(passages)
        return await self._scored(model, size, lambda: self._rerank(question, passages, model), "reranking")

    async def _rerank(self, question: str, passages: list[str], model: str) -> list[float]:
        body = {"model": model, "query": question, "documents": passages, "top_n": len(passages)}
        payload = await self._numbers("/rerank", body, model)
        scores: dict[int, float] = {int(x["index"]): float(x["relevance_score"]) for x in payload["results"]}
        if sorted(scores) != list(range(len(passages))):
            raise ProviderError(ErrorCode.INTERNAL, "the answer does not say something about every passage", provider_id=self.id)
        return [scores[i] for i in range(len(passages))]

    async def _scored(self, model: str, tokens: int, call: Callable[[], Awaitable[Any]], what: str) -> Any:
        """As for ``stream_chat``: the same checks for every adapter, a model for numbers can be paid or remote too."""
        ticket, token = None, None
        try:
            await self._check_model(model)
            task = TASK.get()
            ticket = await self._reserve(model, task.purpose, tokens, 0, ref=task.ref, limit=task.limit)
            if self.free_only:
                await self._check_free(model)
            token = TICKET.set(ticket)
            async with self._busy():
                found = await call()
            if ticket is not None:
                ticket.end("complete")
            return [[float(x) for x in v] for v in found] if what == "embedding" else found
        except httpx.HTTPError as exc:
            err = transport_error(exc, self.id, f"{what} request")
            self._end(ticket, err, before_sending=not err.maybe_processed)
            raise err from exc
        except ProviderError as exc:
            self._without_key(exc)
            self._end(ticket, exc)
            raise
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:  # OverflowError: Infinity as a position
            raise ProviderError(ErrorCode.INTERNAL, f"malformed {'embeddings' if what == 'embedding' else what} response", provider_id=self.id) from exc
        finally:
            if token is not None:
                TICKET.reset(token)
            self._end(ticket)

    async def _embed(self, texts: list[str], model: str) -> list[list[float]]:
        if self.is_ollama and (vectors := await self._embed_whole(texts, model)) is not None:
            return vectors
        payload = await self._numbers("/embeddings", {"model": model, "input": texts}, model)
        return [d["embedding"] for d in sorted(payload.get("data", []), key=lambda d: d.get("index", 0))]

    async def _numbers(self, path: str, content: dict[str, Any], model: str) -> dict[str, Any]:
        async with self.client.stream("POST", path, json=content, headers=self._headers()) as r:
            body = await _read_limited(r, MAX_BODY_BYTES if r.status_code == 200 else MAX_ERROR_BYTES,
                                       strict=r.status_code == 200, provider_id=self.id)
        if r.status_code != 200:
            raise self._map_error(r.status_code, body.decode("utf-8", "replace"), headers=r.headers)
        payload = load_json(body)
        if (ticket := TICKET.get()) is not None:
            ticket.add(payload.get("usage"))
        self._charge(payload.get("usage"), model)
        if payload.get("error"):  # OpenRouter answers 200 and puts the error of the model's host inside
            raise self._stream_error(payload["error"])
        return dict(payload)

    async def _embed_whole(self, texts: list[str], model: str) -> list[list[float]] | None:
        """Ollama's own interface refuses a text that is too long for the model. Its imitation of OpenAI's cuts it and says nothing,
        so nobody would learn that the end of a passage is not part of its vector. None: this server has no such interface."""
        async with self.client.stream("POST", f"{self._ollama_root()}/api/embed", json={"model": model, "input": texts, "truncate": False},
                                      headers=self._headers()) as r:
            body = await _read_limited(r, MAX_BODY_BYTES if r.status_code == 200 else MAX_ERROR_BYTES,
                                       strict=r.status_code == 200, provider_id=self.id)
        if r.status_code in (404, 405) and b"model" not in body.lower():
            return None
        if r.status_code != 200:
            raise self._ollama_error(r.status_code, body.decode("utf-8", "replace"), headers=r.headers)
        answer = load_json(body)
        if (ticket := TICKET.get()) is not None:
            ticket.add({"prompt_tokens": answer["prompt_eval_count"]} if "prompt_eval_count" in answer else None)
        vectors: list[list[float]] = answer["embeddings"]
        return vectors

    def _ollama_error(self, status: int, body: str, headers: Any = None) -> ProviderError:
        return _map_status(status, body, self.id, headers=headers)
