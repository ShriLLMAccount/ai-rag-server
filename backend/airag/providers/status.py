"""What is known about a provider, and how it is known.

Three sources are kept apart everywhere: what the operator or the server *says* (configured, reported), what this application
can do at all (adapter), and what was *tried* and worked or did not. Only the last one is called verified, and nothing that a
simulated provider produces ever is.
"""

from __future__ import annotations

import hashlib
import time
from typing import TYPE_CHECKING, Any

from ..db.database import Database, dumps, now
from .base import Capabilities, ErrorCode, Provider, ProviderConfig, ProviderError
from .costs import account_of

if TYPE_CHECKING:
    from .registry import Availability

SUBJECTS = ("connection", "authentication", "discovery", "chat", "streaming", "usage_reporting", "embeddings",
            "structured_output", "tools", "vision", "cancellation")
OF_THE_SERVER = ("connection", "authentication", "discovery")  # these do not depend on a model
NOTE_AGAIN_S = 600.0  # a success in daily use is written down at most this often


_MATTERS = ("preset", "api_key_ref", "extra_headers", "trust_env_proxy", "free_only", "capabilities", "stream_usage", "native_tags", "native_tools",
            "num_ctx", "embedding_dimensions", "embedding_task_type")
# Not among them: ``may_cost``, budgets, prices, ``keyless`` and ``background_checks`` decide whether something is sent, not what comes back.


def setup_of(cfg: ProviderConfig, model: str = "") -> str:
    """Fingerprint of everything a result depends on. Contains the reference to a credential, never the credential."""
    c, of_model = cfg.config, {k: v for k, v in cfg.model_settings(model).items() if k not in ("id", "name", "context_length")} if model else {}
    if model and cfg.kind == "ollama":  # there the length is part of the request; elsewhere it only limits what is written into one
        of_model["window"] = cfg.model_settings(model).get("context_length") or Capabilities().max_context
    parts = [cfg.kind, cfg.base_url, cfg.locality, *(c.get(k) for k in _MATTERS), of_model]
    return hashlib.sha256(dumps(parts).encode()).hexdigest()[:32]


def _all_of(cfg: ProviderConfig) -> str:
    """How RC8 marked the entry that had reported a cost."""
    return hashlib.sha256(dumps([cfg.kind, cfg.base_url, cfg.config]).encode()).hexdigest()[:32]


