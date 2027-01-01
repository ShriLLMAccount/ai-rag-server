"""Questions to a search service, each approved by a person, and the excerpts that a person has chosen for a model.

Rules that hold here and not only in the browser:

* off by default: an administrator sets up a service, and the owner switches research on for one conversation;
* only for ``public`` data: the conversation, its project, and everything that earlier answers were based on;
* a question leaves only with the token of the preview that showed it, word for word, and only once;
* the server connects to the address of the service and to nothing else. No page is opened, no redirect is followed, no other service is asked instead;
* results are text of strangers. They are stored with the conversation, never in the index or the memory of a project.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import secrets
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from .. import __version__
from ..config import ConfigError, is_valid_secret_ref, resolve_secret
from ..core import netpolicy
from ..core.connections import Connections
from ..core.redaction import contains_secret, redact
from ..db import Database, dumps, loads, new_id, now
from ..providers.base import NOT_SENT
from ..providers.http_common import json_error_body, load_json, parse_retry_after
from .engines import ENGINES, MAX_RESULTS, MAX_TEXT, MAX_TITLE, Engine, Outgoing, plain, web_address

log = logging.getLogger(__name__)

MAX_QUERY = 400
APPROVAL_S = 900.0       # a question that was shown is sent within this time, or shown again
MAX_ANSWER = 1_000_000
MAX_EXCERPTS = 8        # for one question to a model
MAX_ENTERED = 6000      # characters of an excerpt that a person enters
DAILY = 30
CONFIG = {"api_key_ref", "daily_limit", "timeout_s", "contact", "cannot_charge"}

_PERSONAL = [(re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "an e-mail address"), (re.compile(r"(?<!\w)\+?\d[\d ()/-]{7,}\d(?!\w)"), "something like a telephone number"),
             (re.compile(r"(?<![\w.])(?:10|127|169\.254|172\.(?:1[6-9]|2\d|3[01])|192\.168)(?:\.\d{1,3}){2,3}(?![\w.])"), "an address of your own network"),
             (re.compile(r"(?:/home/|/Users/|[A-Z]:\\)\w+"), "a path of a computer")]


class ResearchError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


def validate(kind: str, base_url: str, config: dict[str, Any]) -> dict[str, Any]:
    """The settings of a service, checked. Raises ``ResearchError``."""
    engine = ENGINES.get(kind)
    if engine is None:
        raise ResearchError(f"kind must be one of {', '.join(ENGINES)}")
    if unknown := set(config) - CONFIG:
        raise ResearchError(f"unknown settings: {sorted(unknown)}")
    try:
        u = urlsplit(base_url)
        port = u.port
    except ValueError as exc:
        raise ResearchError(f"the address cannot be read: {exc}") from exc
    ip = netpolicy.parse_host_literal(u.hostname or "")
    if u.scheme != "https" or not u.hostname or u.query or u.fragment or "@" in u.netloc or port == 0:
        raise ResearchError("the address must begin with https:// and contain no name, password or question mark")
    if ip is not None or "." not in u.hostname or u.hostname.endswith((".local", ".internal", ".lan", ".home.arpa")):
        raise ResearchError("the address must be the name of a public service")
    ref = str(config.get("api_key_ref") or "")
    if ref and not is_valid_secret_ref(ref):
        raise ResearchError("the key is given as env:NAME_OF_THE_VARIABLE, never as the key itself")
    if engine.needs_key and not ref:
        raise ResearchError("this service needs a key: enter the name of its variable as env:NAME")
    limit, timeout = config.get("daily_limit", DAILY), config.get("timeout_s", 15)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ResearchError("daily_limit must be a whole number from 1 to 1000")
    if isinstance(timeout, bool) or not isinstance(timeout, int | float) or not 1 <= timeout <= 60:
        raise ResearchError("timeout_s must be a number from 1 to 60")
    contact = str(config.get("contact") or "").strip()
    if len(contact) > 200 or not contact.isascii() or not contact.isprintable() or contains_secret(contact):
        raise ResearchError("the contact must be a short text without special characters")
    return {"api_key_ref": ref, "daily_limit": limit, "timeout_s": timeout, "contact": contact, "cannot_charge": config.get("cannot_charge") is True}


class Research:
    def __init__(self, db: Database, connections: Connections, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.db, self.connections, self.transport = db, connections, transport
        self.pause_until: dict[str, float] = {}  # a service asked to wait
        self._shown: dict[str, tuple[str, float]] = {}  # approvals that were not used yet: what was shown, and until when it may be sent
        self._one: dict[str, asyncio.Lock] = {}  # one question at a time for each service, as Wikimedia asks for

    # -- services ----------------------------------------------------------------------------------------------------------
    def service(self, service_id: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM research_services WHERE id = ?", (service_id,))
        return {**{k: r[k] for k in ("id", "kind", "display_name", "base_url", "updated_at")}, "enabled": bool(r["enabled"]), "config": loads(r["config_json"], {})} if r else None

    def services(self) -> list[dict[str, Any]]:
        out = []
        for r in self.db.query("SELECT id FROM research_services ORDER BY display_name, id"):
            s = self.service(r["id"])
            assert s is not None
            out.append({**s, "used_today": self.used_today(s["id"]), "why_not": self.unusable(s), "host": urlsplit(s["base_url"]).hostname,
                        "label": ENGINES[s["kind"]].label if s["kind"] in ENGINES else s["kind"]})
        return out

    def save(self, service_id: str, kind: str, display_name: str, base_url: str, config: dict[str, Any], enabled: bool) -> dict[str, Any]:
        config = validate(kind, base_url, config)
        t = now()
        self.db.execute("INSERT INTO research_services(id, kind, display_name, base_url, config_json, enabled, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)"
                        " ON CONFLICT(id) DO UPDATE SET kind=excluded.kind, display_name=excluded.display_name, base_url=excluded.base_url,"
                        " config_json=excluded.config_json, enabled=excluded.enabled, updated_at=excluded.updated_at",
                        (service_id, kind, display_name, base_url, dumps(config), int(enabled), t, t))
        self.pause_until.pop(service_id, None)
        s = self.service(service_id)
        assert s is not None
        return s

    def delete(self, service_id: str) -> bool:
        return self.db.execute("DELETE FROM research_services WHERE id = ?", (service_id,)).rowcount > 0

    def used_today(self, service_id: str) -> int:
        """Since midnight in UTC, and on days that are still to come: then the clock was set back, and the limit does not begin anew."""
        return int(self.db.scalar("SELECT SUM(requests) FROM research_usage WHERE service_id = ? AND day >= ?", (service_id, _today())) or 0)

    def unusable(self, s: dict[str, Any]) -> str:
        """Why this service is not asked at present, whoever wants it. '' if nothing is in the way."""
        c, engine = s["config"], ENGINES.get(s["kind"])
        if engine is None:
            return "this version does not know this kind of service"
        if not s["enabled"]:
            return "it is switched off"
        if why := self.connections.blocks("cloud"):
            return why
        if engine.needs_key:
            if not c.get("cannot_charge"):
                return ("nobody has confirmed yet that this account cannot be charged. An administrator does that under Admin, Providers, after a look at the plan of the"
                        " account. AIRAG cannot see it")
            if not _key(c):
                return f"the server has no value for {str(c.get('api_key_ref')).removeprefix('env:')}"
        if self.used_today(s["id"]) >= c["daily_limit"]:
            return f"the limit of {c['daily_limit']} questions a day is reached. It begins again at 00:00 UTC"
        if (left := self.pause_until.get(s["id"], 0) - time.monotonic()) > 0:
            return f"it asked to wait {round(left) or 1} more seconds"
        return ""

    # -- one conversation --------------------------------------------------------------------------------------------------
    @staticmethod
    def closed(conv: dict[str, Any], classification: str) -> str:
        """Why nothing of this conversation may become a question to a search service. '' if a person may approve one."""
        if classification != "public":
            return f"this conversation holds {classification.replace('_', ' ')} data: its own class, that of its project, or of what earlier answers were based on. Only public ones can use a search service"
        if conv["settings"].get("local_only"):
            return "this conversation is limited to this computer"
        if conv["settings"].get("web_research") is not True:
            return "it is switched off for this conversation"
        return ""

    def _plan(self, conv: dict[str, Any], classification: str, service_id: str, query: str, n: int) -> tuple[dict[str, Any], Engine, Outgoing, str]:
        """All checks, and what would leave. Nothing is sent here."""
        if why := self.closed(conv, classification):
            raise ResearchError(f"no search: {why}", 409)
        s = self.service(service_id)
        if s is None:
            raise ResearchError("there is no such search service", 404)
        if why := self.unusable(s):
            raise ResearchError(f"{s['display_name']} is not asked: {why}", 409)
        query = query.strip()
        if not query or len(query) > MAX_QUERY or not query.replace("\n", " ").isprintable():
            raise ResearchError(f"a question for a search service has 1 to {MAX_QUERY} characters")
        query = " ".join(query.split())
        if contains_secret(query):
            raise ResearchError("this looks as if it contained a key or a password, so it is not sent", 409)
        engine = ENGINES[s["kind"]]
        out = engine.outgoing(s["base_url"], query, max(1, min(n, MAX_RESULTS)))
        same = hashlib.sha256(json.dumps([conv["id"], s["id"], s["updated_at"], out.to_dict()], sort_keys=True).encode()).hexdigest()
        return s, engine, out, same

    def preview(self, conv: dict[str, Any], classification: str, service_id: str, query: str, n: int = 5) -> dict[str, Any]:
        """Exactly what would be sent, for a person to read. Its ``token`` is needed to send it, and sends it once."""
        s, _, out, same = self._plan(conv, classification, service_id, query, n)
        token = secrets.token_urlsafe(24)
        self._shown[token] = (same, time.monotonic() + APPROVAL_S)
        while len(self._shown) > 1000:
            self._shown.pop(next(iter(self._shown)))
        text = " ".join(query.split())
        return {"service": {k: s[k] for k in ("id", "display_name", "kind")}, "query": text, "outgoing": out.to_dict(), "headers": self._headers(s, shown=True), "token": token,
                "left_today": s["config"]["daily_limit"] - self.used_today(s["id"]), "notices": [f"The question contains {what}." for rx, what in _PERSONAL if rx.search(text)]}

    @staticmethod
    def _headers(s: dict[str, Any], *, shown: bool = False) -> dict[str, str]:
        c = s["config"]
        out = {"User-Agent": f"AIRAG/{__version__} (self-hosted, one person asks at a time{'; ' + c['contact'] if c.get('contact') else ''})", "Accept": "application/json"}
        if c.get("api_key_ref"):
            out["Authorization"] = f"(your key, from {c['api_key_ref']})" if shown else f"Bearer {_key(c)}"
        return out

    async def search(self, conv: dict[str, Any], classification: Any, service_id: str, query: str, n: int, token: str) -> dict[str, Any]:
        """Send one approved question. ``classification`` is a function: it is asked again when it is the turn of this question."""
        lock = self._one.setdefault(service_id, asyncio.Lock())
        async with lock:
            s, engine, out, wanted = self._plan(conv, classification(), service_id, query, n)
            shown, until = self._shown.get(token, ("", 0.0))
            if shown == wanted:
                del self._shown[token]  # one approval is one request, whatever becomes of it
            if shown != wanted or until < time.monotonic():
                raise ResearchError("this was sent already, was shown to you too long ago, is not what was shown to you, or the settings of the service were changed since then."
                                    " Look at it again before it is sent", 409)
            qid, text = new_id("rq_"), " ".join(query.split())
            with self.db.tx() as c:  # counted before it leaves, so that a crash or a second question at the same time cannot pass the limit
                c.execute("INSERT INTO research_usage(service_id, day, requests) VALUES (?,?,1) ON CONFLICT(service_id, day) DO UPDATE SET requests = requests + 1", (s["id"], _today()))
                if self.used_today(s["id"]) > s["config"]["daily_limit"]:
                    raise ResearchError("the limit of questions a day is reached", 409)
                c.execute("INSERT INTO research_queries(id, conversation_id, owner_id, service_id, service_name, host, query, status, asked_at) VALUES (?,?,?,?,?,?,?,'sent',?)",
                          (qid, conv["id"], conv["owner_id"], s["id"], s["display_name"], out.host, text, now()))
            status, error, results = "unknown", "it was stopped before the answer arrived", []
            try:
                status, error, results = await self._ask(s, engine, out)
            finally:
                self.db.execute("UPDATE research_queries SET status = ?, error = ?, results_json = ?, finished_at = ? WHERE id = ?", (status, error, dumps(results), now(), qid))
        found = self._query(qid)
        assert found is not None
        return found

    async def _ask(self, s: dict[str, Any], engine: Engine, out: Outgoing) -> tuple[str, str, list[dict[str, Any]]]:
        """(status, error, results). The only place where this package opens a connection."""
        limit = float(s["config"]["timeout_s"])
        try:
            async with httpx.AsyncClient(transport=self.transport, follow_redirects=False, timeout=httpx.Timeout(limit, connect=min(limit, 10)), cookies=None) as client, \
                    asyncio.timeout(limit * 2), \
                    client.stream(out.method, out.url, params=out.params or None, json=out.body, headers=self._headers(s)) as r:
                body = b""
                async for part in r.aiter_bytes():
                    body += part
                    if len(body) > MAX_ANSWER:
                        return "failed", "the answer is larger than a list of results can be, and was not read", []
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ProxyError) as exc:
            return "failed", f"{out.host} could not be reached ({type(exc).__name__}). {NOT_SENT}", []
        except (httpx.HTTPError, TimeoutError) as exc:
            return "unknown", f"no complete answer from {out.host} ({type(exc).__name__}). It may have carried out the search; nothing is asked again by itself", []
        if r.status_code == 429:
            wait = parse_retry_after(r.headers.get("retry-after")) or 60.0
            self.pause_until[s["id"]] = time.monotonic() + wait
            return "failed", f"{s['display_name']} asks to wait {round(wait)} seconds. No other service is asked instead", []
        if r.status_code != 200:
            said = plain(str((json_error_body(body.decode("utf-8", "replace")) or {}).get("message") or ""), 200)
            what = {401: "refused the key", 403: "refused the request"}.get(r.status_code, "sent the question to another address, which is not followed" if r.is_redirect else "did not answer the question")
            return "failed", redact(f"{s['display_name']} {what} ({r.status_code}){': ' + said if said else ''}")[0], []
        try:
            found = engine.read(s["base_url"], load_json(body))
        except (ValueError, TypeError, AttributeError) as exc:
            return "failed", f"the answer of {s['display_name']} cannot be read: {plain(str(exc), 200)}", []
        at = now()
        return "done", "", [{**x, "retrieved_at": at} for x in found if web_address(x["url"]) and x["text"]]

    def _query(self, query_id: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM research_queries WHERE id = ?", (query_id,))
        return {**{k: r[k] for k in ("id", "service_id", "service_name", "host", "query", "status", "error", "asked_at", "finished_at")}, "results": loads(r["results_json"], [])} if r else None

    def of(self, conv: dict[str, Any], classification: str) -> dict[str, Any]:
        """Everything that the page of one conversation shows."""
        queries = [self._query(r["id"]) for r in self.db.query("SELECT id FROM research_queries WHERE conversation_id = ? ORDER BY asked_at DESC LIMIT 20", (conv["id"],))]
        return {"on": conv["settings"].get("web_research") is True, "closed": self.closed(conv, classification), "classification": classification,
                "services": [{k: s[k] for k in ("id", "display_name", "label", "host", "why_not", "used_today")} | {"daily_limit": s["config"]["daily_limit"]} for s in self.services()],
                "queries": queries, "excerpts": self.excerpts(conv["id"])}

    # -- excerpts ----------------------------------------------------------------------------------------------------------
    def excerpts(self, conversation_id: str) -> list[dict[str, Any]]:
        return [_excerpt(r) for r in self.db.query("SELECT * FROM research_excerpts WHERE conversation_id = ? ORDER BY retrieved_at DESC, id LIMIT 200", (conversation_id,))]

    def _add(self, conv: dict[str, Any], title: str, url: str, text: str, published: str, service: str, query_id: str | None, at: float) -> dict[str, Any]:
        title = " ".join(title.split())
        same = self.db.one("SELECT * FROM research_excerpts WHERE conversation_id = ? AND url = ? AND text = ?", (conv["id"], url, text))
        if same is not None:
            return _excerpt(same)
        xid = new_id("rx_")
        self.db.execute("INSERT INTO research_excerpts(id, conversation_id, owner_id, query_id, title, url, text, published, service, retrieved_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (xid, conv["id"], conv["owner_id"], query_id, title, url, text, published, service, at))
        return _excerpt(self.db.one("SELECT * FROM research_excerpts WHERE id = ?", (xid,)))

    def choose(self, conv: dict[str, Any], query_id: str, picks: list[int]) -> list[dict[str, Any]]:
        """Keep some results of a search as excerpts that can go to a model."""
        q = self._query(query_id) if self.db.scalar("SELECT 1 FROM research_queries WHERE id = ? AND conversation_id = ?", (query_id, conv["id"])) else None
        if q is None:
            raise ResearchError("there is no such search in this conversation", 404)
        if any(not 0 <= i < len(q["results"]) for i in picks):
            raise ResearchError("there is no such result")
        return [self._add(conv, x["title"] or x["url"], x["url"], x["text"], x["published"], q["service_name"], query_id, x["retrieved_at"]) for x in (q["results"][i] for i in dict.fromkeys(picks))]

    def enter(self, conv: dict[str, Any], title: str, url: str, text: str, published: str = "") -> dict[str, Any]:
        """An excerpt that a person has copied out of a page. Nothing is sent and nothing is opened for it, so it is allowed in every conversation."""
        address = web_address(url.strip())
        if not address:
            raise ResearchError("the address must begin with http:// or https://, without a name or password in it")
        text = plain(text, MAX_ENTERED + 1, markup=False)  # what a person copies is kept as it is, also if it speaks about HTML
        if not text or len(text) > MAX_ENTERED:
            raise ResearchError(f"an excerpt has 1 to {MAX_ENTERED} characters")
        return self._add(conv, plain(title, MAX_TITLE) or address, address, text, plain(published, 40), "", None, now())

    def remove(self, conv: dict[str, Any], excerpt_id: str) -> bool:
        return self.db.execute("DELETE FROM research_excerpts WHERE id = ? AND conversation_id = ?", (excerpt_id, conv["id"])).rowcount > 0

    def given(self, conv: dict[str, Any], ids: list[str]) -> list[dict[str, Any]]:
        """The excerpts that go along with a question, in the order of the ids. They belong to this conversation, or to one that it continues:
        what was entered in another one may be protected there."""
        if len(ids) > MAX_EXCERPTS:
            raise ResearchError(f"at most {MAX_EXCERPTS} excerpts go along with a question")
        line = [conv["id"]]
        while len(line) < 50 and (before := self.db.scalar("SELECT forked_from FROM conversations WHERE id = ? AND owner_id = ?", (line[-1], conv["owner_id"]))):
            line.append(before)
        out = []
        for i in dict.fromkeys(ids):
            r = self.db.one(f"SELECT * FROM research_excerpts WHERE id = ? AND conversation_id IN ({','.join('?' * len(line))})", (i, *line))  # noqa: S608
            if r is None:
                raise ResearchError("an excerpt from the web that goes along with this question is not there any more. Edit the question and take it off, or enter it again", 404)
            out.append(_excerpt(r))
        return out

    # -- later -------------------------------------------------------------------------------------------------------------
    def recover_on_startup(self) -> int:
        return self.db.execute("UPDATE research_queries SET status = 'unknown', error = 'AIRAG was stopped before the answer arrived. Nothing is asked again by itself', finished_at = ?"
                               " WHERE status = 'sent'", (now(),)).rowcount


def _excerpt(r: Any) -> dict[str, Any]:
    return {k: r[k] for k in ("id", "query_id", "title", "url", "text", "published", "service", "retrieved_at")}


def _key(config: dict[str, Any]) -> str:
    try:
        return resolve_secret(str(config.get("api_key_ref") or "")) or ""
    except ConfigError:
        return ""


def _today() -> str:
    return datetime.fromtimestamp(now(), UTC).strftime("%Y-%m-%d")


__all__ = ["MAX_TEXT", "Research", "ResearchError"]
