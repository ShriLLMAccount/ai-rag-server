"""Distributed inference job broker (outbound-initiated workers).

Workers (Kaggle/Colab notebooks, a future local inference box, test workers)
never accept inbound connections. They:

1. Register once with a short-lived, revocable *enrollment token* created by
   an administrator for a specific worker pool. Registration returns a
   per-worker token (stored hashed) that expires with the enrollment window.
2. Long-poll ``claim`` for queued jobs of *their own pool only*. A claim
   creates a lease with a random ``lease_id`` (fencing token).
3. Stream output with monotonically increasing sequence numbers. Events from a
   stale lease are rejected, duplicate sequence numbers are ignored, so a
   retried HTTP request never duplicates output.
4. Heartbeat while working. A reaper expires stale workers and leases; jobs
   with no output yet are re-queued (bounded attempts), jobs with partial
   output fail rather than being silently re-executed.

Inference jobs are side-effect free, which is why bounded re-queueing is safe.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import sqlite3
from collections import defaultdict
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

from .. import privacy
from ..aio import wait_for
from ..auth.service import AHEAD_S
from ..auth.tokens import generate_token, hash_token
from ..core.connections import Connections
from ..db import Database, dumps, loads, new_id, now
from ..providers.base import ProviderError, clean_usage

log = logging.getLogger("airag.workers")


class WorkerAuthError(Exception):
    pass


class JobConflict(Exception):
    """Lease mismatch, sequence gap, or job not owned by the worker."""


# Set wherever a job ends. The text was needed until then: the question, what was said before and passages of documents.
NO_TEXT = "request_json = '{}'"
WITHDRAWN = "the owner has withdrawn the approval for this kind of data while the question was waiting. It was not given to a worker"


@dataclass
class WorkerIdentity:
    id: str
    pool_id: str
    name: str
    models: list[str]
    expires_at: float


class JobBroker:
    def __init__(self, db: Database, *, token_ttl_hours: int = 12, heartbeat_timeout_s: int = 90,
                 lease_s: int = 60, max_output_chars: int = 400_000, connections: Connections | None = None) -> None:
        self.db = db
        self.connections = connections
        self.token_ttl_s = token_ttl_hours * 3600
        self.heartbeat_timeout_s = heartbeat_timeout_s
        self.lease_s = lease_s
        self.max_output_chars = max_output_chars
        self._subs: dict[str, list[asyncio.Queue[dict[str, Any]]]] = defaultdict(list)
        self._pool_cond: dict[str, asyncio.Condition] = {}
        self._claim_lock = asyncio.Lock()
        self._reaper: asyncio.Task[None] | None = None
        self._last_checks: dict[str, Callable[[], None]] = {}  # of waiting jobs, see submit

    # -- enrollment ---------------------------------------------------------------------
    def create_enrollment(self, pool_id: str, *, label: str = "", ttl_hours: float = 12, max_uses: int = 1,
                          created_by: str = "") -> tuple[str, dict[str, Any]]:
        pool = self.db.one("SELECT kind, enabled FROM providers WHERE id = ?", (pool_id,))
        if pool is None or pool["kind"] != "worker_pool":
            raise ValueError("pool_id must name a provider of kind worker_pool")
        if not (0 < ttl_hours <= 24 * 7):
            raise ValueError("ttl_hours must be in (0, 168]")
        if not (1 <= max_uses <= 50):
            raise ValueError("max_uses must be in [1, 50]")
        token = generate_token("we_")
        eid = new_id("en_")
        t = now()
        self.db.execute(
            "INSERT INTO worker_enrollments(id, pool_id, label, token_hash, created_by, created_at, expires_at,"
            " max_uses) VALUES (?,?,?,?,?,?,?,?)",
            (eid, pool_id, label[:100], hash_token(token), created_by, t, t + ttl_hours * 3600, max_uses),
        )
        return token, {"id": eid, "pool_id": pool_id, "expires_at": t + ttl_hours * 3600, "max_uses": max_uses}

    def revoke_enrollment(self, enrollment_id: str, *, revoke_workers: bool = True) -> bool:
        with self.db.tx() as c:
            cur = c.execute("UPDATE worker_enrollments SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                            (now(), enrollment_id))
            if revoke_workers:
                c.execute("UPDATE workers SET status = 'revoked' WHERE enrollment_id = ? AND status IN ('active','stale')",
                          (enrollment_id,))
        if revoke_workers:
            self._requeue_orphans()
        return cur.rowcount > 0

    def revoke_worker(self, worker_id: str) -> bool:
        cur = self.db.execute("UPDATE workers SET status = 'revoked' WHERE id = ? AND status IN ('active','stale')",
                              (worker_id,))
        self._requeue_orphans()
        return cur.rowcount > 0

    def register(self, enrollment_token: str, *, name: str, models: list[dict[str, Any]],
                 capabilities: dict[str, Any], client_ip: str = "") -> tuple[str, str, float]:
        th = hash_token(enrollment_token)
        t = now()
        with self.db.tx() as c:
            e = c.execute("SELECT * FROM worker_enrollments WHERE token_hash = ?", (th,)).fetchone()
            if e is None or e["revoked_at"] is not None or e["expires_at"] <= t or e["created_at"] > t + AHEAD_S or e["uses"] >= e["max_uses"]:
                raise WorkerAuthError("invalid, expired, revoked or exhausted enrollment token")
            pool = c.execute("SELECT enabled, kind FROM providers WHERE id = ?", (e["pool_id"],)).fetchone()
            if pool is None or pool["kind"] != "worker_pool" or not pool["enabled"]:
                raise WorkerAuthError("worker pool is not enabled")
            c.execute("UPDATE worker_enrollments SET uses = uses + 1 WHERE id = ?", (e["id"],))
            token = generate_token("wk_")
            wid = new_id("w_")
            expires = min(e["expires_at"], t + self.token_ttl_s)
            clean_models = []
            for m in models[:32]:
                mid = str(m.get("id", ""))[:200]
                if mid:
                    clean_models.append({"id": mid, "context_length": m.get("context_length")})
            caps = {k: v for k, v in list(capabilities.items())[:32]
                    if isinstance(v, str | int | float | bool) and len(str(k)) < 64}
            c.execute(
                "INSERT INTO workers(id, pool_id, enrollment_id, name, token_hash, status, capabilities_json,"
                " models_json, registered_at, last_heartbeat_at, expires_at, client_ip)"
                " VALUES (?,?,?,?,?,'active',?,?,?,?,?,?)",
                (wid, e["pool_id"], e["id"], name[:100], hash_token(token), dumps(caps), dumps(clean_models), t, t,
                 expires, client_ip[:64]),
            )
        log.info("worker registered", extra={"worker_id": wid, "pool_id": e["pool_id"]})
        return wid, token, expires

    def authenticate(self, token: str | None) -> WorkerIdentity:
        if not token or not token.startswith("wk_") or len(token) > 200:
            raise WorkerAuthError("missing or malformed worker token")
        r = self.db.one("SELECT * FROM workers WHERE token_hash = ?", (hash_token(token),))
        t = now()
        if r is None:
            raise WorkerAuthError("unknown worker token")
        if r["status"] not in ("active", "stale"):
            raise WorkerAuthError(f"worker is {r['status']}")
        if r["expires_at"] <= t:
            self.db.execute("UPDATE workers SET status='expired' WHERE id = ? AND status IN ('active','stale')", (r["id"],))
            raise WorkerAuthError("worker token expired")
        if r["registered_at"] > t + AHEAD_S:
            raise WorkerAuthError("the clock of the server was set back since this worker registered; register again")
        with self.db.tx() if r["status"] == "stale" else contextlib.nullcontext():
            if not self._let_in(self.db.conn, r["id"]):
                e = self.db.one("SELECT revoked_at FROM worker_enrollments WHERE id = ?", (r["enrollment_id"] or "",))
                raise WorkerAuthError("worker enrollment revoked" if e and e["revoked_at"] is not None else "worker pool disabled, or worker revoked")
            if r["status"] == "stale":
                # A stale worker that resumes heartbeating is reactivated, but its old leases are gone.
                self.db.execute("UPDATE workers SET status='active' WHERE id = ? AND status='stale'", (r["id"],))
        models = [m["id"] for m in loads(r["models_json"], [])]
        return WorkerIdentity(r["id"], r["pool_id"], r["name"], models, r["expires_at"])

    @staticmethod
    def _let_in(c: Any, worker_id: str) -> bool:
        """Whether nobody has withdrawn it: the worker itself, the enrollment that it came with, or the pool. Asked when it signs in, and again in every transaction that gives it
        something or takes something from it, because up to half a minute can lie between both."""
        return c.execute("SELECT 1 FROM workers w JOIN providers p ON p.id = w.pool_id AND p.enabled = 1 LEFT JOIN worker_enrollments e ON e.id = w.enrollment_id"
                         " WHERE w.id = ? AND w.status IN ('active','stale') AND w.expires_at > ? AND e.revoked_at IS NULL", (worker_id, now())).fetchone() is not None

    def known(self, headers: dict[bytes, bytes]) -> bool:
        """Before a large body is read, see ``KnownBeforeBodyMiddleware``. ``authenticate`` decides."""
        kind, _, token = headers.get(b"authorization", b"").decode("latin-1").partition(" ")
        token = token.strip()
        return kind.lower() == "bearer" and len(token) <= 200 and self.db.one(
            "SELECT 1 FROM workers WHERE token_hash = ? AND status IN ('active','stale') UNION SELECT 1 FROM worker_enrollments WHERE token_hash = ? AND revoked_at IS NULL",
            (hash_token(token), hash_token(token))) is not None

    def heartbeat(self, w: WorkerIdentity) -> dict[str, Any]:
        t = now()
        with self.db.tx() as c:
            c.execute("UPDATE workers SET last_heartbeat_at = ? WHERE id = ?", (t, w.id))
            c.execute("UPDATE inference_jobs SET lease_expires_at = ? WHERE worker_id = ? AND status = 'leased'",
                      (t + self.lease_s, w.id))
            cancels = [r["id"] for r in c.execute(
                "SELECT id FROM inference_jobs WHERE worker_id = ? AND status = 'leased' AND cancel_requested = 1",
                (w.id,))]
        return {"cancel": cancels, "expires_at": w.expires_at, "lease_s": self.lease_s}

    def deregister(self, w: WorkerIdentity) -> None:
        self.db.execute("UPDATE workers SET status='exited' WHERE id = ?", (w.id,))
        self._requeue_orphans()

    # -- jobs -----------------------------------------------------------------------------
    def _cond(self, pool_id: str) -> asyncio.Condition:
        c = self._pool_cond.get(pool_id)
        if c is None:
            c = asyncio.Condition()
            self._pool_cond[pool_id] = c
        return c

    async def _notify_pool(self, pool_id: str) -> None:
        c = self._cond(pool_id)
        async with c:
            c.notify_all()

    async def submit(self, pool_id: str, request: dict[str, Any], *, classification: str, model: str,
                     message_id: str | None, deadline_s: float, max_attempts: int = 2, last_check: Callable[[], None] | None = None) -> str:
        """``last_check``: asked again when a worker is about to get the job, which can be minutes later. It raises if the text may not go any more."""
        jid = new_id("j_")
        t = now()
        self.db.execute(
            "INSERT INTO inference_jobs(id, pool_id, message_id, model, classification, request_json, status,"
            " max_attempts, created_at, deadline_at) VALUES (?,?,?,?,?,?,'queued',?,?,?)",
            (jid, pool_id, message_id, model, classification, dumps(request), max_attempts, t, t + deadline_s),
        )
        if last_check is not None:
            self._last_checks[jid] = last_check
        await self._notify_pool(pool_id)
        return jid

    def _try_claim(self, w: WorkerIdentity) -> dict[str, Any] | None:
        if self.connections is not None and self.connections.blocks("worker_pool"):
            return None  # offline mode: no text leaves for a notebook, also not one that has been waiting
        refused: list[str] = []
        self._look_again(w.pool_id)
        try:
            return self._claim_one(w, refused)
        finally:
            for jid in refused:
                self._publish(jid, {"type": "error", "status": "failed", "error": WITHDRAWN, "started_output": False, "refused": True})

    def _look_again(self, pool_id: str) -> None:
        """Waiting jobs that may not be given to anybody any more, because a document in them was deleted, for example. Before the transaction
        that hands one out: it can mean reading a file."""
        if not self._last_checks:
            return
        pool = self.db.one("SELECT approved_classifications_json, locality FROM providers WHERE id = ? AND enabled = 1", (pool_id,))
        approved, locality = (loads(pool["approved_classifications_json"], []), pool["locality"]) if pool else ([], "worker_pool")
        for r in self.db.query("SELECT id, classification FROM inference_jobs WHERE pool_id = ? AND status = 'queued' AND deadline_at > ? AND cancel_requested = 0"
                               " ORDER BY created_at LIMIT 50", (pool_id, now())):
            if (check := self._last_checks.get(r["id"])) is not None and privacy.provider_allows(approved, locality, r["classification"]):  # else: _claim_one
                try:
                    check()
                except ProviderError as exc:
                    self.db.execute(f"UPDATE inference_jobs SET status='failed', finished_at=?, error=?, {NO_TEXT} WHERE id=? AND status='queued'",  # noqa: S608
                                    (now(), exc.message[:500], r["id"]))
                    self._publish(r["id"], {"type": "error", "status": "failed", "error": exc.message, "started_output": False, "refused": True})

    def _claim_one(self, w: WorkerIdentity, refused: list[str]) -> dict[str, Any] | None:
        t = now()
        with self.db.tx() as c:
            if not self._let_in(c, w.id):
                return None  # withdrawn while it was waiting here
            rows = c.execute(
                "SELECT id, model, classification FROM inference_jobs WHERE pool_id = ? AND status = 'queued' AND deadline_at > ?"
                " AND cancel_requested = 0 ORDER BY created_at LIMIT 50",
                (w.pool_id, t),
            ).fetchall()
            job = None
            # A question can wait for minutes. What the owner has withdrawn meanwhile does not leave any more.
            pool = c.execute("SELECT approved_classifications_json, locality FROM providers WHERE id = ? AND enabled = 1", (w.pool_id,)).fetchone()
            approved, locality = (loads(pool["approved_classifications_json"], []), pool["locality"]) if pool else ([], "worker_pool")
            for r in [r for r in rows if not privacy.provider_allows(approved, locality, r["classification"])]:
                c.execute(f"UPDATE inference_jobs SET status='failed', finished_at=?, error=?, {NO_TEXT} WHERE id=? AND status='queued'", (t, WITHDRAWN, r["id"]))  # noqa: S608
                refused.append(r["id"])
                rows.remove(r)
            for r in rows:
                if not r["model"] or "*" in w.models or r["model"] in w.models:
                    job = r
                    break
            if job is None:
                return None
            lease_id = secrets.token_hex(16)
            cur = c.execute(
                "UPDATE inference_jobs SET status='leased', worker_id=?, lease_id=?, lease_expires_at=?,"
                " attempts = attempts + 1, started_at = COALESCE(started_at, ?) WHERE id = ? AND status='queued'",
                (w.id, lease_id, t + self.lease_s, t, job["id"]),
            )
            if cur.rowcount != 1:
                return None
            full = c.execute("SELECT * FROM inference_jobs WHERE id = ?", (job["id"],)).fetchone()
        req = loads(full["request_json"], {})
        self._publish(full["id"], {"type": "leased", "worker_id": w.id, "worker_name": w.name})
        return {"id": full["id"], "lease_id": lease_id, "model": full["model"], "messages": req.get("messages", []),
                "params": req.get("params", {}), "deadline_at": full["deadline_at"], "lease_s": self.lease_s}

    async def claim(self, w: WorkerIdentity, wait_s: float) -> dict[str, Any] | None:
        wait_s = max(0.0, min(wait_s, 30.0))
        loop = asyncio.get_running_loop()
        end = loop.time() + wait_s
        cond = self._cond(w.pool_id)
        while True:
            async with self._claim_lock:
                job = self._try_claim(w)
            if job is not None or loop.time() >= end:
                if job is None:
                    self.db.execute("UPDATE workers SET last_heartbeat_at = ? WHERE id = ?", (now(), w.id))
                return job
            async with cond:
                with contextlib.suppress(TimeoutError):
                    await wait_for(cond.wait(), timeout=max(0.05, min(5.0, end - loop.time())))

    def _owned_job(self, c: Any, w: WorkerIdentity, job_id: str, lease_id: str) -> Any:
        j = c.execute("SELECT * FROM inference_jobs WHERE id = ?", (job_id,)).fetchone()
        if j is None or j["worker_id"] != w.id or j["pool_id"] != w.pool_id:
            raise JobConflict("job is not leased to this worker")
        if j["lease_id"] != lease_id:
            raise JobConflict("stale lease")
        if not self._let_in(c, w.id):
            raise JobConflict("this worker was revoked")
        return j

    def append(self, w: WorkerIdentity, job_id: str, lease_id: str, seq: int, chunks: list[str],
               usage: dict[str, Any] | None = None) -> dict[str, Any]:
        """Append chunks starting at sequence number ``seq`` (idempotent)."""
        t = now()
        usage = clean_usage(usage)
        with self.db.tx() as c:
            j = self._owned_job(c, w, job_id, lease_id)
            if j["status"] != "leased":
                return {"cancel": True, "status": j["status"]}
            last = int(j["last_seq"])
            if seq > last + 1:
                raise JobConflict(f"sequence gap: expected {last + 1}, got {seq}")
            new_chunks = chunks[max(0, last + 1 - seq):]
            text = "".join(str(x) for x in new_chunks)
            chars = j["output_chars"] + len(text)  # the text itself goes to the message only
            if chars > self.max_output_chars:
                raise JobConflict("job output exceeds the configured maximum")
            new_last = max(last, seq + len(chunks) - 1)
            c.execute(
                "UPDATE inference_jobs SET output_chars=?, last_seq=?, lease_expires_at=?, usage_json=? WHERE id=?",
                (chars, new_last, t + self.lease_s, dumps(usage) if usage else j["usage_json"], job_id),
            )
            c.execute("UPDATE workers SET last_heartbeat_at = ? WHERE id = ?", (t, w.id))
            cancel = bool(j["cancel_requested"])
        if text:
            self._publish(job_id, {"type": "delta", "text": text})
        return {"cancel": cancel, "accepted_through": new_last}

    def complete(self, w: WorkerIdentity, job_id: str, lease_id: str, seq: int, chunks: list[str],
                 usage: dict[str, Any] | None, finish_reason: str = "stop") -> dict[str, Any]:
        usage = clean_usage(usage)
        res = self.append(w, job_id, lease_id, seq, chunks, usage) if chunks else {"cancel": False}
        with self.db.tx() as c:
            j = self._owned_job(c, w, job_id, lease_id)
            if j["status"] != "leased":
                return {"status": j["status"]}
            c.execute(f"UPDATE inference_jobs SET status='completed', finished_at=?, usage_json=?, {NO_TEXT} WHERE id=?",  # noqa: S608
                      (now(), dumps(usage or loads(j["usage_json"], {})), job_id))
            c.execute("UPDATE workers SET jobs_completed = jobs_completed + 1 WHERE id = ?", (w.id,))
        self._publish(job_id, {"type": "done", "usage": usage or {}, "finish_reason": finish_reason})
        return {"status": "completed", **res}

    def fail(self, w: WorkerIdentity, job_id: str, lease_id: str, error: str, retryable: bool) -> dict[str, Any]:
        with self.db.tx() as c:
            j = self._owned_job(c, w, job_id, lease_id)
            if j["status"] != "leased":
                return {"status": j["status"]}
            c.execute("UPDATE workers SET jobs_failed = jobs_failed + 1 WHERE id = ?", (w.id,))
            if retryable and j["last_seq"] < 0 and j["attempts"] < j["max_attempts"] and not j["cancel_requested"]:
                c.execute("UPDATE inference_jobs SET status='queued', worker_id=NULL, lease_id=NULL,"
                          " lease_expires_at=NULL, error=? WHERE id=?", (error[:500], job_id))
                status = "queued"
            else:
                status = "cancelled" if j["cancel_requested"] else "failed"
                c.execute(f"UPDATE inference_jobs SET status=?, finished_at=?, error=?, {NO_TEXT} WHERE id=?",  # noqa: S608
                          (status, now(), error[:500], job_id))
        if status == "queued":
            self._publish(job_id, {"type": "requeued", "reason": error[:200]})
            with contextlib.suppress(RuntimeError):
                asyncio.get_running_loop().create_task(self._notify_pool(w.pool_id))
        else:
            self._publish(job_id, {"type": "error", "status": status, "error": error[:500],
                                   "started_output": j["last_seq"] >= 0})
        return {"status": status}

    def cancel(self, job_id: str) -> None:
        with self.db.tx() as c:
            j = c.execute("SELECT status FROM inference_jobs WHERE id = ?", (job_id,)).fetchone()
            if j is None:
                return
            c.execute(f"UPDATE inference_jobs SET cancel_requested = 1, {NO_TEXT} WHERE id = ?", (job_id,))  # noqa: S608 - it is not given out again
            if j["status"] == "queued":
                c.execute("UPDATE inference_jobs SET status='cancelled', finished_at=? WHERE id=?", (now(), job_id))
        self._publish(job_id, {"type": "cancel_requested"})

    # -- reaping / recovery ------------------------------------------------------------------
    def _requeue_orphans(self) -> None:
        rows = self.db.query(
            "SELECT j.id FROM inference_jobs j LEFT JOIN workers w ON w.id = j.worker_id"
            " WHERE j.status = 'leased' AND (w.id IS NULL OR w.status != 'active')")
        for r in rows:
            self._expire_lease(r["id"], "worker disconnected or revoked")

    def _expire_lease(self, job_id: str, reason: str) -> None:
        with self.db.tx() as c:
            j = c.execute("SELECT * FROM inference_jobs WHERE id = ?", (job_id,)).fetchone()
            if j is None or j["status"] != "leased":
                return
            if j["last_seq"] < 0 and j["attempts"] < j["max_attempts"] and not j["cancel_requested"] \
                    and j["deadline_at"] > now():
                c.execute("UPDATE inference_jobs SET status='queued', worker_id=NULL, lease_id=NULL,"
                          " lease_expires_at=NULL, error=? WHERE id=?", (reason, job_id))
                ev = {"type": "requeued", "reason": reason}
            else:
                c.execute(f"UPDATE inference_jobs SET status='failed', finished_at=?, error=?, {NO_TEXT} WHERE id=?",  # noqa: S608
                          (now(), reason, job_id))
                ev = {"type": "error", "status": "failed", "error": reason, "started_output": j["last_seq"] >= 0}
            pool = j["pool_id"]
        self._publish(job_id, ev)
        if ev["type"] == "requeued":
            with contextlib.suppress(RuntimeError):
                asyncio.get_running_loop().create_task(self._notify_pool(pool))

    def reap(self) -> dict[str, int]:
        t = now()
        stats = {"stale_workers": 0, "expired_workers": 0, "expired_leases": 0, "expired_jobs": 0}
        stats["stale_workers"] = self.db.execute(
            "UPDATE workers SET status='stale' WHERE status='active' AND last_heartbeat_at < ?",
            (t - self.heartbeat_timeout_s,)).rowcount
        stats["expired_workers"] = self.db.execute(
            "UPDATE workers SET status='expired' WHERE status IN ('active','stale') AND expires_at <= ?",
            (t,)).rowcount
        for r in self.db.query("SELECT id FROM inference_jobs WHERE status='leased' AND lease_expires_at < ?", (t,)):
            self._expire_lease(r["id"], "lease expired (worker stopped responding)")
            stats["expired_leases"] += 1
        self._requeue_orphans()
        for r in self.db.query("SELECT id FROM inference_jobs WHERE status='queued' AND deadline_at <= ?", (t,)):
            self.db.execute(f"UPDATE inference_jobs SET status='expired', finished_at=?, error=?, {NO_TEXT} WHERE id=?",  # noqa: S608
                            (t, "no worker completed the job before its deadline", r["id"]))
            self._publish(r["id"], {"type": "error", "status": "expired",
                                    "error": "no worker available before deadline", "started_output": False})
            stats["expired_jobs"] += 1
        # Bound table growth: drop finished job payloads older than 7 days.
        self.db.execute("DELETE FROM inference_jobs WHERE finished_at IS NOT NULL AND finished_at < ?",
                        (t - 7 * 86400,))
        return stats

    def recover_on_startup(self) -> None:
        """After a restart no subscriber exists for in-flight jobs: fail them visibly."""
        self.db.execute(
            "UPDATE inference_jobs SET status='failed', finished_at=?, error='application restarted'"
            " WHERE status IN ('queued','leased')", (now(),))
        # Also of those that have ended before: up to 0.1.0rc9 their text stayed for a week.
        self.db.execute(f"UPDATE inference_jobs SET {NO_TEXT} WHERE finished_at IS NOT NULL AND request_json != '{{}}'")  # noqa: S608

    def start_reaper(self, interval_s: float = 10.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    with self.db.impatient():
                        self.reap()
                except sqlite3.OperationalError as exc:  # busy or full: the next round is soon
                    log.warning("the state of the workers could not be updated: %s", exc)
                except Exception:
                    log.exception("reaper error")
                await asyncio.sleep(interval_s)

        if self._reaper is None:
            self._reaper = asyncio.get_running_loop().create_task(loop())

    async def aclose(self) -> None:
        if self._reaper:
            self._reaper.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._reaper
            self._reaper = None

    # -- pub/sub ----------------------------------------------------------------------------
    def _publish(self, job_id: str, event: dict[str, Any]) -> None:
        if event["type"] in ("error", "done", "cancel_requested"):
            self._last_checks.pop(job_id, None)
        for q in list(self._subs.get(job_id, [])):
            q.put_nowait(event)

    @contextlib.asynccontextmanager
    async def subscribe(self, job_id: str) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subs[job_id].append(q)
        try:
            yield q
        finally:
            self._subs[job_id].remove(q)
            if not self._subs[job_id]:
                del self._subs[job_id]

    # -- status ------------------------------------------------------------------------------
    def pool_status(self, pool_id: str) -> dict[str, Any]:
        workers = [dict(r) for r in self.db.query(
            "SELECT id, name, status, models_json, capabilities_json, registered_at, last_heartbeat_at, expires_at,"
            " jobs_completed, jobs_failed FROM workers WHERE pool_id = ? ORDER BY registered_at DESC LIMIT 50",
            (pool_id,))]
        for w in workers:
            w["models"] = loads(w.pop("models_json"), [])
            w["capabilities"] = loads(w.pop("capabilities_json"), {})
        jobs = {r["status"]: r["n"] for r in self.db.query(
            "SELECT status, COUNT(*) AS n FROM inference_jobs WHERE pool_id = ? GROUP BY status", (pool_id,))}
        return {"workers": workers, "jobs": jobs,
                "active_workers": sum(1 for w in workers if w["status"] == "active")}

    def active_models(self, pool_id: str) -> list[dict[str, Any]]:
        seen: dict[str, dict[str, Any]] = {}
        for r in self.db.query("SELECT models_json FROM workers WHERE pool_id = ? AND status = 'active'", (pool_id,)):
            for m in loads(r["models_json"], []):
                seen.setdefault(m["id"], m)
        return list(seen.values())