class ProviderChecks:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._noted: dict[tuple[str, str, str, str, str], float] = {}

    def note(self, cfg: ProviderConfig, subject: str, outcome: str, *, model: str = "", detail: str = "", origin: str = "test") -> None:
        if subject in OF_THE_SERVER:
            model = ""
        setup = setup_of(cfg, model)
        key = (cfg.id, model, subject, outcome, setup)
        if origin == "use":
            if time.monotonic() - self._noted.get(key, -NOTE_AGAIN_S) < NOTE_AGAIN_S:
                return
            for k in [k for k in self._noted if k[:3] == key[:3]]:
                del self._noted[k]
            self._noted[key] = time.monotonic()
        else:
            self._noted.clear()
        self.db.execute(
            "INSERT INTO provider_checks(provider_id, model, subject, outcome, detail, origin, setup, checked_at)"
            " SELECT ?,?,?,?,?,?,?,? WHERE EXISTS (SELECT 1 FROM providers WHERE id = ?)"
            " ON CONFLICT(provider_id, model, subject) DO UPDATE SET outcome=excluded.outcome, detail=excluded.detail,"
            " origin=excluded.origin, setup=excluded.setup, checked_at=excluded.checked_at",
            (cfg.id, model[:200], subject, outcome, detail[:300], origin, setup, now(), cfg.id))

    def note_use(self, cfg: ProviderConfig, model: str, subject: str, error: ProviderError | None) -> None:
        """A request of the application went well or failed. A failure says something about the provider only sometimes: a busy
        or unreachable server has not lost an ability."""
        if cfg.kind in ("simulated", "batch_export"):
            return
        if error is None:
            for s in ("connection", "authentication", subject):
                self.note(cfg, s, "ok", model=model, origin="use")
        elif error.code == ErrorCode.AUTH:
            self.note(cfg, "authentication", "failed", detail=error.message, origin="use")

    def note_charge(self, cfg: ProviderConfig, why: str) -> None:
        """A provider that may only be used for free has reported a cost. Holds until its owner confirms to have looked at the account, or enters another one."""
        self.db.execute(
            "INSERT INTO provider_checks(provider_id, model, subject, outcome, detail, origin, setup, checked_at)"
            " SELECT ?,'','charged','failed',?,'use',?,? WHERE EXISTS (SELECT 1 FROM providers WHERE id = ?)"
            " ON CONFLICT(provider_id, model, subject) DO UPDATE SET detail=excluded.detail, setup=excluded.setup, checked_at=excluded.checked_at",
            (cfg.id, why[:300], account_of(cfg), now(), cfg.id))

    def charged(self, cfg: ProviderConfig) -> str:
        r = self.db.one("SELECT detail, setup FROM provider_checks WHERE provider_id = ? AND subject = 'charged'", (cfg.id,))
        return str(r["detail"]) if r and cfg.config.get("free_only") and r["setup"] in (account_of(cfg), _all_of(cfg)) else ""

    def forgive(self, provider_id: str) -> None:
        self.db.execute("DELETE FROM provider_checks WHERE provider_id = ? AND subject = 'charged'", (provider_id,))

    def of(self, cfg: ProviderConfig, model: str = "") -> dict[str, dict[str, Any]]:
        """Valid results by subject, for the server and for ``model``."""
        out: dict[str, dict[str, Any]] = {}
        for r in self.db.query("SELECT * FROM provider_checks WHERE provider_id = ? AND model IN ('', ?)", (cfg.id, model)):
            if r["setup"] == setup_of(cfg, r["model"]):
                out[r["subject"]] = {k: r[k] for k in ("outcome", "detail", "origin", "checked_at")}
        return out

    def embeddings(self, cfg: ProviderConfig) -> dict[str, dict[str, Any]]:
        """The newest valid result of any model: embeddings nearly always come from another model than answers do."""
        for r in self.db.query("SELECT * FROM provider_checks WHERE provider_id = ? AND subject = 'embeddings'"
                               " ORDER BY outcome = 'ok' DESC, checked_at DESC", (cfg.id,)):
            if r["setup"] == setup_of(cfg, r["model"]):
                return {"embeddings": {k: r[k] for k in ("outcome", "detail", "origin", "checked_at", "model")}}
        return {}

    def models(self, cfg: ProviderConfig) -> dict[str, dict[str, str]]:
        """``{model: {subject: outcome}}`` of everything that was tried."""
        out: dict[str, dict[str, str]] = {}
        for r in self.db.query("SELECT * FROM provider_checks WHERE provider_id = ? AND model <> '' ORDER BY model", (cfg.id,)):
            if r["setup"] == setup_of(cfg, r["model"]):
                out.setdefault(r["model"], {})[r["subject"]] = r["outcome"]
        return out


# --- capabilities ----------------------------------------------------------------------------------------------------
_NO_BATCH = "answers come over the connection; to run a job in a notebook by hand, add a provider of kind batch_export"
_NO_JSON = ("the application never asks for free-form JSON; where it needs a form (strict grounding) it sends a schema or describes"
            " the form in words")


