"""Provider registry, health/availability tracking, usage accounting and routing."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import sqlite3
import time
import tomllib
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .. import privacy
from ..aio import wait_for
from ..config import ConfigError, is_valid_secret_ref
from ..core import netpolicy
from ..core.connections import Connections
from ..core.netpolicy import is_this_computer
from ..db import Database, dumps, loads, now
from . import costs, limits
from .base import (
    LAST_CHECK,
    NOT_SENT,
    ChatRequest,
    CostLimit,
    ErrorCode,
    HealthStatus,
    Provider,
    ProviderConfig,
    ProviderError,
    StreamEvent,
    Withdrawn,
    clean_usage,
    in_words,
    last_check,
    or_cancelled,
    same_model,
    stream_until_cancelled,
)
from .batch_export import BatchExportProvider
from .gemini import DEFAULT_BASE_URL as GEMINI_BASE_URL
from .gemini import GeminiProvider
from .ollama import DEFAULT_BASE_URL as OLLAMA_BASE_URL
from .ollama import OllamaProvider
from .openai_compatible import (
    OMITTABLE,
    PRESETS,
    OpenAICompatibleProvider,
    validate_base_url,
    validate_extra_headers,
)
from .simulated import SimulatedProvider
from .status import ProviderChecks, capability_report, provider_status, setup_of

log = logging.getLogger("airag.providers")

PROVIDER_KINDS = {"simulated", "openai_compatible", "gemini", "ollama", "worker_pool", "batch_export"}
NETWORK_KINDS = {"openai_compatible", "gemini", "ollama"}
MODELS_SHOWN = 1000
LIMITED_FOR_S = 60.0  # shown as rate limited for so long if the provider does not say how long
_QUOTA = re.compile(r"quota|payment|credits|billing", re.I)


class RoutingError(Exception):
    def __init__(self, message: str, reasons: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.reasons = reasons or {}


# The provider works; it did not take this request.
KEEP_FAILURES = 1000
NO_FAULT = (ErrorCode.BAD_REQUEST, ErrorCode.CONTEXT_LENGTH, ErrorCode.POLICY)


@dataclass
class Availability:
    healthy: bool | None = None
    detail: str = ""
    last_check: float = 0.0
    latency_ms: float | None = None
    consecutive_failures: int = 0
    circuit_open_until: float = 0.0
    models: list[dict[str, Any]] = field(default_factory=list)
    models_at: float = 0.0      # when the list was fetched
    last_error: str = ""        # of the last request, until one succeeds
    last_error_code: str = ""
    last_error_at: float = 0.0
    limited_until: float = 0.0  # the provider asked for fewer requests
    quota: bool = False         # the last request was refused because of a quota or a payment
    refused: str = ""           # the last check found the key refused, or missing
    list_refused: bool = False  # answers come although the list of models is refused: a key with fewer rights
    # Embeddings fail for themselves: a search that finds no embedding model must not stop the chat with the same provider, and
    # answers in the chat say nothing about the embedding model.
    embeddings_failures: int = 0
    embeddings_open_until: float = 0.0
    error_of: str = ""          # chat | embeddings: what the last error was about
    limits: dict[str, dict[str, Any]] = field(default_factory=dict)  # what the provider itself has said is left
    key_limits: dict[str, Any] | None = None  # the same for its key, if somebody has asked

    def to_dict(self) -> dict[str, Any]:
        return {
            "healthy": self.healthy,
            "detail": self.detail,
            "last_check": self.last_check,
            "latency_ms": self.latency_ms,
            "consecutive_failures": self.consecutive_failures,
            "circuit_open": self.circuit_open_until > time.time(),
            "circuit_open_until": self.circuit_open_until or None,
            "models": self.models,
            "models_at": self.models_at or None,
            "last_error": self.last_error,
            "refused": self.refused,
        }


@dataclass
class RoutingPolicy:
    """How a request chooses providers.

    * ``provider_id``: explicitly requested provider (manual selection).
    * ``fallbacks``: ordered, explicitly approved fallback providers. Fallback
      NEVER goes to a provider outside this list.
    * ``local_only``: restrict to providers with locality ``local``.
    * ``require``: capability names that must be true (e.g. ``vision``).
    """

    provider_id: str | None = None
    model: str | None = None
    fallbacks: list[str] = field(default_factory=list)
    local_only: bool = False
    require: list[str] = field(default_factory=list)
    allow_auto: bool = False  # when no provider chosen, pick highest-priority eligible

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> RoutingPolicy:
        d = d or {}
        return cls(
            provider_id=d.get("provider_id") or None,
            model=d.get("model") or None,
            fallbacks=[str(x) for x in d.get("fallbacks", [])][:8],
            local_only=bool(d.get("local_only", False)),
            require=[str(x) for x in d.get("require", [])],
            allow_auto=bool(d.get("allow_auto", False)),
        )


@dataclass
class Candidate:
    provider: Provider
    model: str
    reason: str
    passed_over: dict[str, str] = field(default_factory=dict)  # providers before this one that cannot be used now, and why
    only_free: bool = False  # it stands in for a provider that may only be used for free


# Everything that can be set under ``config``. A misspelled ``free_only`` must not be overlooked.
CONFIG_KEYS = frozenset({
    "models", "default_model", "timeout_s", "connect_timeout_s", "max_concurrency", "max_retries", "api_key_ref",
    "preset", "native_tags", "native_tools", "capabilities", "daily_request_limit", "queue_timeout_s", "job_deadline_s",
    "max_attempts", "extra_headers", "stream_usage", "trust_env_proxy", "token_delay_ms", "mode", "fail",
    "fail_after_tokens", "fail_code", "max_context", "notes", "free_only", "num_ctx", "keep_alive",
    "embedding_task_type", "embedding_dimensions", "export_ttl_hours",
    "may_cost", "prices", "daily_budget_usd", "monthly_budget_usd", "unknown_cost_limit", "keyless", "background_checks",
})
FILE_KEYS = frozenset({"id", "kind", "display_name", "locality", "base_url", "approved_classifications", "enabled", "priority", "config"})
_NUMBERS: dict[str, tuple[float, float]] = {"max_concurrency": (1, 1000), "max_retries": (0, 1000), "daily_request_limit": (1, 10**9), "num_ctx": (1, 10**8), "max_context": (1, 10**8),
            "embedding_dimensions": (1, 100_000), "max_attempts": (1, 10), "queue_timeout_s": (0, 10**7), "job_deadline_s": (1, 10**7),
            "export_ttl_hours": (0.01, 10**5), "daily_budget_usd": (0, 10**6), "monthly_budget_usd": (0, 10**6), "unknown_cost_limit": (1, 1000)}
_OF_A_MODEL: dict[str, tuple[float, float]] = {"context_length": (1, 10**8), "num_ctx": (1, 10**8), "max_output_tokens": (1, 10**8)}
_ZERO_IS_NOT_SET = ("daily_request_limit", "num_ctx", "max_context", "embedding_dimensions", "context_length", "max_output_tokens")


def _tidy(c: dict[str, Any]) -> dict[str, Any]:
    """What versions before 0.1.0rc8 stored or read from a file without a word, in its proper form: a number written as text, 0 or
    nothing for "not set", and more (or fewer) attempts or requests at once than make sense. Never raises."""
    def one(d: dict[str, Any], limits: dict[str, tuple[float, float]]) -> dict[str, Any]:
        out = {k: v for k, v in d.items() if v is not None}
        for k in limits.keys() & out.keys():
            if isinstance(out[k], str):
                with contextlib.suppress(ValueError):
                    n = float(out[k])
                    out[k] = int(n) if n.is_integer() else n
            if isinstance(out[k], bool) or not isinstance(out[k], int | float):
                continue
            if out[k] == 0 and k in _ZERO_IS_NOT_SET:
                del out[k]
            elif k in ("max_concurrency", "max_retries"):
                out[k] = min(max(out[k], limits[k][0]), limits[k][1])
        return out

    c = one(c, _NUMBERS)
    if isinstance(c.get("models"), list):
        c["models"] = [one(m, _OF_A_MODEL) if isinstance(m, dict) else m for m in c["models"]]
    return c


def _check_types(c: dict[str, Any]) -> None:
    """A setting of the wrong type would only be noticed when the provider is used, or when the list of all providers is drawn."""
    def numbers(d: dict[str, Any], limits: dict[str, tuple[float, float]], where: str = "") -> None:
        for k, (low, high) in limits.items():
            v = d.get(k)
            if v is not None and (isinstance(v, bool) or not isinstance(v, int | float) or not low <= v <= high):
                raise ValueError(f"{where}{k} must be a number from {low} to {high}, not {v!r}"[:300])

    numbers(c, _NUMBERS)
    for k in ("free_only", "may_cost", "keyless", "background_checks", "stream_usage", "trust_env_proxy", "native_tags", "native_tools"):
        if not isinstance(c.get(k, False), bool):
            raise ValueError(f"{k} must be true or false, not {c[k]!r}"[:300])
    for k in ("capabilities", "extra_headers"):
        if not isinstance(c.get(k, {}), dict):
            raise ValueError(f"{k} must be an object, not a {type(c[k]).__name__}")
    if not isinstance(c.get("models", []), list):
        raise ValueError("models must be a list")
    costs.check_settings(c)
    if (caps := c.get("capabilities")) and "max_context" in caps:
        numbers(caps, {"max_context": (1, 10**8)}, "capabilities: ")
    for m in c.get("models", []):
        if isinstance(m, dict):
            numbers(m, _OF_A_MODEL, f"model {str(m.get('id'))[:80]}: ")
            for k in ("generation", "capabilities"):
                if not isinstance(m.get(k) or {}, dict):
                    raise ValueError(f"model {str(m.get('id'))[:80]}: {k} must be an object")


def _elsewhere(cfg: ProviderConfig) -> bool:
    """Is it called local although its address belongs to another computer? What is approved for ``local`` must not go there."""
    return cfg.kind in ("openai_compatible", "ollama", "gemini") and cfg.locality == "local" and bool(cfg.base_url) \
        and not is_this_computer(urlsplit(cfg.base_url).hostname or "")


def moved_away(r: Any) -> str:
    """For a stored provider that is treated as another computer although it was saved as this one: what that means."""
    cfg = _stored(r)
    if not _elsewhere(cfg):
        return ""
    return (f"{urlsplit(cfg.base_url).hostname} is not this computer, although it was saved as such. It is treated as another computer of yours"
            + (", so data marked local_only is not sent there any more" if "local_only" in cfg.approved_classifications else ""))


def not_as_stored(db: sqlite3.Connection) -> dict[str, str]:
    """Stored providers that this version cannot use, or uses in another way than they were saved, and why."""
    out = {}
    for r in db.execute("SELECT * FROM providers").fetchall():
        try:
            _check_types(_stored(r).config)
            why = moved_away(r)
            if not why and r["enabled"] and costs.rule_of(_stored(r)) == "undecided":
                why = f"no request is sent to it: {costs.UNDECIDED}"
        except (ValueError, TypeError, AttributeError) as exc:
            why = f"its settings cannot be used: {exc}"[:400]
        if why:
            out[str(r["id"])] = why
    return out


def file_entries(path: str) -> Iterator[tuple[dict[str, Any], ProviderConfig | None, str]]:
    """The providers of a TOML file: the entry, its configuration if it can be used, and what is wrong with it."""
    with Path(path).open("rb") as fh:
        try:
            data = tomllib.load(fh)
        except ValueError as exc:
            raise ConfigError(f"{path} cannot be read: {exc}") from exc
    entries = data.get("providers", [])
    if not isinstance(entries, list) or not all(isinstance(p, dict) and p.get("id") and p.get("kind") for p in entries):
        raise ConfigError(f"{path}: every provider begins with [[providers]] and needs an id and a kind")
    for p in entries:
        try:
            yield p, *_from_file(p, Path(path).name)
        except (ValueError, TypeError, AttributeError, OverflowError) as exc:
            yield p, None, f"{exc} (in {Path(path).name}). The provider stays off until this is corrected"[:500]


def _from_file(p: dict[str, Any], file: str) -> tuple[ProviderConfig, str]:
    unknown = [f"{k!r} beside 'kind'" + (" (it belongs under [providers.config])" if k in CONFIG_KEYS else "") for k in p if k not in FILE_KEYS]
    unknown += [f"{k!r} under [providers.config]" for k in p.get("config", {}) if k not in CONFIG_KEYS]
    cfg = ProviderConfig(
        id=str(p["id"]),
        kind=str(p["kind"]),
        display_name=str(p.get("display_name", p["id"])),
        locality=str(p.get("locality", "cloud")),
        base_url=str(p.get("base_url", "")),
        approved_classifications=list(p.get("approved_classifications", ["public"])),
        enabled=str(p.get("enabled", True)).strip().lower() in ("true", "1", "yes", "on"),
        priority=int(p.get("priority", 100)),
        config=dict(p.get("config", {})),
        managed_by="config",
    )
    if _elsewhere(cfg):
        log.warning("provider %s: %s is not this computer; it is used as 'private_remote', and nothing marked local_only goes there. Set"
                    " locality in the file", cfg.id, urlsplit(cfg.base_url).hostname)
        cfg.locality = "private_remote"
        cfg.approved_classifications = [c for c in cfg.approved_classifications if c != "local_only"]
    cfg = validate_provider_config(cfg)
    if not unknown:
        return cfg, ""
    cfg.enabled = False
    return cfg, f"unknown setting in {file}: {', '.join(unknown)[:400]}. The provider stays off until this is corrected"


def _row_to_cfg(r: Any) -> ProviderConfig:
    cfg = _stored(r)
    if _elsewhere(cfg):  # saved by a version that did not look, or the address has changed hands
        cfg.locality = "private_remote"
        cfg.approved_classifications = [c for c in cfg.approved_classifications if c != "local_only"]
    return cfg


def _stored(r: Any) -> ProviderConfig:
    return ProviderConfig(
        id=r["id"],
        kind=r["kind"],
        display_name=r["display_name"],
        locality=r["locality"],
        base_url=r["base_url"],
        approved_classifications=loads(r["approved_classifications_json"], []),
        enabled=bool(r["enabled"]),
        priority=int(r["priority"]),
        config=_tidy(loads(r["config_json"], {})),
        managed_by=r["managed_by"],
    )


def validate_provider_config(cfg: ProviderConfig) -> ProviderConfig:
    if not cfg.id or len(cfg.id) > 64 or not cfg.id.replace("-", "").replace("_", "").isalnum():
        raise ValueError("provider id must be 1-64 chars of letters, digits, '-' or '_'")
    if cfg.kind not in PROVIDER_KINDS:
        raise ValueError(f"unknown provider kind {cfg.kind!r}")
    if abs(cfg.priority) >= 2**31:
        raise ValueError("priority must be a number like 100")
    cfg.config = _tidy(cfg.config)
    _check_types(cfg.config)
    if cfg.kind in ("worker_pool", "batch_export"):
        cfg.locality = "worker_pool"
    if cfg.kind == "simulated" and cfg.locality not in ("local", "private_remote", "cloud"):
        # A simulated provider never sends data anywhere; its declared locality only exists so that
        # routing and privacy rules can be exercised offline.
        cfg.locality = "local"
    cfg.approved_classifications = privacy.validate_approvals(cfg.approved_classifications, cfg.locality)
    if cfg.kind == "openai_compatible":
        preset = PRESETS.get(str(cfg.config.get("preset", "")), {})
        if not cfg.base_url and preset:
            cfg.base_url = preset["base_url"]
        if preset.get("native_tags"):
            cfg.config.setdefault("native_tags", True)
        cfg.base_url = validate_base_url(cfg.base_url, cfg.locality)
    elif cfg.kind in ("gemini", "ollama"):
        cfg.base_url = validate_base_url(cfg.base_url or (GEMINI_BASE_URL if cfg.kind == "gemini"
                                                          else OLLAMA_BASE_URL), cfg.locality)
    if cfg.locality in ("local", "private_remote") and cfg.kind in NETWORK_KINDS and netpolicy.is_known_service(urlsplit(cfg.base_url).hostname or ""):
        raise ValueError(f"{urlsplit(cfg.base_url).hostname} is a service on the Internet, not a computer of yours. Choose 'cloud'")
    if _elsewhere(cfg):
        raise ValueError(f"{urlsplit(cfg.base_url).hostname} is not this computer, so the provider cannot be 'local'. Choose 'private_remote' for"
                         " another computer of yours (data marked local_only is not sent there), or 'cloud' for a service")
    for m in cfg.config.get("models", []) or []:
        if not ((isinstance(m, str) and m) or (isinstance(m, dict) and isinstance(m.get("id"), str) and m["id"])):
            raise ValueError("models entries must be a model id string or an object with a non-empty 'id'")
        omit = m.get("omit_params") if isinstance(m, dict) else None
        if omit is not None and not (isinstance(omit, list) and set(map(str, omit)) <= set(OMITTABLE)):
            raise ValueError(f"omit_params must be a list of some of {', '.join(OMITTABLE)}")
    validate_extra_headers(cfg.config.get("extra_headers"))
    ref = str(cfg.config.get("api_key_ref", ""))
    if not is_valid_secret_ref(ref):
        raise ValueError("api_key_ref must be 'env:NAME' or 'file:/path', with the name of a variable (never a literal key)")
    for key in ("timeout_s", "connect_timeout_s"):
        if key in cfg.config and not (0 < float(cfg.config[key]) <= 3600):
            raise ValueError(f"{key} must be in (0, 3600]")
    return cfg


def _dearer(cfg: ProviderConfig) -> str | None:
    """Nobody who chose a free provider has agreed to pay because it fails."""
    if cfg.locality == "cloud" and not cfg.config.get("free_only"):
        return "it may cost money, and the provider that you chose may only be used for free, or does not exist any more"
    return None


def _wants_free(policy: RoutingPolicy, chosen: ProviderConfig | None) -> bool:
    """Of a chosen provider that was deleted, nobody can say any more whether it was free. Then nothing that costs money takes its place."""
    return bool(policy.provider_id) and (chosen is None or bool(chosen.config.get("free_only")))


class ProviderRegistry:
    def __init__(self, db: Database, *, worker_pool_factory: Callable[[ProviderConfig], Provider] | None = None,
                 circuit_threshold: int = 3, circuit_cooldown_s: float = 30.0, connections: Connections | None = None) -> None:
        self.db = db
        self.connections = connections or Connections(db)
        self.costs = costs.CostLedger(db)
        self.checks = ProviderChecks(db)
        self.worker_pool_factory = worker_pool_factory
        self._providers: dict[str, Provider] = {}
        self._sigs: dict[str, str] = {}
        self._semaphores: dict[str, asyncio.Semaphore] = {}
        self.availability: dict[str, Availability] = {}
        self.unusable: dict[str, str] = {}  # providers whose settings cannot be used, and why
        self._unsaved_charges: dict[str, str] = {}  # why a free provider was stopped, while the database could not be written
        self.circuit_threshold = circuit_threshold
        self.circuit_cooldown_s = circuit_cooldown_s
        self._health_task: asyncio.Task[None] | None = None

    # -- configuration -----------------------------------------------------------
    def list_configs(self, include_disabled: bool = True) -> list[ProviderConfig]:
        sql = "SELECT * FROM providers"
        if not include_disabled:
            sql += " WHERE enabled = 1"
        return [_row_to_cfg(r) for r in self.db.query(sql + " ORDER BY priority, id")]

    def get_config(self, provider_id: str) -> ProviderConfig | None:
        r = self.db.one("SELECT * FROM providers WHERE id = ?", (provider_id,))
        return _row_to_cfg(r) if r else None

    def upsert(self, cfg: ProviderConfig) -> ProviderConfig:
        cfg = validate_provider_config(cfg)
        self.unusable.pop(cfg.id, None)
        old = self.get_config(cfg.id)
        if old is not None and setup_of(old) != setup_of(cfg):
            self.availability.pop(cfg.id, None)  # what was seen at another address, or with another key
        t = now()
        self.db.execute(
            "INSERT INTO providers(id, kind, display_name, locality, base_url, approved_classifications_json,"
            " config_json, enabled, priority, managed_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET kind=excluded.kind, display_name=excluded.display_name,"
            " locality=excluded.locality, base_url=excluded.base_url,"
            " approved_classifications_json=excluded.approved_classifications_json,"
            " config_json=excluded.config_json, enabled=excluded.enabled, priority=excluded.priority,"
            " managed_by=excluded.managed_by, updated_at=excluded.updated_at",
            (cfg.id, cfg.kind, cfg.display_name, cfg.locality, cfg.base_url, dumps(cfg.approved_classifications),
             dumps(cfg.config), int(cfg.enabled), cfg.priority, cfg.managed_by, t, t),
        )
        return cfg

    def delete(self, provider_id: str) -> bool:
        cur = self.db.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
        p = self._providers.pop(provider_id, None)
        if p is not None:
            with contextlib.suppress(RuntimeError):
                asyncio.get_running_loop().create_task(p.aclose())
        self.availability.pop(provider_id, None)
        return cur.rowcount > 0

    def seed_defaults(self, *, simulated: bool) -> None:
        if simulated and self.get_config("simulated") is None:
            self.upsert(ProviderConfig(
                id="simulated",
                kind="simulated",
                display_name="Simulated (offline, no real model)",
                locality="local",
                approved_classifications=list(privacy.CLASSIFICATIONS),
                priority=1000,
                managed_by="seed",
                config={"models": [{"id": "sim-echo", "context_length": 32768}], "token_delay_ms": 10},
            ))

    def load_file(self, path: str) -> list[str]:
        """Upsert providers from a TOML file (``[[providers]]`` tables).

        A provider with a setting that nobody knows stays switched off until it is corrected: it could be ``free_only`` in the
        wrong place. So does one with a wrong value. Neither stops the others, or the server."""
        loaded = []
        for entry, cfg, why in file_entries(path):
            if cfg is None:
                self._switch_off(str(entry["id"])[:100], why, entry)
                continue
            self.upsert(cfg)
            if why:
                self.unusable[cfg.id] = why
                log.error("provider %s: %s", cfg.id, why)
            loaded.append(cfg.id)
        return loaded

    def _switch_off(self, provider_id: str, why: str, entry: dict[str, Any]) -> None:
        """An entry of the file that cannot be used. What an earlier start has stored stays as it is, but off; of a new one only
        its name is kept, for the list."""
        log.error("provider %s: %s", provider_id, why)
        if self.db.execute("UPDATE providers SET enabled = 0, managed_by = 'config' WHERE id = ?", (provider_id,)).rowcount == 0:
            try:
                self.upsert(ProviderConfig(id=provider_id, kind=str(entry["kind"]), display_name=str(entry.get("display_name") or provider_id)[:200],
                                           locality="cloud", approved_classifications=[], enabled=False, managed_by="config",
                                           base_url="https://not-set.example.invalid" if entry["kind"] in ("openai_compatible", "gemini", "ollama") else ""))
            except ValueError:
                return  # not even that can be stored; the log says why
        self.unusable[provider_id] = why

    # -- instances ---------------------------------------------------------------
    def _build(self, cfg: ProviderConfig) -> Provider:
        if cfg.kind == "simulated":
            return SimulatedProvider(cfg)
        if cfg.kind == "openai_compatible":
            return OpenAICompatibleProvider(cfg)
        if cfg.kind == "batch_export":
            return BatchExportProvider(cfg, self.db)
        if cfg.kind == "gemini":
            return GeminiProvider(cfg)
        if cfg.kind == "ollama":
            return OllamaProvider(cfg)
        if cfg.kind == "worker_pool":
            if self.worker_pool_factory is None:
                raise ProviderError(ErrorCode.UNAVAILABLE, "worker pools are not configured", provider_id=cfg.id)
            return self.worker_pool_factory(cfg)
        raise ProviderError(ErrorCode.BAD_REQUEST, f"unknown provider kind {cfg.kind}", provider_id=cfg.id)

    def get(self, provider_id: str) -> Provider | None:
        cfg = self.get_config(provider_id)
        if cfg is None:
            self._providers.pop(provider_id, None)
            return None
        sig = dumps([cfg.kind, cfg.base_url, cfg.config, cfg.locality, cfg.approved_classifications, cfg.enabled])
        existing = self._providers.get(provider_id)
        if existing is not None and self._sigs.get(provider_id) == sig:
            existing.cfg = cfg
            return existing
        try:
            _check_types(dict(cfg.config))
            p = self._build(cfg)
            p.capabilities()
            slots = asyncio.Semaphore(cfg.max_concurrency)
        except (ValueError, TypeError, AttributeError, KeyError) as exc:  # saved by an earlier version; one such must not stop the others
            if self.unusable.get(provider_id) != str(exc)[:300]:
                log.error("provider %s cannot be used: %s", provider_id, exc)
            self.unusable[provider_id] = str(exc)[:300]
            return None
        if cfg.enabled:  # why the file switched a provider off stays known
            self.unusable.pop(provider_id, None)
        if existing is not None:
            with contextlib.suppress(RuntimeError):
                asyncio.get_running_loop().create_task(existing.retire())
        p.on_connect = lambda host="": self._may_connect(cfg, host)
        if isinstance(p, OpenAICompatibleProvider):  # and those that are built on it: all that send requests themselves
            p.on_request = lambda: self._count(cfg)
            # Whatever has become of the entry meanwhile, and whichever process it was: a cost stops the provider everywhere.
            p.on_charge = lambda why: self._charged(self.get_config(provider_id) or cfg, why)
            p.on_limits = lambda headers, model="": self._heard(cfg.id, headers, model)
            p.is_stopped = lambda: self.stopped(self.get_config(provider_id) or cfg)
            p.ledger = self.costs
        self._providers[provider_id] = p
        self._sigs[provider_id] = sig
        self._semaphores[provider_id] = slots
        return p

    def no_connection(self, cfg: ProviderConfig) -> str:
        """Why no connection to this provider is opened, for whatever purpose; '' if one may be."""
        if why := self.connections.blocks(cfg.locality):
            return why
        if cfg.kind in NETWORK_KINDS and cfg.locality == "cloud" and not cfg.config.get("api_key_ref") and not cfg.config.get("keyless"):
            return ("its entry names no key, and nobody has confirmed that this service needs none. An administrator names the key, or confirms that,"
                    " under Admin, Providers, Edit")
        return ""

    async def _may_connect(self, cfg: ProviderConfig, host: str = "") -> None:
        """Asked by the HTTP client before every request, also for a list of models. ``host``: where this request goes."""
        now_ = self.get_config(cfg.id)
        why = "" if now_ is not None and now_.enabled else "the provider was switched off or deleted before the request left"
        cfg = now_ or cfg
        why = why or self.no_connection(cfg)
        if not why and host and cfg.locality == "private_remote" and self.connections.mode() != "normal" and (public := await netpolicy.outside_own_network(host)):
            why = f"offline mode is on, and {public}: it is not in your own network"
        if why:
            raise ProviderError(ErrorCode.POLICY, f"{why}. {NOT_SENT}", provider_id=cfg.id, retryable=False)

    def _count(self, cfg: ProviderConfig) -> None:
        """One request is about to be sent. The limit holds for every purpose, and nothing that was not sent is counted."""
        limit = cfg.config.get("daily_request_limit")
        if (check := LAST_CHECK.get()) is not None:
            check()
        try:
            with self.db.tx():  # another process counts for the same limit
                if limit is not None and self.usage_today(cfg.id)["requests"] >= int(limit):
                    raise ProviderError(ErrorCode.POLICY, f"your limit of {int(limit)} requests a day for this provider is reached. The request was not"
                                        " sent. The count begins again at 00:00 UTC", provider_id=cfg.id, retryable=False)
                self.add_requests(cfg.id, 1)
        except sqlite3.Error as exc:
            if limit is not None:
                raise ProviderError(ErrorCode.UNAVAILABLE, f"the request could not be counted for your daily limit ({type(exc).__name__}). {NOT_SENT}",
                                    provider_id=cfg.id, retryable=False) from exc
            log.warning("a request to provider %s could not be counted: %s", cfg.id, exc)

    def _heard(self, provider_id: str, headers: Any, model: str = "") -> None:
        if found := limits.from_headers(headers):
            mine = self.avail(provider_id).limits
            for kind, v in found.items():  # several providers count for each model by itself, and their headers do not say so
                mine[f"{kind} {model}".strip()] = {**v, "what": kind, "model": model}
            while len(mine) > 60:
                del mine[min(mine, key=lambda k: mine[k]["seen_at"])]

    def add_requests(self, provider_id: str, n: int) -> None:
        self._use(provider_id, requests=n)

    def forgive(self, provider_id: str) -> int:
        """The owner has confirmed that they looked at their account. Nothing else ends a stop: saving an entry can have any reason."""
        self._unsaved_charges.pop(provider_id, None)
        self.checks.forgive(provider_id)
        cfg = self.get_config(provider_id)
        return self.costs.acknowledge(cfg) if cfg is not None else 0

    def _charged(self, cfg: ProviderConfig, why: str) -> None:
        self._unsaved_charges[cfg.id] = why
        with contextlib.suppress(sqlite3.Error):  # a full disk must not make the stop forgotten
            self.checks.note_charge(cfg, why)
            del self._unsaved_charges[cfg.id]

    def stopped(self, cfg: ProviderConfig) -> str:
        """Why a provider that may only be used for free gets nothing more, '' if nothing is in the way."""
        if (why := self._unsaved_charges.get(cfg.id)) and cfg.config.get("free_only"):
            self._charged(cfg, why)
            return why
        return self.checks.charged(cfg) or self.costs.stopped(cfg)

    def moved(self, provider_id: str) -> str:
        """Whether a stored provider is used as another computer although it was saved as this one, in words."""
        r = self.db.one("SELECT * FROM providers WHERE id = ?", (provider_id,))
        return moved_away(r) if r else ""

    def avail(self, provider_id: str) -> Availability:
        a = self.availability.get(provider_id)
        if a is None:
            a = self.availability[provider_id] = Availability()
            r = self.db.one("SELECT * FROM provider_lists WHERE provider_id = ?", (provider_id,))
            if r is not None and (cfg := self.get_config(provider_id)) and r["setup"] == setup_of(cfg):
                a.models, a.models_at = loads(r["models_json"], []), r["fetched_at"]
        return a

    def _keep_list(self, cfg: ProviderConfig, a: Availability) -> None:
        """For the next start: providers outside are not asked for their list again without a reason."""
        a.models_at = time.time()
        with contextlib.suppress(sqlite3.Error):
            self.db.execute("INSERT INTO provider_lists(provider_id, setup, fetched_at, models_json) SELECT ?,?,?,? WHERE EXISTS (SELECT 1 FROM providers"
                            " WHERE id = ?) ON CONFLICT(provider_id) DO UPDATE SET setup = excluded.setup, fetched_at = excluded.fetched_at,"
                            " models_json = excluded.models_json", (cfg.id, setup_of(cfg), a.models_at, dumps(a.models), cfg.id))

    # -- health ------------------------------------------------------------------
    async def check_health(self, provider_id: str) -> Availability:
        a = self.avail(provider_id)
        p = self.get(provider_id)
        if p is None:
            a.healthy, a.detail = False, self.unusable.get(provider_id, "not configured")
            return a
        if not p.cfg.enabled:
            a.healthy, a.detail = False, "disabled"
            return a
        if why := self.no_connection(p.cfg):  # not the provider's fault, and nothing was asked
            a.healthy, a.detail = None, f"{why}. {NOT_SENT}"
            return a
        try:
            hs: HealthStatus = await wait_for(p.health(), timeout=15)
        except (TimeoutError, ProviderError, Exception) as exc:
            hs = HealthStatus(ok=False, detail=f"health check failed: {type(exc).__name__}")
        # Who refuses a key, asks for a pause, or has no list, is there.
        there = hs.code in (ErrorCode.AUTH, ErrorCode.RATE_LIMITED, ErrorCode.BAD_REQUEST) and NOT_SENT not in hs.detail
        a.healthy, a.detail, a.latency_ms, a.last_check = hs.ok or there, hs.detail, hs.latency_ms, time.time()
        a.refused = hs.detail[:200] if hs.code == ErrorCode.AUTH and not a.list_refused else ""
        if a.refused and NOT_SENT not in a.refused:
            a.refused += ". This was about the list of models. Some keys may answer but not list: a test shows it"
        if hs.ok and a.last_error_code == ErrorCode.AUTH.value and getattr(p, "list_needs_key", False):
            a.last_error = a.last_error_code = ""  # the list would not have come without a valid key
        if hs.models:
            found = [m for m in hs.models if m.free] if p.cfg.config.get("free_only") else hs.models
            a.models = [m.to_dict() for m in found][:MODELS_SHOWN]
            self._keep_list(p.cfg, a)
        if hs.ok:
            a.consecutive_failures = 0
            a.circuit_open_until = 0.0
        return a

    def seen(self, provider_id: str, steps: list[Any]) -> None:
        """A diagnosis has just talked to the provider: whether it can be reached is known without another request."""
        network = next((s for s in steps if s.name == "network" and s.status in ("ok", "fail")), None)
        if network is not None:
            a = self.avail(provider_id)
            a.healthy, a.detail, a.last_check = network.status == "ok", network.detail, time.time()
            if a.healthy:
                a.consecutive_failures = a.embeddings_failures = 0
                a.circuit_open_until = a.embeddings_open_until = 0.0
        for s in steps:
            if s.name in ("generation", "embedding") and s.status == "fail" and s.data.get("code"):
                self._failed(self.avail(provider_id), ErrorCode(s.data["code"]), s.detail.partition(": ")[2], s.data.get("retry_after_s"))
        if any(s.name in ("generation", "embedding") and s.status == "ok" for s in steps):  # what stood in the way is over
            a = self.avail(provider_id)
            a.list_refused = a.list_refused or bool(a.refused) or any(
                s.name == "model_discovery" and s.status == "fail" and s.data.get("code") == ErrorCode.AUTH.value for s in steps)
            a.last_error = a.last_error_code = a.refused = ""
            a.quota, a.limited_until = False, 0.0

    def checked_by_itself(self, cfg: ProviderConfig) -> bool:
        """Is this provider asked for its list of models every two minutes, without anybody having asked for that? One outside only if its
        entry says so: every such request tells its operator that this installation exists, from which address, and with which key."""
        return bool(cfg.config.get("background_checks", cfg.locality != "cloud")) and not self.no_connection(cfg)

    async def check_all(self) -> None:
        for cfg in self.list_configs(include_disabled=False):
            if self.checked_by_itself(cfg):
                await self.check_health(cfg.id)

    def start_background_health(self, interval_s: float = 120.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.check_all()
                except Exception:
                    log.exception("health loop error")
                await asyncio.sleep(interval_s)

        if self._health_task is None:
            self._health_task = asyncio.get_running_loop().create_task(loop())

    async def aclose(self) -> None:
        if self._health_task:
            self._health_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._health_task
            self._health_task = None
        for p in list(self._providers.values()):
            with contextlib.suppress(Exception):
                await p.aclose()
        self._providers.clear()

    @staticmethod
    def _failed(a: Availability, code: ErrorCode, message: str, retry_after_s: float | None = None, of: str = "chat") -> None:
        a.error_of = of
        a.last_error, a.last_error_code, a.last_error_at = in_words(code, message[:200]), code.value, time.time()
        a.quota = code == ErrorCode.POLICY and bool(_QUOTA.search(message))
        if code == ErrorCode.RATE_LIMITED:
            a.limited_until = time.time() + (retry_after_s if retry_after_s is not None else LIMITED_FOR_S)

    def record_result(self, provider_id: str, ok: bool, *, error: ProviderError | None = None, latency_ms: float = 0.0,
                      usage: dict[str, Any] | None = None, model: str = "", subject: str = "chat") -> None:
        """``model``: which one was asked, if it is certain that a real one answered. ``subject``: chat, embeddings or
        reranking. The last one keeps its own count of failures: a server that cannot do it can still answer."""
        a = self.avail(provider_id)
        if subject == "embeddings":
            self._embedded(a, None if ok else error)
        elif subject == "reranking":
            pass
        elif ok:
            a.consecutive_failures = 0
            a.circuit_open_until = a.limited_until = 0.0
            a.healthy, a.quota = True, False
            a.list_refused = a.list_refused or bool(a.refused)
            a.last_error = a.last_error_code = a.refused = ""
        elif error is not None and error.code != ErrorCode.CANCELLED:
            self._failed(a, error.code, error.message, error.retry_after_s)
            a.list_refused = a.list_refused and error.code != ErrorCode.AUTH
            if error.code not in NO_FAULT:
                a.consecutive_failures += 1
                if a.consecutive_failures >= self.circuit_threshold:
                    a.circuit_open_until = time.time() + self.circuit_cooldown_s
                    if not error.answered:  # a server that answers with an error can be reached
                        a.healthy = False
        if model and subject != "reranking" and (ok or error is not None) and (cfg := self.get_config(provider_id)):
            try:
                self.checks.note_use(cfg, model, subject, None if ok else error)
            except sqlite3.Error as exc:
                log.warning("the result of provider %s could not be noted: %s", provider_id, exc)
        if not ok and error is not None and error.code != ErrorCode.CANCELLED:
            self._note_failure(provider_id, model, subject, error)
        usage = clean_usage(usage)
        # An adapter that talks to a server counts its requests itself, when they are sent.
        p = self._providers.get(provider_id)
        self._use(provider_id, requests=0 if p is not None and p.on_request is not None else 1,
                  errors=0 if ok or (error is not None and error.code == ErrorCode.CANCELLED) else 1,
                  prompt=usage.get("prompt_tokens", 0), completion=usage.get("completion_tokens", 0), ms=int(latency_ms))

    def _note_failure(self, provider_id: str, model: str, subject: str, error: ProviderError) -> None:
        try:
            with self.db.tx() as c:
                row = c.execute("INSERT INTO provider_failures(provider_id, model, subject, code, maybe_processed, at) VALUES (?,?,?,?,?,?)",
                                (provider_id, model[:200], subject, error.code.value, int(bool(error.maybe_processed)), now())).lastrowid
                c.execute("DELETE FROM provider_failures WHERE id <= ?", ((row or 0) - KEEP_FAILURES,))
        except sqlite3.Error as exc:
            log.warning("a failure of provider %s could not be noted: %s", provider_id, exc)

    def _embedded(self, a: Availability, error: ProviderError | None) -> None:
        if error is None:
            a.embeddings_failures, a.embeddings_open_until, a.healthy = 0, 0.0, True
            if a.error_of == "embeddings":
                a.last_error = a.last_error_code = a.error_of = ""
                a.limited_until, a.quota = 0.0, False
        elif error.code != ErrorCode.CANCELLED:
            self._failed(a, error.code, error.message, error.retry_after_s, of="embeddings")
            if error.code not in NO_FAULT:
                a.embeddings_failures += 1
                if a.embeddings_failures >= self.circuit_threshold:
                    a.embeddings_open_until = time.time() + self.circuit_cooldown_s

    def _use(self, provider_id: str, *, requests: int = 0, errors: int = 0, prompt: int = 0, completion: int = 0, ms: int = 0) -> None:
        day = datetime.fromtimestamp(now(), UTC).strftime("%Y-%m-%d")
        try:
            self.db.execute(
                "INSERT INTO provider_usage(provider_id, day, requests, errors, prompt_tokens, completion_tokens,"
                " total_latency_ms) VALUES (?,?,?,?,?,?,?) ON CONFLICT(provider_id, day) DO UPDATE SET"
                " requests = requests + excluded.requests, errors = errors + excluded.errors,"
                " prompt_tokens = prompt_tokens + excluded.prompt_tokens,"
                " completion_tokens = completion_tokens + excluded.completion_tokens,"
                " total_latency_ms = total_latency_ms + excluded.total_latency_ms",
                (provider_id, day, requests, errors, prompt, completion, ms),
            )
        except sqlite3.Error as exc:  # statistics: no reason to lose the answer that they are about
            log.warning("the usage of provider %s could not be stored: %s", provider_id, exc)

    def describe(self, cfg: ProviderConfig, key_status: str, model: str = "") -> dict[str, Any]:
        """Status and capabilities of a provider for ``model`` (else its default one), with the source of every statement."""
        a, p = self.avail(cfg.id), self.get(cfg.id) if cfg.enabled else None
        model = model or cfg.default_model
        names = {m.get("id") for m in a.models}
        known = getattr(p, "_known", {})
        found = None if cfg.kind not in NETWORK_KINDS or not (known or names) else model in names or p is not None and p.listed(model) is not None
        tested = self.checks.of(cfg, model)
        status = provider_status(cfg, a, key_status, tested | self.checks.embeddings(cfg), found, model, unusable=self.unusable.get(cfg.id, ""),
                                 charged=self.stopped(cfg) if p else "", blocked=self.no_connection(cfg), undecided=costs.rule_of(cfg) == "undecided",
                                 watched=self.checked_by_itself(cfg))
        return {"status": status, "cost_rule": costs.rule_of(cfg), "costs_today": self.costs.summary(cfg.id) if cfg.locality == "cloud" else None, "tested_models": self.checks.models(cfg),
                "capability_report": capability_report(p, model, tested) if p else None}

    def usage_today(self, provider_id: str) -> dict[str, Any]:
        """Since midnight in UTC. What was counted on a day that is still to come is among it: then the clock was set back, and a limit that was used up does not begin anew."""
        r = self.db.one("SELECT COALESCE(SUM(requests), 0) AS requests, COALESCE(SUM(errors), 0) AS errors, COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,"
                        " COALESCE(SUM(completion_tokens), 0) AS completion_tokens, COALESCE(SUM(total_latency_ms), 0) AS total_latency_ms FROM provider_usage"
                        " WHERE provider_id = ? AND day >= ?", (provider_id, datetime.fromtimestamp(now(), UTC).strftime("%Y-%m-%d")))
        assert r is not None
        return dict(r)

    def usage_days(self, n: int = 30) -> list[dict[str, Any]]:
        """What was sent on each of the last days (UTC), as counted here. Tokens are those that the providers have reported; one that reports none adds none."""
        since = datetime.fromtimestamp(now() - (n - 1) * 86400, UTC).strftime("%Y-%m-%d")
        return [dict(r) for r in self.db.query(
            "SELECT provider_id, day, requests, errors, prompt_tokens, completion_tokens, total_latency_ms FROM provider_usage WHERE day >= ?"
            " ORDER BY day DESC, provider_id", (since,))]

    def failures(self, limit: int = 50) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.query("SELECT provider_id, model, subject, code, maybe_processed, at FROM provider_failures ORDER BY id DESC LIMIT ?", (limit,))]

    def known_limits(self, cfg: ProviderConfig) -> list[dict[str, Any]]:
        """Every limit that is known, and who says so: ``provider`` (its own words, with the time) or ``you`` (set in the entry; counted here).

        An empty list means that nothing is known, not that there is no limit."""
        a, used = self.avail(cfg.id), self.usage_today(cfg.id)
        out: list[dict[str, Any]] = []
        for what, v in limits.still_true(a.limits).items():
            out.append({"source": "provider", "what": v.get("what", what), "model": v.get("model") or None, "limit": v["limit"], "remaining": v["remaining"], "resets_at": v["resets_at"], "seen_at": v["seen_at"]})
        if k := limits.key_still_true(a.key_limits):
            out.append({"source": "provider", "what": "usd", "limit": k["limit"], "remaining": k["limit_remaining"], "per": k["limit_reset"],
                        "used_today": k["usage_daily"], "used_month": k["usage_monthly"], "seen_at": k["seen_at"]})
        if n := cfg.config.get("daily_request_limit"):
            out.append({"source": "you", "what": "requests", "limit": int(n), "remaining": max(int(n) - used["requests"], 0), "per": "daily"})
        spent = self.costs.spent(cfg) if any(cfg.config.get(k) is not None for k in ("daily_budget_usd", "monthly_budget_usd")) else {}
        for key, per in (("daily_budget_usd", "daily"), ("monthly_budget_usd", "monthly")):
            if (most := cfg.config.get(key)) is not None:
                out.append({"source": "you", "what": "usd", "limit": float(most), "remaining": max(float(most) - spent[per], 0.0), "per": per})
        return out

    def can_ask_limits(self, cfg: ProviderConfig) -> bool:
        p = self.get(cfg.id) if cfg.enabled else None
        return bool(getattr(p, "_is_openrouter", False)) and not self.no_connection(cfg)

    async def ask_limits(self, provider_id: str) -> dict[str, Any]:
        """Ask the provider about the limits of its key. Nothing but the key is sent; only on request of a person."""
        cfg, p = self.get_config(provider_id), self.get(provider_id)
        if cfg is None or p is None or not cfg.enabled:
            raise ProviderError(ErrorCode.BAD_REQUEST, "this provider is not switched on", provider_id=provider_id)
        if why := self.no_connection(cfg):
            raise ProviderError(ErrorCode.POLICY, why, provider_id=provider_id, retryable=False)
        ask = getattr(p, "limits_of_key", None)
        if ask is None:
            raise ProviderError(ErrorCode.BAD_REQUEST, "no way is known to ask this provider for the limits of a key", provider_id=provider_id)
        self.avail(provider_id).key_limits = found = await ask()
        return dict(found)

    # -- routing -------------------------------------------------------------------
    def eligibility(self, cfg: ProviderConfig, classification: str, policy: RoutingPolicy, model: str = "") -> str | None:
        """Return None if eligible, else a human-readable reason."""
        if not cfg.enabled:
            return "provider is disabled"
        if not privacy.provider_allows(cfg.approved_classifications, cfg.locality, classification):
            return f"provider is not approved for {classification} data"
        if policy.local_only and cfg.locality != "local":
            return "local-only routing requested"
        p = self.get(cfg.id)
        if p is None:
            return f"its settings cannot be used: {self.unusable.get(cfg.id, 'unknown reason')}"
        if cfg.locality == "cloud" and cfg.kind in NETWORK_KINDS and not (model or cfg.default_model):
            return "no model is chosen for it"  # the provider would choose one, at its price
        if why := self.no_connection(cfg):
            return why
        if costs.rule_of(cfg) == "undecided":
            return costs.UNDECIDED
        if why := self.stopped(cfg):
            return f"it is stopped: {why}"
        if NOT_SENT in self.avail(cfg.id).refused:  # there is no key. A key that may not list models can still answer
            return self.avail(cfg.id).refused
        for need in policy.require:
            if why := p.lacks(need, model or cfg.default_model):
                return why
        daily = cfg.config.get("daily_request_limit")
        if daily and self.usage_today(cfg.id)["requests"] >= int(daily):
            return "daily request limit reached"
        a = self.avail(cfg.id)
        if a.circuit_open_until > time.time():
            return "temporarily unavailable after repeated failures"
        return None

    def route(self, classification: str, policy: RoutingPolicy) -> list[Candidate]:
        """Ordered list of eligible candidates. Raises RoutingError if none.

        Fallback candidates come ONLY from ``policy.fallbacks``; each is checked
        against the data classification independently.
        """
        privacy.validate_classification(classification)
        reasons: dict[str, str] = {}
        candidates: list[Candidate] = []
        ordered: list[tuple[str, str]] = []
        if policy.provider_id:
            ordered.append((policy.provider_id, "selected"))
            ordered += [(f, "fallback") for f in policy.fallbacks if f != policy.provider_id]
        elif policy.allow_auto:
            for cfg in self.list_configs(include_disabled=False):
                ordered.append((cfg.id, "auto"))
        else:
            ordered += [(f, "fallback") for f in policy.fallbacks]
        seen: set[str] = set()
        chosen = self.get_config(policy.provider_id) if policy.provider_id else None
        only_free = _wants_free(policy, chosen)
        for pid, why in ordered:
            if pid in seen:
                continue
            seen.add(pid)
            cfg = self.get_config(pid)
            if cfg is None:
                reasons[pid] = "not configured"
                continue
            model = (policy.model if why == "selected" and policy.model else None) or cfg.default_model
            reason = self.eligibility(cfg, classification, policy, model) or (_dearer(cfg) if why == "fallback" and only_free else None)
            if reason:
                reasons[pid] = reason
                continue
            p = self.get(pid)
            assert p is not None
            candidates.append(Candidate(p, model, why, dict(reasons), only_free=why == "fallback" and only_free))
        if not candidates:
            raise RoutingError(
                f"no approved provider is available for {classification} data", reasons
            )
        return candidates

    def explain(self, classification: str, policy: RoutingPolicy) -> list[dict[str, Any]]:
        """What ``route`` would do now, for every provider: whether it would be asked, in which place, and if not, why.

        It uses the same checks and sends nothing. The answer holds for this moment: directly before a request the checks are made again."""
        try:
            order = {c.provider.id: i for i, c in enumerate(self.route(classification, policy))}
        except RoutingError:
            order = {}
        chosen = self.get_config(policy.provider_id) if policy.provider_id else None
        only_free = _wants_free(policy, chosen)
        out = []
        for cfg in self.list_configs():
            role = "first" if cfg.id == policy.provider_id else "fallback" if cfg.id in policy.fallbacks else "none"
            model = (policy.model if role == "first" and policy.model else None) or cfg.default_model
            reason = self.eligibility(cfg, classification, policy, model) or (_dearer(cfg) if role != "first" and only_free else None)
            p, a = self.get(cfg.id) if cfg.enabled else None, self.avail(cfg.id)
            out.append({"provider_id": cfg.id, "display_name": cfg.display_name, "locality": cfg.locality, "role": role, "place": order.get(cfg.id),
                        "reason": reason, "model": model, "healthy": a.healthy, "limited_for_s": round(max(a.limited_until - time.time(), 0)) or None,
                        "window": p.context_window(model) if p else None,
                        "window_source": p.window_source(model) if p else "assumed",
                        "cost_rule": costs.rule_of(cfg), "approved_classifications": cfg.approved_classifications,
                        "limits": self.known_limits(cfg), "used_today": {k: v for k, v in self.usage_today(cfg.id).items() if k not in ("provider_id", "day")}})
        places = {"first": 0, "fallback": 1, "none": 2}
        return sorted(out, key=lambda x: (places[x["role"]], policy.fallbacks.index(x["provider_id"]) if x["role"] == "fallback" else 0))

    def approved(self, cand: Candidate, classification: str, *, local_only: bool = False, also: Callable[[], None] | None = None) -> contextlib.AbstractContextManager[None]:
        """Around everything that sends text to a chosen provider: asks ``recheck`` now, and again when each request leaves. ``also``: asked at the
        same moments, and raises if the text itself may not be used any more."""
        self.recheck(cand, classification, local_only=local_only)
        if also is not None:
            also()
        asked = cand.provider

        def check() -> None:
            if also is not None:
                also()
            self.recheck(cand, classification, local_only=local_only)
            if cand.provider is not asked:
                raise Withdrawn(ErrorCode.POLICY, f"its settings were changed meanwhile. {NOT_SENT}", provider_id=asked.id, retryable=False)

        return last_check(check)

    def recheck(self, cand: Candidate, classification: str, *, local_only: bool = False) -> None:
        """Directly before text leaves: may it still go there? Minutes can have passed since the provider was chosen.

        If its settings were changed meanwhile, the candidate gets the adapter with the present ones."""
        cfg = self.get_config(cand.provider.id)
        if cfg is None or not cfg.enabled:
            why = "it was switched off meanwhile"
        elif not privacy.provider_allows(cfg.approved_classifications, cfg.locality, classification):
            why = f"it is no longer approved for {classification} data"
        elif local_only and cfg.locality != "local":
            why = "it is no longer on this computer, and only that was allowed"
        elif cand.only_free and (dear := _dearer(cfg)):
            why = f"its settings were changed: {dear}"
        elif (now_ := self.get(cfg.id)) is None:
            why = f"its settings cannot be used: {self.unusable.get(cfg.id, 'unknown reason')}"
        else:
            cand.provider = now_
            return
        raise Withdrawn(ErrorCode.POLICY, f"{why}. {NOT_SENT}", provider_id=cand.provider.id, retryable=False)

    @contextlib.asynccontextmanager
    async def slot(self, provider_id: str, timeout_s: float = 60.0,
                   cancel: asyncio.Event | None = None) -> AsyncIterator[None]:
        sem = self._semaphores.get(provider_id)
        if sem is None:
            self.get(provider_id)
            sem = self._semaphores.setdefault(provider_id, asyncio.Semaphore(2))
        try:
            acquire = wait_for(sem.acquire(), timeout=timeout_s)
            await (or_cancelled(acquire, cancel) if cancel is not None else acquire)
        except TimeoutError as exc:
            raise ProviderError(ErrorCode.CAPACITY, "provider concurrency limit reached",
                                provider_id=provider_id) from exc
        try:
            yield
        finally:
            sem.release()

    async def complete(self, candidate: Candidate, req: ChatRequest, cancel: asyncio.Event | None = None,
                       on_delta: Callable[[str], None] | None = None, info: dict[str, Any] | None = None,
                       local_only: bool = False, also: Callable[[], None] | None = None) -> tuple[str, dict[str, Any]]:
        """Non-streaming helper built on stream_chat (used by orchestration and agents).

        ``info``, if given, receives ``finish_reason`` ("length": the answer was cut off)."""
        cancel = cancel or asyncio.Event()
        parts: list[str] = []
        usage: dict[str, Any] = {}
        t0 = time.monotonic()
        req.model = req.model or candidate.model
        try:
            async with self.slot(candidate.provider.id, cancel=cancel):
                with self.approved(candidate, req.classification, local_only=local_only, also=also):
                    async for ev in stream_until_cancelled(candidate.provider.stream_chat(req, cancel), cancel):
                        if ev.type == "delta":
                            parts.append(ev.text)
                            if on_delta:
                                on_delta(ev.text)
                        elif ev.type == "usage" and ev.usage:
                            usage = ev.usage
                        elif ev.type == "done" and info is not None:
                            info["finish_reason"] = ev.finish_reason or ""
                            if ev.model and not same_model(req.model, ev.model):
                                info["served_model"] = str(ev.model)[:200]  # as the provider says; an alias looks the same as another model
        except (Withdrawn, CostLimit):
            raise  # says nothing about the provider
        except ProviderError as exc:
            self.record_result(candidate.provider.id, False, error=exc, latency_ms=(time.monotonic() - t0) * 1000, model=req.model)
            raise
        self.record_result(candidate.provider.id, True, latency_ms=(time.monotonic() - t0) * 1000, usage=usage,
                           model=req.model if "".join(parts).strip() else "")
        return "".join(parts), usage


async def collect(stream: AsyncIterator[StreamEvent]) -> str:
    out = []
    async for ev in stream:
        if ev.type == "delta":
            out.append(ev.text)
    return "".join(out)
