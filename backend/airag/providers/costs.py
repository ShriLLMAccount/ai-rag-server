"""What requests to a provider cost, as far as that can be known, and the rules that follow from it.

Nothing here can guarantee that no money is spent: only the provider knows what it charges, and only a limit in the account there can
stop it. What this module does is to leave as few ways as possible, and to say what it does not know:

* No request goes to a cloud provider before the owner has said what applies: ``free_only``, or ``may_cost``.
* A record is written **before** a request leaves. For ``free_only`` only one request of an account is on its way at a time, whatever
  it is for and whichever entry or process sends it: the next one waits until it is known what became of the one before.
* With a budget, the most that a request can cost is reserved before it leaves. Without a price, nothing is sent against a budget.
* A request whose cost nobody reported is ``unknown``, never zero. A few of them stop a ``free_only`` provider until the owner has looked.
* What was in flight when the application stopped is unknown, too.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import sqlite3
import time
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from ..db import Database, dumps, now
from .base import NOT_SENT, CostLimit, ErrorCode, ProviderConfig, ProviderError

if TYPE_CHECKING:
    from .base import ChatRequest

log = logging.getLogger("airag.costs")

UNKNOWN_LIMIT = 3          # requests of unknown cost that a ``free_only`` provider may collect before the owner has to look
KEEP_DAYS = 400            # of the single records
GRACE_S = 120.0            # added to the time limit of a request before it counts as lost
WAIT_S = (60.0, 900.0)     # how long a request waits for the one before it: at least, at most
KINDS = ("confirmed_zero", "advertised_zero", "estimated", "reported", "refused", "unknown", "reserved")


@dataclass(frozen=True)
class Price:
    """US dollars per token, and per request. ``source``: list (the provider's) | owner (entered in the settings)."""

    prompt: float
    completion: float
    request: float = 0.0
    source: str = "list"

    @property
    def zero(self) -> bool:
        return self.prompt == self.completion == self.request == 0

    def of(self, prompt_tokens: int, completion_tokens: int) -> float:
        return prompt_tokens * self.prompt + completion_tokens * self.completion + self.request


def rule_of(cfg: ProviderConfig) -> str:
    """free_only | may_cost | undecided | none. ``none``: no request of this provider can be charged, as far as the application is
    concerned: a model of your own, a file that you carry, a simulation."""
    if cfg.locality != "cloud" or cfg.kind in ("simulated", "batch_export", "worker_pool"):
        return "free_only" if cfg.config.get("free_only") else "none"
    return "free_only" if cfg.config.get("free_only") else "may_cost" if cfg.config.get("may_cost") else "undecided"


UNDECIDED = ("nobody has decided yet whether requests to it may cost money. An administrator chooses that under Admin, Providers, Edit: only"
             " what is listed as free, or requests that may cost money")


def account_of(cfg: ProviderConfig) -> str:
    """Two entries with the same address and the same key are one account there: what one spends, the other one spends as well."""
    parts = [(urlsplit(cfg.base_url).hostname or cfg.kind).rstrip("."), str(cfg.config.get("api_key_ref") or "")]
    return hashlib.sha256(dumps(parts).encode()).hexdigest()[:24]


def owner_price(cfg: ProviderConfig, model: str) -> Price | None:
    p = (cfg.config.get("prices") or {}).get(model)
    return Price(p["prompt"] / 1e6, p["completion"] / 1e6, float(p.get("request", 0)), "owner") if p else None


def check_settings(c: dict[str, Any]) -> None:
    """The settings of an entry that are about money. Raises ``ValueError``."""
    if c.get("free_only") and c.get("may_cost"):
        raise ValueError("free_only and may_cost contradict each other: choose one")
    for k in ("daily_budget_usd", "monthly_budget_usd"):
        if c.get(k) is not None and c.get("free_only"):
            raise ValueError(f"{k} has no meaning together with free_only, which allows nothing that costs money")
    prices = c.get("prices", {})
    if not isinstance(prices, dict):
        raise ValueError("prices must be an object: a model and its price in US dollars per million tokens")
    for model, p in prices.items():
        if not isinstance(p, dict) or not {"prompt", "completion"} <= p.keys() <= {"prompt", "completion", "request"} \
                or any(isinstance(v, bool) or not isinstance(v, int | float) or not 0 <= v <= 1e6 for v in p.values()):
            raise ValueError(f"prices: {str(model)[:80]} needs the numbers prompt and completion (US dollars per million tokens), and"
                             " may have request (US dollars for each request)")


def tokens_in(text: str) -> int:
    """More tokens than ``text`` has, nearly always. Latin letters need less than one for every two characters; Chinese or Japanese can need two for one."""
    plain = len(text.encode("ascii", "ignore"))
    return plain // 2 + 2 * (len(text.encode("utf-8", "replace")) - plain) // 3


def size_of(req: ChatRequest) -> int:
    n = 0
    for m in req.messages:
        content = m.get("content")
        for part in content if isinstance(content, list) else [{"type": "text", "text": content}]:
            n += 3000 if isinstance(part, dict) and part.get("type") != "text" else tokens_in(str((part or {}).get("text") or ""))
        n += 16
    return n + len(dumps(req.tools or [])) // 2 + len(dumps(req.response_schema or {})) // 2


def _amount(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, int | float | str):
        return None
    try:
        x = float(v)
    except (ValueError, OverflowError):
        return None
    return x if 0 <= x < float("inf") else None  # also false for "not a number"


def cost_of(usage: Any) -> float | None:
    """What the provider says that the request cost. ``None``: it says nothing, which is something else than zero, or nothing that can be read.

    With a key of your own at another company (``is_byok``), OpenRouter's ``cost`` is only its fee, often zero. The other company charges
    ``upstream_inference_cost``."""
    if not isinstance(usage, dict) or (cost := _amount(usage.get("cost"))) is None:
        return None
    if usage.get("is_byok") is True:
        details = usage.get("cost_details")
        above = _amount(details.get("upstream_inference_cost")) if isinstance(details, dict) else None
        return None if above is None else cost + above
    return cost


def cost_unreadable(usage: Any) -> bool:
    """A cost is named, but nobody can say how much it is. That is not the same as an answer without one."""
    return isinstance(usage, dict) and usage.get("cost") is not None and cost_of(usage) is None


def tokens_of(usage: Any, *, answers: bool = True) -> tuple[int | None, int | None]:
    """(tokens of the prompt, tokens of the answer) as the provider names them. ``None``: it names none, which is not zero.

    A total that is larger than both together counts for the answer: thinking is charged like one. ``answers``: false for embeddings, which have none."""
    def number(k: str) -> int | None:
        v = usage.get(k) if isinstance(usage, dict) else None
        return int(v) if isinstance(v, int | float) and not isinstance(v, bool) and 0 <= v < 10**12 else None

    asked, said, both = number("prompt_tokens"), number("completion_tokens"), number("total_tokens")
    if not answers:
        return (both if asked is None else asked), said or 0
    if both is not None:
        if asked is not None and both > asked + (said or 0):
            said = both - asked
        elif asked is None and said is not None and both >= said:
            asked = both - said
    return asked, said


@dataclass(frozen=True)
class Task:
    """What requests belong to that nobody hands a ``ChatRequest``: for a document, for the search that a question needs."""

    purpose: str = "embeddings"
    ref: str = ""
    limit: float | None = None  # the most that all requests with this ``ref`` may cost together


#: The record of the request that is being sent at this moment. The HTTP client refuses to send one that has no record.
TICKET: ContextVar[Ticket | None] = ContextVar("ticket", default=None)
TASK: ContextVar[Task] = ContextVar("task", default=Task())  # noqa: B039 - it cannot be changed


@contextlib.contextmanager
def purpose(name: str, ref: str | None = None, limit: float | None = None) -> Iterator[None]:
    """``ref`` and ``limit`` hold for everything inside, also if that has a purpose of its own."""
    token = TASK.set(replace(TASK.get(), purpose=name) if ref is None else Task(name, ref, limit))
    try:
        yield
    finally:
        TASK.reset(token)


@dataclass
class Ticket:
    """One request on its way. Without ``end`` it stays in flight as long as this process lives, and is unknown after ``expires_at``."""

    ledger: CostLedger
    row: int
    price: Price | None
    usage: dict[str, Any] = field(default_factory=dict)
    remote_id: str = ""
    sent: int = 0        # HTTP requests that left with this record: embedding a document can take several
    ended: bool = False
    most: float | None = None
    answers: bool = True  # false: embeddings, which have no tokens of an answer
    beat: asyncio.Task[None] | None = None

    def named(self, remote_id: Any) -> None:
        """The provider's name for this answer. Stored at once: after a crash it is the only way to its cost."""
        if not self.remote_id and isinstance(remote_id, str) and 0 < len(remote_id) <= 200 and remote_id.isprintable():
            self.remote_id = remote_id
            self.ledger.write("UPDATE provider_requests SET remote_id = ? WHERE id = ?", (remote_id, self.row))

    def saw(self, usage: Any) -> None:
        if isinstance(usage, dict):
            self.usage = usage

    def add(self, usage: Any) -> None:
        """The same for one of several requests: tokens and costs add up. One that says nothing makes the sum unknown."""
        new = usage if isinstance(usage, dict) else {}
        if new.get("cost") is not None:  # in one number, which can be added up
            new = {**{k: v for k, v in new.items() if k not in ("is_byok", "cost_details")}, "cost": float("nan") if (c := cost_of(new)) is None else c}
        if self.sent > 1:
            keys = self.usage.keys() & new.keys()
            number = {k for k in keys if all(isinstance(u[k], int | float) and not isinstance(u[k], bool) for u in (self.usage, new))}
            new = {k: self.usage[k] + new[k] for k in number}
        self.usage = new

    def end(self, how: str, detail: str = "") -> None:
        """``how``: complete | refused (the provider said no) | not_sent | broken (cancelled or cut off)."""
        if self.ended:
            return
        self.ended = True
        self.ledger.open.discard(self.row)
        if self.beat is not None:
            with contextlib.suppress(RuntimeError):  # the loop has ended already
                self.beat.cancel()
        if how == "not_sent":
            self.ledger.write("DELETE FROM provider_requests WHERE id = ?", (self.row,))
            return
        tokens, cost = tokens_of(self.usage, answers=self.answers), cost_of(self.usage)
        if cost_unreadable(self.usage):
            kind, detail = "unknown", "the provider named a cost that cannot be read"
        elif cost is not None and (cost > 0 or how == "complete"):  # a zero in the middle of an answer says nothing about its end
            kind = "reported" if cost > 0 else "confirmed_zero"
            if self.most is not None and cost > self.most > 0:
                detail = f"more than the price that is known allows (at most {self.most:.4f} was expected)"
                log.warning("request %d cost %g, %s", self.row, cost, detail)
        elif how == "refused":
            kind, cost = "refused", 0.0
        elif how != "complete":
            kind, cost, detail = "unknown", None, detail or "the answer was cut off before the provider said what it used"
        elif tokens[0] is None or tokens[1] is None:
            kind, detail = "unknown", "the provider did not say what the request used" if tokens == (None, None) else "the provider named only a part of the tokens"
        elif self.price is None:
            kind, detail = "unknown", "no price is known for this model"
        else:
            cost = self.price.of(tokens[0], tokens[1])
            kind = "advertised_zero" if self.price.zero and self.price.source == "list" else "estimated"
        self.ledger.settle(self.row, kind, cost, tokens, detail)


class CostLedger:
    """``holder``: server, or cli for a command beside the server. A restart of the server ends only what the server had sent."""

    def __init__(self, db: Database, holder: str = "server", purpose: str = "") -> None:
        self.db = db
        self.holder = holder
        self.purpose = purpose  # instead of the one that the request names: everything that a trial does is a trial
        self.open: set[int] = set()  # what this process has sent and still listens to

    def write(self, sql: str, params: tuple[Any, ...]) -> None:
        """A record that cannot be completed stays in flight, and counts as unknown later. That is the careful side."""
        try:
            self.db.execute(sql, params)
        except sqlite3.Error as exc:
            log.warning("the record of a request could not be written: %s", exc)

    def settle(self, row: int, kind: str, cost: float | None, tokens: tuple[int | None, int | None] = (None, None), detail: str = "") -> None:
        self.write("UPDATE provider_requests SET state = 'settled', cost_kind = ?, cost_usd = ?, prompt_tokens = COALESCE(?, prompt_tokens),"
                   " completion_tokens = COALESCE(?, completion_tokens), detail = ?, ended_at = ? WHERE id = ?",
                   (kind, cost, *tokens, detail[:300], now(), row))

    async def _alive(self, row: int, timeout_s: float) -> None:
        """An answer can take longer than any limit for a single piece of it. Other processes learn here that somebody still listens to it."""
        while True:
            await asyncio.sleep(GRACE_S / 3)
            self.write("UPDATE provider_requests SET expires_at = ? WHERE id = ? AND state = 'in_flight'", (now() + timeout_s + GRACE_S, row))

    # -- before a request ------------------------------------------------------------------------------------------------
    async def reserve(self, cfg: ProviderConfig, model: str, purpose: str, *, price: Price | None, prompt_tokens: int, max_tokens: int,
                      cancel: asyncio.Event | None = None, timeout_s: float = 120.0, ref: str = "", limit: float | None = None) -> Ticket:
        """Write the record of a request that is about to leave. Waits for its turn, or raises ``ProviderError``: then nothing may be sent.

        ``limit``: the most that all requests with the same ``ref`` may cost together."""
        deadline, pause = time.monotonic() + min(max(timeout_s, WAIT_S[0]), WAIT_S[1]), 0.02
        while True:
            try:
                ticket = self._reserve(cfg, model, purpose, price, prompt_tokens, max_tokens, timeout_s, ref, limit)
            except sqlite3.Error as exc:
                raise ProviderError(ErrorCode.UNAVAILABLE, f"the request could not be recorded ({type(exc).__name__}), and without a record of what it"
                                    f" may cost nothing is sent to {cfg.id}. {NOT_SENT}", provider_id=cfg.id, retryable=False) from exc
            if ticket is not None:
                ticket.beat = asyncio.create_task(self._alive(ticket.row, timeout_s))
                return ticket
            if time.monotonic() > deadline:
                raise ProviderError(ErrorCode.CAPACITY, "another request to this account is still on its way. As long as nobody knows what it costs, no"
                                    f" second one is sent (free_only). {NOT_SENT}", provider_id=cfg.id)
            if cancel is not None and cancel.is_set():
                raise ProviderError(ErrorCode.CANCELLED, "cancelled", provider_id=cfg.id)
            await asyncio.sleep(pause)
            pause = min(pause * 1.5, 0.5)

    def _reserve(self, cfg: ProviderConfig, model: str, purpose: str, price: Price | None, prompt_tokens: int, max_tokens: int,
                 timeout_s: float, ref: str = "", limit: float | None = None) -> Ticket | None:
        rule, account, t = rule_of(cfg), account_of(cfg), now()
        most = price.of(prompt_tokens, max_tokens) if price else None
        with self.db.tx() as c:  # BEGIN IMMEDIATE: two that ask at the same time get their answers one after the other
            for r in c.execute("SELECT id FROM provider_requests WHERE state = 'in_flight' AND expires_at < ?", (t,)).fetchall():
                if r["id"] not in self.open:  # the clock may have jumped; what this process still listens to has not ended
                    c.execute("UPDATE provider_requests SET state = 'settled', cost_kind = 'unknown', ended_at = ?, detail = 'nothing was heard of it any more'"
                              " WHERE id = ?", (t, r["id"]))
            if rule == "free_only":
                if c.execute("SELECT 1 FROM provider_requests WHERE account = ? AND free_only = 1 AND state = 'in_flight'", (account,)).fetchone():
                    return None
                if why := self._stopped(c, cfg):
                    raise ProviderError(ErrorCode.POLICY, f"{why}. {NOT_SENT}", provider_id=cfg.id, retryable=False)
            elif why := self._over_budget(c, cfg, account, model, most):
                raise ProviderError(ErrorCode.POLICY, f"{why}. {NOT_SENT}", provider_id=cfg.id, retryable=False)
            if ref and limit is not None and (why := self._over_limit(c, ref, model, most, limit)):
                raise CostLimit(f"{why}. {NOT_SENT}", provider_id=cfg.id)
            row = c.execute("INSERT INTO provider_requests(provider_id, account, model, purpose, free_only, state, cost_kind, reserved_usd, holder,"
                            " started_at, expires_at, ref) VALUES (?,?,?,?,?,'in_flight','reserved',?,?,?,?,?)",
                            (cfg.id, account, model[:200], self.purpose or purpose, int(rule == "free_only"), most, self.holder, t, t + timeout_s + GRACE_S,
                             ref[:100])).lastrowid
        assert row is not None
        self.open.add(row)
        return Ticket(self, row, price, most=most, answers=max_tokens > 0)

    @staticmethod
    def _over_budget(c: sqlite3.Connection, cfg: ProviderConfig, account: str, model: str, most: float | None) -> str:
        for key, word, since in (("daily_budget_usd", "day", _midnight()), ("monthly_budget_usd", "month", _midnight(first=True))):
            limit = cfg.config.get(key)
            if limit is None:
                continue
            if most is None:
                return (f"a budget is set for this provider, but no price is known for {model!r}, so nobody can say whether it would be kept. Enter the"
                        " price under Edit (prices), or remove the budget")
            used, open_ = _used(c, account, since)
            if open_:
                return (f"{open_} request(s) of this {word} have an unknown cost, and no price to guess it from. Look at your account there, and confirm"
                        " that under Admin, Costs")
            if used + most > float(limit):
                return (f"your budget of ${float(limit):g} a {word} would be exceeded: ${used:.4f} are used or reserved, and this request may cost about"
                        f" ${most:.4f}. The budget begins again at 00:00 UTC" + (" of the first day of the month" if word == "month" else ""))
        return ""

    @staticmethod
    def _over_limit(c: sqlite3.Connection, ref: str, model: str, most: float | None, limit: float) -> str:
        """The limit of one piece of work, in the same transaction as the record, so that two requests at once cannot both pass."""
        if most is None:
            return f"a cost limit is set for this task, but no price is known for {model!r}. Enter the price at the provider (prices), or remove the limit"
        used, open_ = _sum(c, "ref = ?", (ref,))
        if open_:
            return f"{open_} request(s) of this task have an unknown cost, and no price to guess it from, so nobody can say whether its limit would be kept"
        if used + most > limit + 1e-9:
            return f"the cost limit of ${limit:g} for this task would be exceeded: ${used:.4f} are used or reserved, and this request may cost about ${most:.4f}"
        return ""

    # -- reasons to stop ---------------------------------------------------------------------------------------------------
    def stopped(self, cfg: ProviderConfig) -> str:
        """Why nothing more goes to this ``free_only`` provider until its owner has looked at the account, '' if nothing is in the way."""
        return self._stopped(self.db.conn, cfg) if rule_of(cfg) == "free_only" else ""

    @staticmethod
    def _stopped(c: sqlite3.Connection, cfg: ProviderConfig) -> str:
        account = account_of(cfg)
        r = c.execute("SELECT provider_id, model, cost_usd FROM provider_requests WHERE account = ? AND free_only = 1 AND cost_kind = 'reported'"
                      " AND acknowledged_at IS NULL ORDER BY id DESC LIMIT 1", (account,)).fetchone()
        if r is not None:
            return (f"the provider reported a cost of {r['cost_usd']:g} for {r['model']!r}, although its list gave no price"
                    + (f" (asked as {r['provider_id']}, with the same key)" if r["provider_id"] != cfg.id else ""))
        limit = int(cfg.config.get("unknown_cost_limit", UNKNOWN_LIMIT))
        n = c.execute("SELECT COUNT(*) FROM provider_requests WHERE account = ? AND free_only = 1 AND cost_kind = 'unknown' AND acknowledged_at IS NULL",
                      (account,)).fetchone()[0]
        return (f"{n} requests ended without anybody knowing what they cost, and only free ones are allowed" if n >= limit else "")

    def acknowledge(self, cfg: ProviderConfig) -> int:
        """The owner has looked at the account: what is reported or unknown there does not stand in the way any more."""
        cur = self.db.execute("UPDATE provider_requests SET acknowledged_at = ? WHERE account = ? AND acknowledged_at IS NULL"
                              " AND cost_kind IN ('reported', 'unknown')", (now(), account_of(cfg)))
        return cur.rowcount

    # -- later -------------------------------------------------------------------------------------------------------------
    def recover_on_startup(self) -> int:
        """What the server had sent when it stopped: nobody received the end of it, so nobody knows its cost."""
        return self.db.execute("UPDATE provider_requests SET state = 'settled', cost_kind = 'unknown', ended_at = ?, detail = 'AIRAG was stopped before the"
                               " answer ended' WHERE state = 'in_flight' AND (holder = ? OR expires_at < ?)", (now(), self.holder, now())).rowcount

    def to_look_up(self, cfg: ProviderConfig, limit: int = UNKNOWN_LIMIT) -> list[tuple[int, str, str]]:
        """Requests of unknown cost that the provider has a name for, the newest ones: (row, name, model)."""
        return [(r["id"], r["remote_id"], r["model"]) for r in self.db.query(
            "SELECT id, remote_id, model FROM provider_requests WHERE account = ? AND cost_kind = 'unknown' AND remote_id <> '' AND started_at > ?"
            " AND acknowledged_at IS NULL ORDER BY id DESC LIMIT ?", (account_of(cfg), now() - 30 * 86400, limit))]

    def prune(self) -> int:
        """What nobody has looked at yet stays, whatever the clock says: it may be the reason of a stop."""
        return self.db.execute("DELETE FROM provider_requests WHERE started_at < ? AND state = 'settled' AND NOT (acknowledged_at IS NULL AND free_only = 1"
                               " AND cost_kind IN ('reported', 'unknown'))", (now() - KEEP_DAYS * 86400,)).rowcount

    # -- for people --------------------------------------------------------------------------------------------------------
    def of(self, ref: str) -> dict[str, Any]:
        """What the requests of one piece of work cost, as far as it is known. Requests to a server that cannot cost money are not in it."""
        r = self.db.one("SELECT COUNT(*) AS requests, SUM(cost_kind = 'unknown') AS unknown, SUM(cost_kind = 'estimated') AS estimated,"
                        " SUM(cost_kind = 'reported') AS reported, SUM(CASE WHEN cost_kind <> 'unknown' THEN COALESCE(cost_usd, 0) END) AS usd,"
                        " SUM(state = 'in_flight') AS open FROM provider_requests WHERE ref = ?", (ref,))
        d = {k: int(r[k] or 0) for k in ("requests", "unknown", "estimated", "reported", "open")} if r else {}
        return {**d, "usd": round(float(r["usd"] or 0.0), 6) if r else 0.0}

    def spent(self, cfg: ProviderConfig) -> dict[str, float]:
        """What the budgets of this provider count as used or held, also by other entries with the same account."""
        c, account = self.db.conn, account_of(cfg)
        return {"daily": _used(c, account, _midnight())[0], "monthly": _used(c, account, _midnight(first=True))[0]}

    def summary(self, provider_id: str | None = None, *, since: float | None = None) -> dict[str, Any]:
        """Amounts by kind. ``unknown`` is a number of requests, never an amount."""
        out: dict[str, Any] = {k: {"requests": 0, "usd": None if k == "unknown" else 0.0} for k in KINDS}
        for r in self.db.query("SELECT cost_kind, COUNT(*) AS n, SUM(CASE WHEN cost_kind = 'reserved' THEN reserved_usd ELSE cost_usd END) AS usd,"
                               " SUM(reserved_usd) AS most FROM provider_requests WHERE started_at >= ?1 AND (?2 IS NULL OR provider_id = ?2)"
                               " GROUP BY cost_kind", (since if since is not None else _midnight(), provider_id)):
            out[r["cost_kind"]] = {"requests": r["n"], "usd": None if r["cost_kind"] == "unknown" else round(r["usd"] or 0.0, 6)}
            if r["cost_kind"] == "unknown" and r["most"]:
                out["unknown"]["at_most_expected"] = round(r["most"], 6)
        return out

    def recent(self, provider_id: str | None = None, limit: int = 50, *, open_only: bool = False) -> list[dict[str, Any]]:
        """The newest records. ``open_only``: those that the owner should look at."""
        return [dict(r) for r in self.db.query(
            "SELECT id, provider_id, model, purpose, free_only, state, cost_kind, cost_usd, reserved_usd, prompt_tokens, completion_tokens, detail, started_at,"
            " ended_at, acknowledged_at, remote_id <> '' AS can_look_up FROM provider_requests WHERE (?1 IS NULL OR provider_id = ?1)"
            " AND (?3 = 0 OR acknowledged_at IS NULL AND (cost_kind = 'unknown' OR cost_kind = 'reported' AND free_only = 1))"
            " ORDER BY id DESC LIMIT ?2", (provider_id, limit, int(open_only)))]


def _used(c: sqlite3.Connection, account: str, since: float) -> tuple[float, int]:
    return _sum(c, "account = ? AND started_at >= ?", (account, since))


def _sum(c: sqlite3.Connection, where: str, params: tuple[Any, ...]) -> tuple[float, int]:
    """(dollars that are spent, estimated or held, requests whose cost cannot even be guessed)"""
    sql = ("SELECT SUM(CASE WHEN cost_kind IN ('reserved', 'unknown') THEN COALESCE(reserved_usd, 0) ELSE COALESCE(cost_usd, 0) END) AS usd,"
           " SUM(cost_kind = 'unknown' AND reserved_usd IS NULL AND acknowledged_at IS NULL) AS open FROM provider_requests WHERE ")
    r = c.execute(sql + where, params).fetchone()  # ``where`` is one of the fixed conditions of this module
    return float(r["usd"] or 0.0), int(r["open"] or 0)


def _midnight(*, first: bool = False) -> float:
    day = datetime.fromtimestamp(now(), UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return (day.replace(day=1) if first else day).timestamp()


def days(db: Database, n: int = 30) -> list[dict[str, Any]]:
    """Per provider and day, what is known of the last ``n`` days."""
    since = (datetime.fromtimestamp(now(), UTC) - timedelta(days=n)).timestamp()
    return [dict(r) for r in db.query(
        "SELECT provider_id, date(started_at, 'unixepoch') AS day, purpose, cost_kind, COUNT(*) AS requests, SUM(cost_usd) AS usd, SUM(prompt_tokens) AS"
        " prompt_tokens, SUM(completion_tokens) AS completion_tokens FROM provider_requests WHERE started_at >= ?"
        " GROUP BY provider_id, day, purpose, cost_kind ORDER BY day DESC, provider_id", (since,))]