def capability_report(provider: Provider, model: str, tested: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per capability ``{supported, source, detail}`` for one model.

    ``supported`` is True, False or None (not known: test it). ``source`` says how it is known: tested | reported (by the
    server) | configured (by the operator) | adapter (the application's own part works like this) | default | not_implemented |
    unknown. A successful test outweighs every statement, and so does a failed one."""
    caps, cfg = provider.capabilities(), provider.cfg
    known = provider.listed(model)
    reported: dict[str, Any] = known.capabilities if known else {}
    manual, simulated = cfg.kind == "batch_export", cfg.kind == "simulated"
    out: dict[str, dict[str, Any]] = {}

    def put(name: str, supported: bool | None, source: str, detail: str = "", **more: Any) -> None:
        out[name] = {"supported": supported, "source": source, **({"detail": detail} if detail else {}), **more}

    def of_adapter(name: str) -> tuple[bool, str]:
        return bool(getattr(caps, name)), caps.sources.get(name, "adapter")

    put("chat", True, "adapter", "answers arrive when you import the result file" if manual else "")
    put("streaming", *of_adapter("streaming"), "" if caps.streaming else "the answer arrives as a whole when it is imported")
    put("model_discovery", caps.model_discovery, "adapter", "" if caps.model_discovery else "list the models in the settings of the provider")
    put("cancellation", *of_adapter("cancellation"), "cancel the job; nothing runs until you carry the file" if manual else
        "the connection is closed; whether the provider then stops computing or charging is its own matter")
    put("usage_reporting", *of_adapter("usage_reporting"), "" if caps.usage_reporting else "token counts are estimated")
    if type(provider).embed is Provider.embed:
        put("embeddings", False, "not_implemented", "choose another provider for embeddings, or keyword search, which needs none")
    elif caps.sources.get("embeddings") == "configured":
        put("embeddings", caps.embeddings, "configured")
    elif "embeddings" in reported:
        put("embeddings", bool(reported["embeddings"]), "reported")
    else:
        put("embeddings", None, "unknown", "test it with the name of an embedding model")
    if not caps.structured_output:
        put("structured_output", False, caps.sources.get("structured_output", "not_implemented"), "the form is described in words instead")
    elif model in provider.schema_refused:
        put("structured_output", False, "tested", "the server refused it; the form is described in words instead")
    else:
        said = reported.get("server_reports_structured_output")
        put("structured_output", said, "reported" if said is not None else "unknown",
            "it is asked for where a form is needed; if the server refuses, the form is described in words")
    put("json_mode", False, "not_implemented", _NO_JSON)
    if not provider.TOOL_REQUESTS:
        put("tools", False, "not_implemented", "the coding agent describes its functions in the text, which works with every model")
    elif model in provider.tools_refused:
        put("tools", False, "tested", "the server refused them; the coding agent describes its functions in the text")
    else:
        put("tools", None, "unknown", ("switched on" if provider.accepts_tools(model) else "switched off (native_tools)")
            + "; without them the coding agent describes its functions in the text", server_reports=reported.get("server_reports_tools"),
            enabled=provider.accepts_tools(model))
    vision = provider.model_vision(model)
    of_model = cfg.model_settings(model)
    put("vision", vision, "configured" if "vision" in of_model or "vision" in (of_model.get("capabilities") or {}) else
        "reported" if "vision" in reported else caps.sources.get("vision", "adapter" if simulated else "default"),
        "" if vision else "images are not sent to it; set vision = true for the model if it accepts them")
    window = provider.context_window(model) if model else caps.max_context
    put("max_context", True, "configured" if of_model.get("context_length") else "reported" if known and known.context_length
        else caps.sources.get("max_context", "default"), value=window)
    limit = of_model.get("max_output_tokens") or (known.max_output_tokens if known else None)
    put("max_output", True, "configured" if of_model.get("max_output_tokens") else "reported" if limit else "unknown", value=limit)
    put("batch", manual, "adapter", "" if manual else _NO_BATCH)
    listed = None if not caps.model_discovery or simulated or getattr(provider, "_known_at", None) is None else known is not None
    put("model_available", listed, "reported" if listed is not None else "unknown",
        "the server's present list does not contain it" if listed is False else "")

    for name, subject in (("chat", "chat"), ("streaming", "streaming"), ("embeddings", "embeddings"), ("structured_output", "structured_output"),
                          ("tools", "tools"), ("vision", "vision"), ("usage_reporting", "usage_reporting"), ("cancellation", "cancellation"),
                          ("model_discovery", "discovery")):
        if (t := tested.get(subject)) and t["outcome"] != "unclear":
            out[name] |= {"supported": t["outcome"] == "ok", "source": "tested", "checked_at": t["checked_at"]}
            if t["detail"]:
                out[name]["detail"] = t["detail"]
    if simulated:
        for c in out.values():
            c["detail"] = "simulated: no model is involved"
    return out


# --- status ----------------------------------------------------------------------------------------------------------
STATES = {
    "disabled": "Disabled", "simulated": "Simulated", "no_credential": "Credential missing", "manual": "Carried by hand",
    "unknown": "Not checked yet", "offline": "Offline", "auth_failed": "Authentication failed", "rate_limited": "Rate limited",
    "blocked": "Not connected", "undecided": "Decide about costs", "quota": "Quota or payment problem", "charged": "Stopped: it reported a cost", "unusable": "Settings cannot be used", "reachable": "Reachable, answers not verified", "verified": "Generation verified"}


def provider_status(cfg: ProviderConfig, a: Availability, key_status: str, tested: dict[str, dict[str, Any]],
                    model_known: bool | None, model: str, *, unusable: str = "", charged: str = "", blocked: str = "", undecided: bool = False, watched: bool = True) -> dict[str, Any]:
    """One state for the head line, and every level by itself. ``state`` of a level: yes | no | unknown | none (does not apply)."""
    def level(subject: str, *, applies: bool = True) -> dict[str, Any]:
        t = tested.get(subject)
        if not applies:
            return {"state": "none"}
        if t is None:
            return {"state": "unknown"}
        return {"state": {"ok": "yes", "failed": "no"}.get(t["outcome"], "unknown"), "checked_at": t["checked_at"], "origin": t["origin"],
                "detail": t["detail"], **({"model": t["model"]} if "model" in t else {})}

    network = cfg.kind not in ("simulated", "batch_export")
    levels = {
        "configured": {"state": "no" if key_status in ("missing", "invalid") else "yes"},
        "reachable": {"state": "none"} if not network else {
            "state": {True: "yes", False: "no", None: "unknown"}[a.healthy], "checked_at": a.last_check or None, "detail": "" if a.healthy else a.detail},
        "authenticated": level("authentication", applies=network and cfg.kind != "worker_pool" and key_status != "none"),
        "model_found": {"state": "none"} if not network or not model else {"state": {True: "yes", False: "no", None: "unknown"}[model_known]},
        "generation": level("chat", applies=network),
        "embeddings": level("embeddings", applies=network and cfg.kind != "worker_pool"),
    }
    limited = max(a.limited_until - time.time(), 0.0)
    code = a.last_error_code
    if a.refused or code == ErrorCode.AUTH.value:
        levels["authenticated"] = {"state": "no", "detail": a.refused or a.last_error}
    if unusable:
        state = "unusable"
    elif not cfg.enabled:
        state = "disabled"
    elif cfg.kind == "simulated":
        state = "simulated"
    elif levels["configured"]["state"] == "no":
        state = "no_credential"
    elif cfg.kind == "batch_export":
        state = "manual"
    elif blocked:
        state = "blocked"
    elif undecided:
        state = "undecided"
    elif charged:
        state = "charged"
    elif levels["authenticated"]["state"] == "no":
        state = "auth_failed"
    elif limited:
        state = "rate_limited"
    elif code == ErrorCode.POLICY.value and a.quota:
        state = "quota"
    elif a.healthy is False or a.circuit_open_until > time.time():
        state = "offline"
    elif levels["generation"]["state"] == "yes":
        state = "verified" if a.healthy else "unknown"
    else:
        state = "reachable" if a.healthy else "unknown"
    return {"state": state, "label": STATES[state], "model": model, "levels": levels, "last_error": unusable or blocked or charged or a.refused or a.last_error, "watched": watched,
            "last_error_at": a.last_error_at or None, "retry_in_s": round(limited) or None}
