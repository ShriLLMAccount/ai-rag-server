"""The loop that drives a run: one handler per state in which the application works.

A handler does one bounded thing, stores what came out and changes the state. Handlers never decide for a person: where a
person has to decide, they write an approval request and stop. ``service.py`` continues the run when the decision is made.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import re
import sqlite3
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from ..aio import wait_for
from ..core.redaction import redact
from ..db import Database, dumps, loads, new_id, now
from ..providers.base import (
    NOT_REPEATED,
    ChatRequest,
    ErrorCode,
    GenerationParams,
    Provider,
    ProviderError,
    in_words,
    may_repeat,
    retry_delay,
)
from ..providers.registry import Candidate, ProviderRegistry, RoutingError, RoutingPolicy
from ..retrieval.chunking import estimate_tokens
from ..sandbox.service import ExecutionError, ExecutionService
from ..workers import batch
from ..workspace.patches import PatchError, PatchService
from ..workspace.service import WorkspaceError, WorkspaceService
from . import acceptance, arbiter, diagnosis, evidence, examples, prompts, proposal, strategy, testing
from .author import AcceptanceAuthor, Modules
from .briefing import Briefing
from .budget import Meter
from .context import Built, ContextTooSmall, Part, build, data_block, missing_files, room_for_input
from .protocol import (
    Answer,
    Call,
    names_to_change,
    native_tools,
    parse_answer,
    read_object,
    refusal,
    repeats,
    strip_thinking,
)
from .repomap import Graph, RepoMap, definition, language_of, role_of, search_text, stems
from .states import ACTIVE, STOPPED, TERMINAL, State, StateConflict, event, transition
from .workcopy import CopyError, WorkCopies

log = logging.getLogger("airag.agent")
S = State

MAX_TURNS = 10  # answers of a model within one step
MAX_BAD_ANSWERS = 3  # of them unusable
MAX_RETRIES = 2  # of one request, if the provider says that trying again makes sense
READ_LINES = 400
EVALUATE = 30  # points in one request for a last look; the answer has room for about that many
HOLD_S = 30
_SCHEMA_REFUSED = re.compile(r"schema|response_format|structured|grammar|json|format", re.IGNORECASE)


def _cut(text: str, tokens: int) -> str:
    """A result that fits; the mark at the end of a block of data stays."""
    if estimate_tokens(text) <= tokens:
        return text
    end = "\n(cut)\nDATA>>>" if text.endswith("DATA>>>") else "\n(cut)"
    while estimate_tokens(text) > tokens - 8 and len(text) > 40:
        text = text[: min(len(text) - 20, int(len(text) * (tokens - 8) / estimate_tokens(text)))]
    return text + end


class Stop(Exception):
    """The run cannot continue by itself; ``code`` tells the interface what to offer."""

    def __init__(self, code: str, reason: str, **data: Any) -> None:
        super().__init__(reason)
        self.code, self.reason, self.data = code, reason, data


class Interrupted(Exception):
    """Paused or cancelled while a request was running."""


class Engine:
    def __init__(
        self,
        db: Database,
        *,
        providers: ProviderRegistry,
        workspace: WorkspaceService,
        patches: PatchService,
        executions: ExecutionService,
        copies: WorkCopies,
        repo: RepoMap,
        briefing: Briefing,
        meter: Meter,
        retrieval: Any,
        max_concurrent: int,
        review: Any = None,
    ) -> None:
        self.db = db
        self.req = briefing.req
        self.evidence = evidence.Evidence(db, self.req)
        self.author = AcceptanceAuthor()
        self._content: dict[str, tuple[int, str]] = {}  # fingerprint of the files of a run at one revision, for showing only
        self.providers = providers
        self.ws = workspace
        self.patches = patches
        self.executions = executions
        self.copies = copies
        self.repo = repo
        self.briefing = briefing
        self.meter = meter
        self.retrieval = retrieval
        self.review = review
        self.max_concurrent = max_concurrent
        self._running: dict[str, asyncio.Task[None]] = {}
        self._stop: dict[str, asyncio.Event] = {}
        self._hold: dict[str, float] = {}  # runs whose state could not be stored: not before this time (monotonic)
        self.replayed: set[str] = set()  # runs whose last answer was given before (notebook providers)
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._loop_ref: asyncio.AbstractEventLoop | None = None
        self._since: dict[str, float] = {}  # when the work on the present state began
        self._asked: dict[str, int] = {}  # requests to a notebook since then
        self.live: dict[str, dict[str, Any]] = {}  # what a run is receiving right now (never stored)

    # -- scheduling --------------------------------------------------------------------------------------------------
    def start(self) -> None:
        if self._task is None:
            self._loop_ref = asyncio.get_running_loop()
            self._task = self._loop_ref.create_task(self._loop())

    def _in_loop(self, fn: Callable[[], Any]) -> None:
        """Decisions arrive in worker threads; asyncio objects may only be touched in the loop."""
        if self._loop_ref is not None and not self._loop_ref.is_closed():
            self._loop_ref.call_soon_threadsafe(fn)

    def wake(self) -> None:
        self._in_loop(self._wake.set)

    async def _loop(self) -> None:
        while True:
            self._wake.clear()
            try:
                self.schedule()
            except Exception:
                log.exception("agent scheduler error")
            with contextlib.suppress(TimeoutError):
                await wait_for(self._wake.wait(), timeout=5)

    def schedule(self) -> None:
        """Start waiting runs, oldest first, as far as the limit allows."""
        free = self.max_concurrent - len(self._running)
        if free <= 0:
            return
        marks = ",".join("?" * len(ACTIVE))
        for r in self.db.query(
            f"SELECT id FROM agent_runs WHERE state IN ({marks}) ORDER BY updated_at LIMIT 50",  # noqa: S608
            tuple(sorted(ACTIVE)),
        ):
            if free > 0 and r["id"] not in self._running and self._hold.get(r["id"], 0) <= time.monotonic():
                self._running[r["id"]] = asyncio.get_running_loop().create_task(self.drive(r["id"]))
                free -= 1

    def interrupt(self, run_id: str) -> None:
        if ev := self._stop.get(run_id):
            self._in_loop(ev.set)

    async def aclose(self) -> None:
        tasks = [t for t in (self._task, *self._running.values()) if t is not None]
        self._task = None
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t

    def recover_on_startup(self) -> int:
        """Nothing runs yet. Every step that was in progress has an unknown outcome and is marked as such."""
        n = self._lost_steps("the application was restarted")
        self.copies.remove_orphans()
        return n

    def _lost_steps(self, what: str, run_id: str = "") -> int:
        """Steps that nobody works on any more. ``run_id``: only of this run."""
        where, args = ("status='running' AND run_id=?", (run_id,)) if run_id else ("status='running'", ())
        lost = self.db.query(f"SELECT * FROM agent_steps WHERE {where}", args)  # noqa: S608
        self.db.execute(
            f"UPDATE agent_steps SET status='interrupted', finished_at=?, error=? WHERE {where}",  # noqa: S608
            (now(), what, *args),
        )
        for s in lost:
            run = self.load(s["run_id"])
            if run is None or s["kind"] != "model":
                continue
            self.meter.settle(run["id"], None, s["est_prompt_tokens"] or 0, 0)  # it was sent; nobody knows what it cost
            if run["state"] not in ACTIVE:
                continue
            event(
                self.db,
                run["id"],
                "interrupted",
                f"{what} while {s['provider_id']} was answering",
            )
            cfg = self.providers.get_config(s["provider_id"] or "")
            if cfg is None or cfg.locality != "local":
                # The provider may have done and charged the work already. Only the user decides to ask it again.
                transition(
                    self.db,
                    run,
                    S.PAUSED,
                    code="restarted",
                    reason=f"{what} while {s['provider_id']} was answering. Continue to send the request again",
                )
        return len(lost)

    # -- one run -----------------------------------------------------------------------------------------------------
    def load(self, run_id: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM agent_runs WHERE id=?", (run_id,))
        return dict(r) if r else None

    async def drive(self, run_id: str) -> None:
        self._stop[run_id] = asyncio.Event()
        if (me := asyncio.current_task()) is not None:
            self._running.setdefault(run_id, me)
        handlers: dict[State, Callable[[dict[str, Any]], Any]] = {
            S.CREATED: self._created,
            S.ANALYZING: self._analyzing,
            S.PLANNING: self._planning,
            S.READY: self._ready,
            S.GENERATING: self._work,
            S.REPAIRING: self._work,
            S.TESTING: self._testing,
            S.ANALYZING_FAILURE: self._analyzing_failure,
            S.REVIEWING: self._reviewing,
        }
        try:
            if self._hold.pop(run_id, None) is not None:
                self._lost_steps("the state of the run could not be stored", run_id)
            while True:
                run = self.load(run_id)
                if run is None or run["state"] not in ACTIVE:
                    return
                if run["pause_requested"]:
                    with contextlib.suppress(StateConflict):
                        transition(self.db, run, S.PAUSED, actor="user", code="paused", reason="paused as you asked")
                    return
                self._stop[run_id].clear()  # nothing asks for a stop any more
                self._asked[run_id] = 0
                t0 = self._since[run_id] = time.monotonic()
                try:
                    if run["copy_id"] and run["state"] not in (S.CREATED, S.ANALYZING):
                        await asyncio.to_thread(self.copies.root, run)
                    await handlers[State(run["state"])](run)
                    self._settle_notebook(run_id)
                except (StateConflict, Interrupted):
                    pass  # decided elsewhere; look at the new state
                except Stop as exc:
                    if exc.code not in ("notebook", "budget"):  # after these the same work goes on
                        self._settle_notebook(run_id)
                    with contextlib.suppress(StateConflict):
                        transition(
                            self.db, self.load(run_id) or run, S.BLOCKED, code=exc.code, reason=exc.reason, **exc.data
                        )
                except CopyError as exc:
                    with contextlib.suppress(StateConflict):
                        transition(
                            self.db, self.load(run_id) or run, S.BLOCKED, code="copy_failed", reason=exc.message
                        )
                except Exception as exc:
                    log.exception("agent run %s failed", run_id)
                    with contextlib.suppress(StateConflict):
                        transition(
                            self.db,
                            self.load(run_id) or run,
                            S.BLOCKED,
                            code="internal_error",
                            reason=f"unexpected error in the application: {type(exc).__name__}: {str(exc)[:300]}",
                        )
                finally:
                    if self.load(run_id) is not None:
                        self.meter.add(run_id, active_s=round(time.monotonic() - t0, 3))
        except sqlite3.Error:
            # Not even the stop could be written down (a full disk, for example). The run keeps its last stored state; trying
            # again at once would only fail again, and would ask the model again each time.
            log.exception("the state of agent run %s could not be stored; next attempt in %d s", run_id, HOLD_S)
            self._hold[run_id] = time.monotonic() + HOLD_S
        finally:
            self._running.pop(run_id, None)
            self._stop.pop(run_id, None)
            self._since.pop(run_id, None)
            self._asked.pop(run_id, None)
            self.live.pop(run_id, None)
            try:
                self.close(run_id)
            except Exception:
                log.exception("could not remove the copies of run %s", run_id)
            self.wake()

    # -- steps and events --------------------------------------------------------------------------------------------
    def begin(self, run: dict[str, Any], kind: str, **f: Any) -> str:
        sid = new_id("as_")
        with self.db.tx() as c:
            seq = c.execute("SELECT COALESCE(MAX(seq),0)+1 FROM agent_steps WHERE run_id=?", (run["id"],)).fetchone()[
                0
            ]
            cols = {
                "id": sid,
                "run_id": run["id"],
                "item_id": run["item_id"],
                "seq": seq,
                "phase": run["state"],
                "kind": kind,
                "status": "running",
                "started_at": now(),
                **{k: dumps(v) if k.endswith("_json") else v for k, v in f.items()},
            }
            sql = f"INSERT INTO agent_steps({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})"  # noqa: S608
            c.execute(sql, tuple(cols.values()))
        if kind == "model" and (ids := [i for p in f.get("context_json", {}).get("included", []) if p["kind"] == "memory" for i in p.get("ref", "").split(",") if i]):
            self.briefing.memory.given(ids)
        return sid

    def end(self, step_id: str, status: str, **f: Any) -> None:
        cols = {
            "status": status,
            "finished_at": now(),
            **{k: dumps(v) if k.endswith("_json") else v for k, v in f.items()},
        }
        sql = f"UPDATE agent_steps SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?"  # noqa: S608
        self.db.execute(sql, (*cols.values(), step_id))

    def note(
        self,
        run: dict[str, Any],
        kind: str,
        source: str,
        text: str,
        *,
        item_id: str | None = None,
        status: str = "open",
        **data: Any,
    ) -> str:
        nid, t = new_id("an_"), now()
        self.db.execute(
            "INSERT INTO agent_notes(id, run_id, item_id, kind, source, text, data_json, status, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (nid, run["id"], item_id, kind, source, redact(text)[0][:4000], dumps(data), status, t, t),
        )
        return nid

    def question(self, run: dict[str, Any], item: dict[str, Any], ask: str, *, problem: str = "", text: str = "") -> Stop:
        """The run stops with this until a person has answered."""
        nid = self.note(run, "question", "model", ask, item_id=item["id"], problem=problem or ask)
        return Stop("question", (text or ask)[:1500], note_id=nid)

    def answered(self, run: dict[str, Any], item: dict[str, Any]) -> bool:
        """Was a person asked about this step already?"""
        return bool(self.db.scalar("SELECT COUNT(*) FROM agent_notes WHERE run_id=? AND item_id=? AND kind='question' AND answer!=''", (run["id"], item["id"])))

    def request_approval(
        self,
        run: dict[str, Any],
        kind: str,
        to: State,
        *,
        digest: str,
        subject_id: str | None = None,
        reason: str = "",
        **data: Any,
    ) -> str:
        """Write down what a person has to decide and wait for it."""
        aid = new_id("aa_")
        # A command stays exactly as a person wrote or approved it. If a longer form would show more, it is only offered.
        if (cmd := data.get("command")) and (more := testing.detailed(cmd)) != cmd:
            data["command_hint"] = more
        with self.db.tx() as c:
            c.execute(
                "UPDATE agent_approvals SET status='superseded' WHERE run_id=? AND status='pending'", (run["id"],)
            )
            c.execute(
                "INSERT INTO agent_approvals(id, run_id, item_id, kind, subject_id, digest, data_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (aid, run["id"], run["item_id"], kind, subject_id, digest, dumps(data), now()),
            )
            transition(self.db, run, to, reason=reason, approval_id=aid)
        return aid

    def set_work(self, run: dict[str, Any], **work: Any) -> None:
        self.db.execute("UPDATE agent_runs SET work_json=? WHERE id=?", (dumps(work), run["id"]))
        run["work_json"] = dumps(work)

    def set_result(self, run: dict[str, Any], result: dict[str, Any]) -> None:
        self.db.execute("UPDATE agent_runs SET result_json=? WHERE id=?", (dumps(result), run["id"]))
        run["result_json"] = dumps(result)

    def forget_tests(self, run: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        """The content of the working copy changed: what was measured and reviewed before says nothing about it."""
        for k in ("tests_skipped", "review", "last_verdict", "last_result", "last_execution", "tested_content", "content"):
            result.pop(k, None)
        return result

    def running_s(self, run: dict[str, Any]) -> float:
        """Working time since the present state began; it is only booked when the state ends."""
        return time.monotonic() - self._since.get(run["id"], time.monotonic())

    def classification(self, run: dict[str, Any]) -> str:
        """Looked up for every request: a project can be made stricter while a run exists."""
        return self.db.scalar(
            "SELECT classification FROM projects WHERE id=?", (run["project_id"],), run["classification"]
        )

    # -- models ------------------------------------------------------------------------------------------------------
    def candidate(self, run: dict[str, Any], role: str) -> Candidate:
        """The provider for a role, exactly as configured for the run. Nothing else is ever tried."""
        roles = loads(run["options_json"], {}).get("roles", {})
        chain = [role, prompts.ROLE_FALLBACK.get(role, ""), "default"]
        key = next((k for k in chain if roles.get(k, {}).get("provider_id")), "")
        if not key:
            raise Stop("no_provider", "no model is selected for this run")
        want = roles[key]
        try:
            cand = self.providers.route(
                self.classification(run), RoutingPolicy(provider_id=want["provider_id"], model=want.get("model") or None)
            )[0]
        except RoutingError as exc:
            why = exc.reasons.get(want["provider_id"], exc.message)
            raise Stop(
                "provider", f"{want['provider_id']} cannot be used: {why}", provider_id=want["provider_id"]
            ) from exc
        cand.reason = f"chosen for {prompts.ROLE_NAMES.get(key, 'all roles').lower()}" + (
            "" if key == role else f", also used for {prompts.ROLE_NAMES[role].lower()}"
        )
        return cand

    async def _complete(
        self, cand: Candidate, req: ChatRequest, stop: asyncio.Event, live: dict[str, Any], info: dict[str, Any], timeout: float
    ) -> tuple[str, dict[str, Any]]:
        """One request. An answer that only repeats itself is ended early and treated like one that was cut off."""
        halt, said = asyncio.Event(), ""
        relay = asyncio.ensure_future(stop.wait())
        relay.add_done_callback(lambda _: halt.set())

        def got(text: str) -> None:
            nonlocal said
            said += text
            live["chars"] += len(text)
            if len(said) // 1000 > (len(said) - len(text)) // 1000 and repeats(said):
                info["loop"] = True
                halt.set()

        try:
            return await wait_for(self.providers.complete(cand, req, halt, on_delta=got, info=info), timeout=timeout)
        except ProviderError as exc:
            if exc.code != ErrorCode.CANCELLED or not info.get("loop") or stop.is_set():
                raise
            info["finish_reason"] = "length"
            return said, {}
        finally:
            relay.cancel()

    async def ask(
        self,
        run: dict[str, Any],
        role: str,
        messages: list[dict[str, str]],
        *,
        answer_tokens: int,
        context: dict[str, Any],
        schema: dict[str, Any] | None = None,
        tools: list[str] | None = None,
        temperature: float = 0.1,
    ) -> tuple[str, str]:
        """One question to a model: counted, bounded, recorded. Returns the answer and why it ended. ``tools``: those that the text offers;
        they are described to the provider as well if it wants that."""
        limits = loads(run["budget_json"], {})
        # Files are cleaned where they are read; this is for what a person typed and what a model quoted.
        messages = [m if m["role"] == "system" else {**m, "content": redact(m["content"])[0]} for m in messages]
        cand = self.candidate(run, role)
        p = cand.provider
        est = sum(estimate_tokens(m["content"]) + 4 for m in messages) + self.tool_tokens(cand, tools)
        if schema and p.cfg.locality != "local" and p.accepts_schema(cand.model):  # a local server makes a grammar of it, which costs no room
            est += estimate_tokens(dumps(schema))
        # Some servers cut the beginning of a request that is too long without a word, and with it the rules and the task.
        if est > (most := self._window(cand, limits) - answer_tokens):
            raise ContextTooSmall(est, max(0, most), refused=True)
        context = {**context, "request_tokens": est}
        if p.deferred:
            return self._ask_notebook(run, role, cand, messages, answer_tokens, context, limits)
        self.replayed.discard(run["id"])
        stop = self._stop[run["id"]]
        retries, delay = MAX_RETRIES, 0.0
        while True:
            if stop.is_set():
                raise Interrupted
            cand = self.candidate(run, role)  # again for every attempt: the project may have become stricter while waiting
            p, cls = cand.provider, self.classification(run)
            if why := self.meter.reserve(run["id"], limits, est, self.running_s(run)):
                raise Stop("budget", f"{why}. What was done is kept; raise the limit to continue")
            use_schema = schema if schema and p.accepts_schema(cand.model) else None
            use_tools = native_tools([*tools, "propose_changes"]) if tools and p.accepts_tools(cand.model) else None
            digest = hashlib.sha256(dumps(messages).encode()).hexdigest()[:16]
            step = self.begin(
                run,
                "model",
                role=role,
                provider_id=p.id,
                model=cand.model,
                routing=cand.reason,
                est_prompt_tokens=est,
                context_json={**context, "request_sha256": digest, "schema": bool(use_schema), "tools": bool(use_tools)},
            )
            info: dict[str, Any] = {}
            live = self.live[run["id"]] = {
                "step_id": step,
                "role": role,
                "provider_id": p.id,
                "model": cand.model,
                "since": now(),
                "chars": 0,
            }

            req = ChatRequest(
                messages=messages,
                model=cand.model,
                classification=cls,
                request_id=step,
                purpose="agent",
                ref=f"agent:{run['id']}",
                response_schema=use_schema,
                tools=use_tools,
                described_tools=True,
                params=GenerationParams(max_tokens=answer_tokens, temperature=temperature),
                timeout_s=float(limits["request_timeout_s"]),
            )
            try:
                text, use = await self._complete(cand, req, stop, live, info, limits["request_timeout_s"])
            except TimeoutError:
                self.meter.settle(run["id"], None, est, live["chars"] // 4)
                self.end(step, "failed", error=f"no complete answer within {limits['request_timeout_s']} s")
                raise Stop(
                    "provider_timeout",
                    f"{p.id} gave no complete answer within {limits['request_timeout_s']} seconds",
                    provider_id=p.id,
                ) from None
            except ProviderError as exc:
                self.meter.settle(run["id"], None, est if exc.started_output else 0, live["chars"] // 4)
                if exc.code == ErrorCode.CANCELLED:
                    self.end(step, "cancelled", error="stopped by the user")
                    raise Interrupted from exc
                self.end(step, "failed", error=in_words(exc.code, redact(exc.message)[0][:500]))
                if use_schema and exc.code == ErrorCode.BAD_REQUEST and _SCHEMA_REFUSED.search(exc.message):
                    p.schema_refused.add(cand.model)  # asked for the same in words instead
                    continue
                if use_tools and exc.code == ErrorCode.BAD_REQUEST and "tool" in exc.message.lower():
                    p.tools_refused.add(cand.model)  # the tools are described in the text as well
                    continue
                if exc.code == ErrorCode.CONTEXT_LENGTH:
                    raise ContextTooSmall(est, 0, refused=True) from exc
                # A request that may have been worked on (and perhaps charged) is not sent to a cloud provider again. As after a
                # restart, only a local model is asked again without a decision once an answer has begun.
                again = may_repeat(exc, p.cfg.locality)
                wait = retry_delay(exc) if again else None
                if exc.retryable and not again:
                    exc.message += f" ({NOT_REPEATED})"
                if wait is None or retries <= 0:
                    raise Stop(
                        "rate_limited" if exc.code == ErrorCode.RATE_LIMITED else "provider",
                        f"{p.id}: {exc.message}"[:500],
                        provider_id=p.id,
                        **({"retry_after_s": exc.retry_after_s} if exc.retry_after_s else {}),
                    ) from exc
                retries -= 1
                delay = max(wait, delay * 2)
                with contextlib.suppress(TimeoutError):
                    await wait_for(stop.wait(), timeout=delay)
                continue
            finally:
                self.live.pop(run["id"], None)
            measured = self.meter.settle(run["id"], use, est, estimate_tokens(text))
            self.end(
                step,
                "done",
                output_text=text[:200_000],
                prompt_tokens=measured[0],
                completion_tokens=measured[1],
                detail_json={"finish_reason": info.get("finish_reason", ""), **({"loop": True} if info.get("loop") else {})},
            )
            if tools and self._swallowed(p, cand.model, text, measured[1], str(info.get("finish_reason") or ""), bool(use_tools)):
                event(self.db, run["id"], "tools_declared", f"{cand.model} wrote {measured[1]} tokens, but the server delivered no text; the tools are declared to it from now on", role=role)
                if p.cfg.locality == "cloud":  # the answer that got lost may have been charged; another one is for the user to decide
                    raise Stop("provider", f"{p.id} worked on the request but delivered no text. It probably read the model's calls as its own; they are declared"
                               " to it from now on. Continue to ask again: that is one more request", provider_id=p.id)
                return await self.ask(run, role, messages, answer_tokens=answer_tokens, context=context, schema=schema, tools=tools, temperature=temperature)
            return text, str(info.get("finish_reason") or "stop").lower()

    @staticmethod
    def _swallowed(p: Provider, model: str, text: str, written: int | None, finish: str, declared: bool) -> bool:
        """Some servers read the calls of a model themselves and drop them if the request declared no tools: tokens were written, but no
        text arrives. Then the tools have to be declared. If that does not help either, it was something else."""
        if text.strip() or not written or finish.lower() == "length":
            return False
        if declared and model in p.tools_needed:
            p.tools_refused.add(model)
        if declared or model in p.tools_needed:
            return False
        p.tools_needed.add(model)
        return p.accepts_tools(model)

    def _ask_notebook(
        self,
        run: dict[str, Any],
        role: str,
        cand: Candidate,
        messages: list[dict[str, str]],
        answer_tokens: int,
        context: dict[str, Any],
        limits: dict[str, Any],
    ) -> tuple[str, str]:
        """A provider that a person serves by hand: write a job file, stop, and go on when its result was imported.

        The work of a state then starts again from its beginning. Requests are built from stored facts only, so the same requests
        come out, and those that were answered already get their stored answer.
        """
        p = cand.provider
        params = GenerationParams(max_tokens=answer_tokens, temperature=0.1)
        digest = hashlib.sha256(dumps([messages, p.id, cand.model, answer_tokens]).encode()).hexdigest()[:16]
        step = self.db.one(
            "SELECT * FROM agent_steps WHERE run_id=? AND kind='model' AND status IN ('waiting','answered')"
            " AND json_extract(context_json, '$.request_sha256')=? ORDER BY seq DESC LIMIT 1",
            (run["id"], digest),
        )
        n = self._asked[run["id"]] = self._asked.get(run["id"], 0) + 1
        if step is None:
            # Something that a request is made from (the project memory, for example) changed since the job was written. An
            # answer that a person has fetched is used all the same: it is the n-th request of the same work.
            step = self.db.one(
                "SELECT s.* FROM agent_steps s LEFT JOIN batch_jobs j ON j.id=s.subject_id WHERE s.run_id=? AND s.kind='model'"
                " AND s.status IN ('waiting','answered') AND s.phase=? AND s.item_id IS ? AND s.role=? AND s.provider_id=? AND s.model=?"
                " AND (s.status='answered' OR j.status='imported') ORDER BY s.seq LIMIT 1 OFFSET ?",
                (run["id"], run["state"], run["item_id"], role, p.id, cand.model, n - 1),
            )
        if step is not None and step["status"] == "answered":
            self.replayed.add(run["id"])
            return step["output_text"], loads(step["detail_json"], {}).get("finish_reason", "stop")
        if step is not None:
            job = self.db.one(
                "SELECT j.id, j.status, j.expires_at, m.content, m.usage_json, m.routing_json FROM batch_jobs j"
                " JOIN messages m ON m.id=j.message_id WHERE j.id=?",
                (step["subject_id"],),
            )
            if job is not None and job["status"] == "imported":
                self.replayed.discard(run["id"])
                finish = str(loads(job["routing_json"], {}).get("finish_reason") or "stop").lower()
                est = step["est_prompt_tokens"]
                got = self.meter.settle(
                    run["id"], loads(job["usage_json"], {}), est, estimate_tokens(job["content"])
                )
                self.end(
                    step["id"],
                    "answered",
                    output_text=job["content"][:200_000],
                    prompt_tokens=got[0],
                    completion_tokens=got[1],
                    detail_json={"finish_reason": finish},
                )
                return job["content"], finish
            if job is not None and job["status"] == "exported" and job["expires_at"] > now():
                raise Stop("notebook", "the result of the exported job is not imported yet", job_id=job["id"])
            self.end(step["id"], "failed", error="the job expired before a result was imported")
        est = sum(estimate_tokens(m["content"]) + 4 for m in messages)
        if why := self.meter.reserve(run["id"], limits, est, self.running_s(run)):
            raise Stop("budget", f"{why}. What was done is kept; raise the limit to continue")
        t, cls = now(), self.classification(run)
        with self.db.tx() as c:
            row = c.execute(
                "SELECT id FROM conversations WHERE mode='agent' AND title=? AND owner_id=?",
                (run["id"], run["owner_id"]),
            ).fetchone()
            cid = row["id"] if row else new_id("c_")
            if row is None:  # never listed; it only carries the jobs of this run
                c.execute(
                    "INSERT INTO conversations(id, owner_id, project_id, mode, title, classification, created_at, updated_at)"
                    " VALUES (?,?,?,'agent',?,?,?,?)",
                    (cid, run["owner_id"], run["project_id"], run["id"], cls, t, t),
                )
            mid = new_id("m_")
            c.execute(
                "INSERT INTO messages(id, conversation_id, role, status, provider_id, model, created_at, updated_at)"
                " VALUES (?,?,'assistant','complete',?,?,?,?)",
                (mid, cid, p.id, cand.model, t, t),
            )
            try:
                job = batch.create_job(
                    self.db,
                    owner_id=run["owner_id"],
                    conversation_id=cid,
                    message_id=mid,
                    provider_id=p.id,
                    model=cand.model,
                    messages=messages,
                    params=params.to_dict(),
                    classification=cls,
                    ttl_hours=float(p.cfg.config.get("export_ttl_hours", 24)),
                )
            except batch.BatchError as exc:
                raise Stop("provider", exc.message, provider_id=p.id) from exc
            self.begin(
                run,
                "model",
                status="waiting",
                role=role,
                provider_id=p.id,
                model=cand.model,
                routing=cand.reason,
                subject_id=job["job_id"],
                est_prompt_tokens=est,
                context_json={**context, "request_sha256": digest, "schema": False},
            )
        raise Stop(
            "notebook",
            f"{p.id} is served by hand: run the prepared job in your notebook and import its result",
            job_id=job["job_id"],
        )

    def _settle_notebook(self, run_id: str) -> None:
        """A state's work is over: its answers are not used again, and jobs that nobody needs any more cannot be imported."""
        with self.db.tx() as c:
            c.execute("UPDATE agent_steps SET status='done' WHERE run_id=? AND status='answered'", (run_id,))
            c.execute(
                "UPDATE batch_jobs SET status='cancelled' WHERE status='exported' AND id IN"
                " (SELECT subject_id FROM agent_steps WHERE run_id=? AND status='waiting')",
                (run_id,),
            )
            c.execute(
                "UPDATE agent_steps SET status='cancelled', error='not needed any more', finished_at=? WHERE run_id=? AND status='waiting'",
                (now(), run_id),
            )

    def window(self, run: dict[str, Any], role: str) -> tuple[int, int]:
        """Estimated tokens for the input and for the answer of one request."""
        limits = loads(run["budget_json"], {})
        return room_for_input(self._window(self.candidate(run, role), limits), limits["answer_tokens"])

    @staticmethod
    def _window(cand: Candidate, limits: dict[str, Any]) -> int:
        size = cand.provider.context_window(cand.model)
        return min(size, limits["context_tokens"]) if limits["context_tokens"] else size

    @staticmethod
    def tool_tokens(cand: Candidate, tools: list[str] | None) -> int:
        """What the descriptions of the tools take from the room if the provider gets them in its own form."""
        if not tools or cand.provider.deferred or not cand.provider.accepts_tools(cand.model):
            return 0
        return estimate_tokens(dumps(native_tools([*tools, "propose_changes"])))

    # -- handlers ----------------------------------------------------------------------------------------------------
    async def _created(self, run: dict[str, Any]) -> None:
        transition(self.db, run, S.ANALYZING, reason="copying the project and reading its structure")

    async def _analyzing(self, run: dict[str, Any]) -> None:
        step = self.begin(run, "copy")
        try:
            facts = await asyncio.to_thread(self.copies.create, run)
            await asyncio.to_thread(self.repo.update, run["project_id"])
            await asyncio.to_thread(self.repo.copy_from, run["project_id"], run["copy_id"])
            facts["map"] = await asyncio.to_thread(self.repo.update, run["copy_id"])
        except (CopyError, WorkspaceError) as exc:
            self.end(step, "failed", error=exc.message)
            raise Stop("copy_failed", exc.message) from exc
        opts = loads(run["options_json"], {})
        if not opts.get("test_command"):
            paths = [f["path"] for f in self.repo.files(run["copy_id"])]
            await asyncio.to_thread(self.briefing.refresh_memory, run["project_id"])
            opts["suggested_command"] = self.briefing.memory.test_command(
                run["project_id"]
            ) or testing.suggest_command(paths, lambda p: self.briefing.text_of(run["copy_id"], p) or "")
            self.db.execute("UPDATE agent_runs SET options_json=? WHERE id=?", (dumps(opts), run["id"]))
            run["options_json"] = dumps(opts)
        self.end(step, "done", detail_json=facts)
        transition(
            self.db, run, S.PLANNING, reason=f"{facts['files']} files copied", left_out=facts["left_out_count"]
        )

    async def _planning(self, run: dict[str, Any]) -> None:
        opts = loads(run["options_json"], {})
        if run["kind"] == "review":  # nothing is written; the approval is about who receives which files
            self._propose_plan(run, self._review_plan(run, opts), source="app", reason="a review changes no file")
            return
        how = await asyncio.to_thread(self._choose, run, opts)
        if not how["plan"]:
            plan = self._with_tests(run, self._simple_plan(run), opts, how)
            self._propose_plan(run, plan, source="app", reason="one step" + (", as you asked" if opts.get("skip_planning") else f" ({how['name']})"))
            return
        room, answer = self.window(run, "planner")
        known = {f["path"] for f in self.repo.files(run["copy_id"])}
        system = prompts.system(
            "planner", rules=self.briefing.rules(run, opts, repair=False)
        )
        sys_tokens = estimate_tokens(system) + 20
        shrink, problems, talk, unseen = 1.0, [], [], ""
        plan: dict[str, Any] | None = None
        for _attempt in range(MAX_BAD_ANSWERS):
            try:
                parts = await asyncio.to_thread(self.briefing.for_plan, run, opts, int(room * shrink) - sys_tokens)
                built = build(
                    parts, int(room * shrink) - sys_tokens - sum(estimate_tokens(m["content"]) for m in talk)
                )
                unseen = self._spec_note(run, built, "the plan")
                text, finish = await self.ask(
                    run,
                    "planner",
                    [{"role": "system", "content": system}, {"role": "user", "content": built.text}, *talk],
                    answer_tokens=min(answer, 3000),
                    context=built.manifest(),
                    schema=prompts.PLAN_SCHEMA,
                )
            except ContextTooSmall as exc:
                if shrink < 0.5 or not exc.refused and not talk:  # the task itself does not fit
                    raise Stop("context_too_small", exc.message) from exc
                shrink *= 0.6
                talk = []
                continue
            value, problems = read_object(text, prompts.PLAN_SCHEMA, prompts.tidy_plan)
            if value is not None:
                plan, problems = self._check_plan(value, known, opts)
                if plan is not None:
                    break
            if finish == "length":
                problems.append("the answer was cut off; use fewer words")
            talk = [
                {"role": "assistant", "content": strip_thinking(text)[:1500] or "(empty)"},
                {
                    "role": "user",
                    "content": "This plan cannot be used: "
                    + "; ".join(problems[:6])
                    + ". Answer again with the corrected JSON object only.",
                },
            ]
        if plan is None:
            self.note(
                run,
                "decision",
                "app",
                "No usable plan was received (" + "; ".join(problems[:3]) + "). One single step is proposed instead.",
            )
            self._propose_plan(
                run,
                self._with_tests(run, self._simple_plan(run), opts, how),
                source="app",
                reason="the model gave no usable plan; one single step is proposed",
            )
            return
        plan = self._with_named_files(run, plan, opts)
        self._propose_plan(run, self._with_tests(run, plan, opts, how), source="model", reason="", unseen=unseen)

    def _choose(self, run: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        """How thoroughly this run works. Chosen once; a different plan does not choose anew."""
        how = loads(run["strategy_json"], {})
        if "plan" in how:
            return how
        rows, graph = self.req.active(run["id"]), self.repo.graph(run["copy_id"])
        task = f"{run['request_text']}\n{run['spec_text']}"
        source = [p for p, r in graph.role.items() if r == "source"]
        facts = strategy.Facts(
            kind=run["kind"],
            behaviour=sum(r["type"] in ("functional", "performance") for r in rows),
            others=sum(r["type"] not in ("functional", "performance") for r in rows),
            chars=len(re.sub(r"^(```+|~~~+).*?^\1", "", task, flags=re.S | re.M)),  # a log or an example makes a task long, but not large
            files_named=sum(1 for p in source if p in task and re.search(rf"(?<![\w./-]){re.escape(p)}(?![\w/-])", task)),
            examples=sum(len(examples.find(r["text"])) for r in rows),
            python=not source or any(p.endswith(".py") for p in source),
        )
        how = strategy.decide(how.get("asked", "standard"), opts.get("plan", "auto"), opts.get("acceptance_tests", "auto"), facts)
        self.set_strategy(run, how)
        event(self.db, run["id"], "strategy", f"{how['name']}: {'; '.join(how['why'])}" if how["asked"] == "auto" else f"{how['name']}, as you asked")
        return how

    def set_strategy(self, run: dict[str, Any], how: dict[str, Any]) -> None:
        self.db.execute("UPDATE agent_runs SET strategy_json=? WHERE id=?", (dumps(how), run["id"]))
        run["strategy_json"] = dumps(how)

    def _assign(self, run: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
        """Which step is for which requirement. A requirement that the plan forgot goes to the step that shares most words with it, so
        that none gets lost between the task and the steps."""
        rows = self.req.active(run["id"])
        steps = [{**s, "covers": [k for k in dict.fromkeys(s.get("covers") or []) if any(r["key"] == k for r in rows)]} for s in plan["steps"]]
        if not rows or not steps:
            return {**plan, "steps": steps}
        have = {k for s in steps if s["kind"] != "acceptance" for k in s["covers"]}
        lost = []
        for r in rows:
            if r["key"] in have:
                continue
            kinds = {"testing": ("tests", "code"), "docs": ("docs", "code")}.get(r["type"], ("code", "docs", "tests"))
            fits = next((c for k in kinds if (c := [s for s in steps if s["kind"] == k])), steps)
            words = stems(r["text"])
            best = max(fits, key=lambda s: (len(words & stems(f"{s['title']} {s['description']} {' '.join(s['files'])}")), steps.index(s)))
            best["covers"].append(r["key"])
            lost.append(r["key"])
        for s in steps:
            s["covers"].sort(key=lambda k: int(k[1:]))
        return {**plan, "steps": steps, **({"assigned": lost} if lost and plan.get("source") != "app" and len(steps) > 1 else {})}

    def _with_tests(self, run: dict[str, Any], plan: dict[str, Any], opts: dict[str, Any], how: dict[str, Any]) -> dict[str, Any]:
        """Tests from the task come first, as a step of their own. Without them, a plan without tests gets a last step that writes some:
        otherwise a wrong change passes, because no test looks at what is new."""
        plan = {**plan, "steps": [s for s in plan["steps"] if s["kind"] != "acceptance"]}
        if how["tests"] != "none" and any(s["kind"] == "code" for s in plan["steps"]) and len(plan["steps"]) < 12 and self.author.keys(self, run):
            graph = self.repo.graph(run["copy_id"])
            path = acceptance.file_name(run["title"], list(graph.role), graph.role)
            if not proposal.Boundaries(opts.get("allowed_paths", []), opts.get("protected_paths", [])).problem(path):
                first = {
                    "title": "Tests from the task" if how["tests"] == "written" else "Examples of the task as tests",
                    "description": "Written before the change, from the task and the present code only.",
                    "kind": "acceptance",
                    "files": [path],
                    "covers": self.author.keys(self, run),
                    "depends_on": [],
                }
                steps = [{**s, "depends_on": [d + 1 for d in s["depends_on"]]} for s in plan["steps"]]
                plan = {**plan, "steps": [first, *steps]}
                # Tests that the task itself asks for in a certain file still have to be written there.
                if not any(r["type"] == "testing" and re.search(r"[\w/-]+\.\w{1,4}\b", r["text"]) for r in self.req.active(run["id"])):
                    return plan
        return self._with_test_step(run, plan, opts)

    def _with_test_step(self, run: dict[str, Any], plan: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        steps, graph = plan["steps"], self.repo.graph(run["copy_id"])
        code = [f for s in steps if s["kind"] == "code" for f in s["files"] if role_of(f, language_of(f)) == "source"]
        if not code and any(s["kind"] == "code" and not s["files"] for s in steps):
            code = [p for p, _, _ in graph.rank(run["request_text"]) if graph.role[p] == "source"][:1]
        if (
            not opts.get("add_tests")
            or run["kind"] not in ("feature", "bugfix")
            or not code
            or len(steps) >= 12
            or any(s["kind"] == "tests" or any(role_of(f, language_of(f)) == "test" for f in s["files"]) for s in steps)
        ):
            return plan
        found = [t for f in code for t in graph.tests_for(f)][:1]
        if not found:  # only for Python it is clear how a new test file has to look
            py = next((f for f in code if f.endswith(".py")), "")
            if not py:
                return plan
            there = [p for p, r in graph.role.items() if r == "test" and p.rsplit("/", 1)[-1].startswith("test_")]
            folder = min((p.rpartition("/")[0] for p in there), key=len, default="tests")
            stem = py.rsplit("/", 1)[-1].removesuffix(".py").strip("_")
            found = [f"{folder}/test_{stem}.py".lstrip("/")]
        if proposal.Boundaries(opts.get("allowed_paths", []), opts.get("protected_paths", [])).problem(found[0]):
            return plan
        step = {
            "title": "Test what was asked for",
            "description": prompts.TEST_STEP,
            "kind": "tests",
            "files": found,
            "depends_on": [n for n, s in enumerate(steps, 1) if s["kind"] == "code"],
        }
        return {**plan, "steps": [*steps, step], "tests_added": True}

    def _simple_plan(self, run: dict[str, Any]) -> dict[str, Any]:
        kind = {"tests": "tests", "docs": "docs"}.get(run["kind"], "code")
        opts = loads(run["options_json"], {})
        title = " ".join(run["title"].split())[:120]
        return {
            "understanding": "",
            "steps": [
                {
                    "title": title,
                    "description": "",
                    "kind": kind,
                    "files": opts.get("files", []),
                    "depends_on": [],
                }
            ],
            "acceptance": [],
            "assumptions": [],
            "questions": [],
        }

    def _review_plan(self, run: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        files = opts.get("files") or [p for p, _, _ in self.repo.graph(run["copy_id"]).rank(run["request_text"])]
        self.db.execute(
            "UPDATE agent_runs SET options_json=? WHERE id=?", (dumps({**opts, "files": files}), run["id"])
        )
        who = ", ".join(
            sorted({" / ".join(x for x in (r["provider_id"], r.get("model")) if x) for r in opts["review"]["reviewers"]})
        )
        text = f"{who} will read these files and report what they find: {', '.join(files) or 'none'}. No file is changed."
        return {"understanding": text, "steps": [], "acceptance": [], "assumptions": [], "questions": []}

    def _check_plan(
        self, value: dict[str, Any], known: set[str], opts: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str]]:
        """A plan that can be carried out: dependencies point backwards, files are inside the agreed area."""
        problems: list[str] = []
        bounds = proposal.Boundaries(opts.get("allowed_paths", []), opts.get("protected_paths", []))
        for n, s in enumerate(value["steps"], 1):
            bad = [d for d in s.get("depends_on", []) if d >= n]
            if bad:
                problems.append(f"step {n} depends on step {bad[0]}, which does not come before it")
            files = []
            for f in s["files"]:
                f = f.strip().removeprefix("./").strip("/")
                if not f or ".." in f.split("/"):
                    continue
                if why := bounds.problem(f):
                    if f not in known:
                        problems.append(f"step {n}: {why}")
                    continue  # listed for reading, perhaps; it cannot be changed in any case
                files.append(f)
            s["files"] = files
            s.setdefault("depends_on", [])
        return (None, problems) if problems else (value, [])

    def _with_named_files(self, run: dict[str, Any], plan: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        """A step that says "update `csvio.dumps`" but does not list the file would tell the model to leave that file alone."""
        bounds = proposal.Boundaries(opts.get("allowed_paths", []), opts.get("protected_paths", []))
        steps = [dict(s) for s in plan["steps"]]
        listed = {f for s in steps for f in s["files"]}
        for s in steps:
            if s["kind"] == "code" and s["files"]:
                there = [self.repo.locate(run["copy_id"], n) for n in names_to_change(f"{s['title']}\n{s['description']}")]
                more = dict.fromkeys(d[0] for d in there if d and d[0] not in listed and not bounds.problem(d[0]))
                s["files"] = [*s["files"], *more]
        return {**plan, "steps": steps}

    def _propose_plan(
        self, run: dict[str, Any], plan: dict[str, Any], *, source: str, reason: str, unseen: str = ""
    ) -> None:
        plan = self._assign(run, {**plan, "source": source})
        with self.db.tx() as c:
            c.execute("UPDATE agent_runs SET plan_json=? WHERE id=?", (dumps(plan), run["id"]))
            c.execute(
                "DELETE FROM agent_notes WHERE run_id=? AND kind IN ('assumption','question') AND source='model' AND answer=''",
                (run["id"],),
            )
            for a in plan.get("assumptions", []):
                self.note(run, "assumption", "model", a)
            for q in plan.get("questions", []):
                self.note(run, "question", "model", q)
            opts = loads(run["options_json"], {})
            self.request_approval(
                run,
                "plan",
                S.AWAITING_PLAN_APPROVAL,
                digest=self.plan_digest(run["id"], plan),
                reason=reason,
                command=opts.get("test_command") or opts.get("suggested_command", ""),
                can_execute=self.executions.enabled,
                spec_unseen=unseen,
            )

    def seal(self, run_id: str, digest: str) -> str:
        """What a person decides on: the change (its digest) and the points of the task as they stand next to it."""
        points = self.req.digest_part(run_id)
        return digest if points == "[]" else hashlib.sha256(f"{digest}\0{points}".encode()).hexdigest()

    def plan_digest(self, run_id: str, plan: dict[str, Any]) -> str:
        """A person approves the steps together with the list of requirements that they are for."""
        return hashlib.sha256(f"{dumps(plan)}\0{self.req.digest_part(run_id)}".encode()).hexdigest()

    async def _ready(self, run: dict[str, Any]) -> None:
        items = [
            dict(r) for r in self.db.query("SELECT * FROM agent_items WHERE run_id=? ORDER BY seq", (run["id"],))
        ]
        done = {i["key"] for i in items if i["status"] in ("verified", "unverified", "skipped")}
        for i in items:
            if i["status"] in ("pending", "active", "failed") and set(loads(i["depends_json"], [])) <= done:
                self.db.execute("UPDATE agent_items SET status='active', updated_at=? WHERE id=?", (now(), i["id"]))
                transition(self.db, run, S.GENERATING, reason=i["title"], item_id=i["id"])
                return
        if any(i["status"] in ("pending", "active", "failed") for i in items):
            raise Stop("dependencies", "the remaining steps depend on steps that were not completed")
        result: dict[str, Any] = loads(run["result_json"], {})
        changed = await asyncio.to_thread(self.total_changes, run)
        opts = loads(run["options_json"], {})
        if changed and self.executions.enabled and not result.get("tests_skipped"):
            command = await asyncio.to_thread(self.offered_command, run, opts)
            content = await asyncio.to_thread(self.copies.fingerprint, run)
            tested = bool(result.get("last_result")) and result.get("tested_content") == content
            if result.get("last_result") and not tested:  # another content (or stored by a version that did not note it)
                kept = {k: v for k, v in result.items() if k == "tests_skipped"}
                self.set_result(run, result := self.forget_tests(run, result) | kept)
            verdict = result.get("last_verdict") or {}
            if tested and verdict.get("passed") and not verdict.get("strict"):
                # A step in the middle was tested and nothing changed after it. Now it counts as the last one, so failures from
                # before the change matter as well.
                last = testing.Result.from_dict(result["last_result"])
                assert last is not None
                with self.db.tx():
                    again = self._evaluate(run, last, changed, content, result.get("last_execution"), final=True)
                    if not again.passed and (item_id := self._last_item(run)):
                        self._not_passed(run, item_id, last, again, result.get("last_execution"))
                        return
            elif command and not tested:
                self.ask_to_run(
                    run,
                    command,
                    "final",
                    reason="all steps are done; the complete change has not been tested in this form",
                )
                return
        await asyncio.to_thread(self.look_up, run, changed)
        if (
            opts.get("review", {}).get("enabled")
            and not result.get("review")
            and (changed or run["kind"] == "review")
            or changed
            and await asyncio.to_thread(self.to_inspect, run)
        ):
            transition(self.db, run, S.REVIEWING, reason="a last look at the complete change", item_id=None)
            return
        self.ask_final(run, changed)

    @staticmethod
    def command_of(opts: dict[str, Any]) -> str:
        """What is offered as the test command. An empty one that the user chose stays empty."""
        return opts["test_command"] if opts.get("no_command") else opts.get("test_command") or opts.get("suggested_command", "")

    def offered_command(self, run: dict[str, Any], opts: dict[str, Any], edits: dict[str, str | None] | None = None) -> str:
        """As ``command_of``; for a project without a command at the start, one that fits the tests which the change brings."""
        command = self.command_of(opts)
        if command or opts.get("no_command"):
            return command
        new, copy = edits or {}, run["copy_id"]
        paths = {f["path"] for f in self.repo.files(copy)} | {p for p, text in new.items() if text is not None}
        return testing.suggest_command(sorted(paths), lambda p: new.get(p) or self.briefing.text_of(copy, p) or "")

    def ask_to_run(self, run: dict[str, Any], command: str, purpose: str, *, reason: str = "") -> None:
        digest = hashlib.sha256(f"{command}\0{self.copies.fingerprint(run)}".encode()).hexdigest()
        with self.db.tx():
            self.set_work(run)
            self.request_approval(
                run,
                "execution",
                S.AWAITING_EXECUTION_APPROVAL,
                digest=digest,
                reason=reason,
                command=command,
                purpose=purpose,
                also_without=purpose in ("step", "final") and self.unproven(run),
            )

    # -- requirements ------------------------------------------------------------------------------------------------
    def content(self, run: dict[str, Any]) -> str:
        """Fingerprint of the files as they are, for showing what is current. Decisions never rely on this remembered value."""
        if not run["copy_id"] or loads(run["work_json"], {}).get("closed"):
            return str(loads(run["result_json"], {}).get("content", ""))
        known = self._content.get(run["id"])
        if known is None or known[0] != run["rev"]:
            try:
                known = run["rev"], self.copies.fingerprint(run)
            except CopyError:
                return ""
            self._content[run["id"]] = known
            while len(self._content) > 200:
                self._content.pop(next(iter(self._content)))
        return known[1]

    def changed_paths(self, run: dict[str, Any]) -> list[str]:
        """For showing: files that differ from the project at the start of the run."""
        key = f"{run['id']}:changed"
        known = self._content.get(key)
        if known is None or known[0] != run["rev"]:
            try:
                known = run["rev"], "\n".join(c["path"] for c in self.total_changes(run)) if run["copy_id"] else ""
            except CopyError:
                return []
            self._content[key] = known
        return known[1].split("\n") if known[1] else []

    def look_up(self, run: dict[str, Any], changed: list[dict[str, Any]], result: testing.Result | None = None) -> None:
        """What the application can see for itself about requirements: which files changed, new imports, new tests."""
        if not changed or not self.req.rows(run["id"]):
            return
        self.repo.update(run["copy_id"])
        content = self.copies.fingerprint(run)
        stored = loads(run["result_json"], {})
        if result is None and stored.get("tested_content") == content:
            result = testing.Result.from_dict(stored.get("last_result"))
        known = {m.lstrip("/").split(".")[0] for r in self.db.query("SELECT imports_json FROM repo_files WHERE project_id=? AND language='python'", (run["project_id"],)) for m in loads(r["imports_json"], [])}
        inside = {part for r in self.repo.files(run["copy_id"]) for part in r["path"].removesuffix(".py").split("/")}
        # A test that imports the program with which the approved command runs the tests brings nothing new into the project.
        runs_with = {"pytest"} if re.search(r"\bpytest\b", self.command_of(loads(run["options_json"], {}))) else set()
        self.evidence.look_up(run, changed, content, project_imports=known | inside | runs_with, tested=result)

    def to_inspect(self, run: dict[str, Any]) -> list[str]:
        """Requirements that no test shows and that were not looked at in this content yet. Empty unless the run works thoroughly."""
        if not loads(run["strategy_json"], {}).get("inspect"):
            return []
        content = self.copies.fingerprint(run)
        table = self.evidence.table(run, content)
        return [
            r["key"]
            for r in table
            if r["state"] in ("implemented", "weak", "indirect", "look")
            and not any(e["kind"] == "inspection" and e["current"] for e in r["evidence"])
        ]

    async def _inspect(self, run: dict[str, Any], changes: list[dict[str, Any]], keys: list[str]) -> None:
        """A model looks for these points in the finished change. It has to quote the line; its opinion is shown, but verifies nothing."""
        opts, content = loads(run["options_json"], {}), await asyncio.to_thread(self.copies.fingerprint, run)
        room, answer = self.window(run, "evaluator")
        system = prompts.evaluation_system()
        size = room - prompts.tokens(system)
        said: dict[str, dict[str, Any]] = {}
        unseen: set[str] = set()
        for some in (keys[i : i + EVALUATE] for i in range(0, len(keys), EVALUATE)):
            try:
                built = build(self.briefing.for_evaluation(run, opts, size, changes=changes, keys=some), size)
                text, _ = await self.ask(
                    run,
                    "evaluator",
                    [{"role": "system", "content": system}, {"role": "user", "content": built.text}],
                    answer_tokens=min(answer, 2500),
                    context=built.manifest(),
                    schema=prompts.EVALUATION_SCHEMA,
                )
                unseen |= set(missing_files(built))
                value, _ = read_object(text, prompts.EVALUATION_SCHEMA)
                said |= {k: p for p in (value or {}).get("points", []) if (k := p["requirement"].strip("[] ")) in some}
            except ContextTooSmall:
                pass
            except Stop as exc:
                if exc.code != "budget":
                    raise
                event(self.db, run["id"], "not_inspected", exc.reason)
                break
        cand = self.candidate(run, "evaluator")
        new = {c["path"]: c["new"] or "" for c in changes}
        for k in keys:
            p = said.get(k)
            if p is None:
                self.evidence.inspected(run, k, "missing", "it gave no usable answer about this point", content, cand.model)
                continue
            line = " ".join(str(p.get("line", "")).split())
            where = [path for path, t in new.items() if line and line in " ".join(t.split())]
            if p["verdict"] == "done" and not where:
                self.evidence.inspected(run, k, "missing", f"it says that this is done, but quotes nothing that is in the change: {p['reason']}", content, cand.model)
            else:
                outcome = {"done": "supports", "missing": "missing" if unseen else "contradicts"}.get(p["verdict"], "missing")
                if unseen and p["verdict"] != "done":  # whoever does not see a file cannot say that something is missing
                    p = {**p, "reason": f"{p['reason']} (It did not see {', '.join(sorted(unseen)[:4])}, for which there was no room.)"}
                self.evidence.inspected(run, k, outcome, f"{p['verdict']}: {p['reason']}" + (f" ({where[0]}: {line[:200]})" if where else ""), content, cand.model)

    # -- the total change --------------------------------------------------------------------------------------------
    def total_changes(self, run: dict[str, Any]) -> list[dict[str, Any]]:
        """Every file changed by approved patches: its original and its present text."""
        out, closed = [], bool(loads(run["work_json"], {}).get("closed"))
        if closed and loads(run["work_json"], {}).get("content_missing"):
            raise CopyError("the change of this run was not kept: its working copy was missing when it ended")
        if not closed:
            self.copies.root(run)
        for r in self.db.query(
            "SELECT path, content, result, sha256 FROM agent_base_files WHERE run_id=? AND content IS NOT NULL ORDER BY path",
            (run["id"],),
        ):
            old = r["content"] if r["sha256"] else None  # no hash: the file did not exist
            new = r["result"] if closed else self.briefing.text_of(run["copy_id"], r["path"])
            if old != new:
                out.append({"path": r["path"], "old": old, "new": new, "base_sha256": r["sha256"] or None})
        return out

    @staticmethod
    def digest_of(changes: list[dict[str, Any]]) -> str:
        return hashlib.sha256(dumps([[c["path"], c["base_sha256"], c["new"]] for c in changes]).encode()).hexdigest()

    def ask_final(self, run: dict[str, Any], changed: list[dict[str, Any]]) -> None:
        if not changed and run["kind"] != "review":
            self.note(run, "decision", "app", "The run ended without a change to any file.")
        result = loads(run["result_json"], {})
        self.set_result(run, {**result, "content": self.copies.fingerprint(run)})
        self.request_approval(
            run,
            "final",
            S.AWAITING_FINAL_APPROVAL,
            digest=self.seal(run["id"], self.digest_of(changed)),
            files=[
                {
                    "path": c["path"],
                    "op": "create" if c["old"] is None else "delete" if c["new"] is None else "modify",
                }
                for c in changed
            ],
        )

    # -- writing a change ----------------------------------------------------------------------------------------------
    def _item(self, run: dict[str, Any]) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM agent_items WHERE id=?", (run["item_id"],))
        if r is None:
            raise Stop("internal_error", "the current step no longer exists")
        return dict(r)

    async def _work(self, run: dict[str, Any]) -> None:
        opts, limits = loads(run["options_json"], {}), loads(run["budget_json"], {})
        item = self._item(run)
        repair = run["state"] == S.REPAIRING
        seen_before = loads(item["evidence_json"], {})
        result = testing.Result.from_dict(seen_before.get("result")) if repair else None
        verdict = testing.Verdict(**seen_before["verdict"]) if repair and seen_before.get("verdict") else None
        if repair and result is not None and (tests := loads(run["work_json"], {}).get("recheck")):
            await self.author.recheck(self, run, item, result, tests, str(loads(run["work_json"], {}).get("said") or ""))
            return
        if item["role"] == "acceptance_author":
            if not repair:
                await self.author.write(self, run, item, loads(run["strategy_json"], {}))
                return
            with self.db.tx() as c:
                c.execute("UPDATE agent_items SET status='verified', updated_at=? WHERE id=?", (now(), item["id"]))
                transition(self.db, run, S.READY, reason="the tests stay as they are", item_id=None)
            return
        role = "repairer" if repair else item["role"]
        room, answer = self.window(run, role)
        finding = (seen_before.get("finding") or {}).get("text", "") if repair else ""
        await asyncio.to_thread(self.repo.update, run["copy_id"])
        graph = self.repo.graph(run["copy_id"])
        known = set(graph.role)
        targets = self.briefing.targets(run, item, graph)
        whole = (
            opts.get("edit_format") == "whole"
            or opts.get("edit_format") != "blocks"
            and self._small(run, targets, answer)
        )
        # A request for a file would cost a person one more round through the notebook.
        ask = limits["max_tool_calls"] > 0 and not self.candidate(run, role).provider.deferred
        tools = [*(prompts.READ_TOOLS if ask else []), *prompts.END_TOOLS]
        if repair:  # it was tested and failed: "nothing to do" is no answer
            tools = [t for t in tools if t != "report_done"] + (["read_test_result"] if ask else [])
            unknown = self.briefing.unknown(run, item, verdict)
            failing = {t for i, t in self.evidence.ours(run["id"], result).items() if not unknown(i)} if result else set()
            sure = self.confirmed(run, result) & failing if result else set()
            rest, mine = failing - sure, {t for t in failing if self._given(run, t)}
            if self._undecided(run, rest):
                tools.append("report_wrong_test")

            def names(tests: set[str]) -> str:
                return ", ".join(sorted(t.split("::")[-1] for t in tests)[:5])

            if sure and sure == mine:
                finding += f" The user wrote or kept {names(sure)}, or the task gives it word for word: it demands what the task says."
            elif sure and not rest:
                finding += " The failing test was compared with the task once more: it demands what the task says."
            elif sure:
                finding += f" These demand what the task says: {names(sure)}."
            if rest and result:
                ours, looked = self.evidence.ours(run["id"], result), self._looked(run, result)
                part = [f"{t.split('::')[-1]} ({c})" for i, t in ours.items() if t in rest for c, v in looked.get(i, []) if c and v == arbiter.PROGRAM]
                if part:
                    finding += f" The task demands what these expect: {', '.join(part[:5])}."
                finding += f" Nobody has confirmed {names(rest)}{' as a whole' if part else ''}: a model wrote it from the task, and it can be wrong. Follow the task, and do not bend the program for it."
            finding = finding.strip()
        spec_cut = bool(run["spec_text"])
        shrink = 1.0
        while True:
            offered = [*tools, "read_spec"] if spec_cut and ask else tools
            system = prompts.system(
                role,
                tools=offered,
                whole_files=whole,
                rules=self.briefing.rules(run, opts, repair=repair, tools=offered),
                example=prompts.example_path(targets, self._named(item), known),
            )
            size = int(room * shrink) - estimate_tokens(system) - 20 - self.tool_tokens(self.candidate(run, role), offered)
            try:
                parts, targets = await asyncio.to_thread(
                    self.briefing.for_work,
                    run,
                    opts,
                    item,
                    size,
                    result=result,
                    verdict=verdict,
                    finding=finding,
                    tools=offered,
                )
                built = build(parts, size)
            except ContextTooSmall as exc:
                raise Stop("context_too_small", exc.message) from exc
            seen = {p.ref for p in built.included if p.kind == "file" and p.mode == "complete"}
            if whole and any(p in known and p not in seen for p in targets):
                whole = False  # nobody can write a file as a whole of which only a part is shown
                continue
            if spec_cut and not self._spec_note(run, built, f"step {item['seq']}"):
                spec_cut = False
                continue
            if ask and not repair and any(t in tools for t in prompts.READ_TOOLS) and self._all_shown(run, seen):
                tools = [t for t in tools if t not in prompts.READ_TOOLS]  # there is nothing else to read
                continue
            try:
                await self._converse(
                    run, item, role, system, built, parts, targets, answer=answer, size=size, tools=offered, known=known | set(self._named(item)), graph=graph
                )
                return
            except ContextTooSmall as exc:  # the provider counted differently
                shrink *= 0.6
                if shrink < 0.2:
                    raise Stop(
                        "context_too_small", "the provider refused even a much shorter request as too long"
                    ) from exc

    def _all_shown(self, run: dict[str, Any], seen: set[str]) -> bool:
        ours = self.evidence.from_task(run["id"])
        return all(f["path"] in seen or not f["lines"] or f["path"] in ours for f in self.repo.files(run["copy_id"]))

    @staticmethod
    def _named(item: dict[str, Any]) -> list[str]:
        return [p for p in loads(item["files_json"], []) if not p.endswith("/")]

    def _spec_note(self, run: dict[str, Any], built: Any, where: str) -> str:
        """What a request does not show of the specification; written into the history once for every step."""
        why = next((p.why for p in built.included if p.kind == "spec" and p.mode != "complete"), "")
        if why and not self.db.scalar(
            "SELECT COUNT(*) FROM agent_events WHERE run_id=? AND type='spec_shortened' AND data_json=?",
            (run["id"], dumps({"where": where})),
        ):
            text = f"the specification does not fit into the requests for {where}; {why}"
            event(self.db, run["id"], "spec_shortened", text, where=where)
        return why

    def _small(self, run: dict[str, Any], targets: list[str], answer: int) -> bool:
        """Can the files be written as a whole? Small models do that more reliably than quoting lines."""
        texts = [t for p in targets if (t := self.briefing.text_of(run["copy_id"], p)) is not None]
        return sum(estimate_tokens(t) for t in texts) * 1.5 + 200 <= answer and all(
            t.count("\n") <= 160 for t in texts
        )

    async def _converse(
        self,
        run: dict[str, Any],
        item: dict[str, Any],
        role: str,
        system: str,
        built: Built,
        parts: list[Part],
        targets: list[str],
        *,
        answer: int,
        size: int,
        tools: list[str],
        known: set[str],
        graph: Graph,
    ) -> None:
        """Up to ``MAX_TURNS`` answers: requests for more information are served, unusable proposals are sent back. ``size``: room for the
        parts and the conversation together."""
        opts, limits = loads(run["options_json"], {}), loads(run["budget_json"], {})
        talk: list[dict[str, str]] = []
        refused: list[str] = []
        first, shown = built, {}
        # What the model asks for takes the place of files that were only added because there was room, never of the task or the files to change.
        fixed = sum(p.tokens for p in built.included if p.required or p.ref in targets)
        served: dict[int, dict[str, str]] = {}  # which files an answer to the model contains, by its place in ``talk``
        bad, first_bad = 0, 0
        insisted = unknown = guarded = doubted = said_more = False
        same = refusals = 0  # answers that contain the files exactly as they are; those that only say that it cannot be done
        asked: dict[str, str] = {}  # what the model asked for, with the answer
        for _turn in range(MAX_TURNS):
            fitted = self._fit(talk, size - fixed)
            need = sum(estimate_tokens(m["content"]) + 4 for m in fitted)
            built = first
            if first.used + need > size:
                with contextlib.suppress(ContextTooSmall):  # otherwise ``ask`` refuses it, and the step starts again with less
                    built = build([p for p in parts if p.required or p.ref in targets or p in first.included], size - need)
            in_request = {p.ref: p.sha256 for p in built.included if p.kind == "file" and p.mode == "complete"}
            # A file whose text was taken out to save space is not "shown above" any more.
            shown.clear()
            shown.update(in_request)
            for i, files in served.items():
                if i < len(talk) and fitted[i] is talk[i]:
                    shown.update(files)
            messages = [{"role": "system", "content": system}, {"role": "user", "content": built.text}, *fitted]
            fresh = len(refused) > 1 or same > 0
            if fresh:  # a model that sees its own unusable answer tends to give it once more
                messages[-1] = {
                    "role": "user",
                    "content": messages[-1]["content"]
                    + "\n\n## Note\nEarlier answers could not be used:\n"
                    + "\n".join(f"- {e[:600]}" for e in refused[-2:])
                    + ("\nMake the change this time. Only if the files already do everything that is asked for, answer only with a report_done line." if same and role != "repairer" else "")
                    + "\nStart again from the files as they are shown above.",
                }
            text, finish = await self.ask(
                run,
                role,
                messages,
                answer_tokens=answer,
                # The same request again gives the same answer: a second correction needs another idea.
                temperature=0.4 if fresh or run["state"] == S.REPAIRING and item["repairs"] > 1 else 0.1,
                context={**built.manifest(), "turn": _turn + 1},
                tools=tools,
            )
            ans = parse_answer(text, known_paths=known, finish_reason=finish)
            if not ans.calls and not ans.changes and not ans.truncated and (words := refusal(text)[0]):
                refusals += 1
                if refusals > 1 and not self.answered(run, item):  # it says twice that it cannot do this: that is no question of the format
                    ans.calls, ans.errors = [Call("report_blocker", {"problem": words})], []
            reply = ""
            if ans.changes and not ans.truncated:
                already = await asyncio.to_thread(self._already, run)
                checked = await asyncio.to_thread(
                    proposal.check,
                    ans.changes,
                    lambda p: self.patches.current_text(run["copy_id"], p),
                    self._bounds(opts, limits),
                    expected_files=loads(item["files_json"], []),
                    insist=insisted,
                    told=unknown,
                    already=already,
                    used_by=lambda p, name: self.briefing.used_by(run, p, name),
                )
                if (
                    not guarded
                    and run["kind"] in ("feature", "bugfix", "refactor", "performance")
                    and role in ("repairer", "implementer")
                ):
                    guarded = self._guard_tests(run, checked)
                self._guard_approved(run, item, checked)
                if not checked.errors and (only := await asyncio.to_thread(self._only_said, run, ans, checked)):
                    if said_more:
                        checked.warn("not_done", f"the model says that it changed {', '.join(only[:4])}, but the change does not contain that")
                    else:
                        said_more = True
                        checked.errors.append(
                            f"your SUMMARY says that you changed {', '.join(only[:4])}, but your answer does not contain that. Include every file that"
                            " has to change, or correct the SUMMARY"
                        )
                if not checked.errors and not ans.errors:
                    self._propose_patch(run, item, ans, checked)
                    return
                insisted = insisted or any("no longer contains" in e for e in checked.errors)
                unknown = unknown or any(proposal.UNDEFINED in e for e in checked.errors)
                if checked.errors == [proposal.IDENTICAL]:
                    same += 1
                    if same > 1:
                        self._unchanged(run, item, role)
                        return
                errors = "; ".join([*checked.errors, *ans.errors][:6])
                reply = f"The change cannot be used: {errors}. Send the complete corrected change again."
                if proposal.IDENTICAL in checked.errors and role != "repairer":
                    reply += " If this step really needs no change, answer only with a report_done line instead."
            elif ans.calls and not ans.truncated:
                before = dict(shown)
                now_failing = self.briefing.failing(run)
                if (
                    not doubted
                    and any(c.tool == "report_done" for c in ans.calls)
                    and (role == "test_author" or role == "implementer" and now_failing is not None)
                ):
                    doubted = True
                    if role == "implementer":
                        body, _ = data_block("test output", testing.digest(now_failing, max_failures=3, max_chars=1500))
                        reply = (
                            f"But these tests fail at the moment:\n{body}\nIf the task is about them, find the cause and send the change that corrects it."
                            " If they have nothing to do with the task, send the report_done line again."
                        )
                    else:
                        reply = (
                            "But your answers for this step contain no change, so no test was written. Send the tests now. Only if the existing tests"
                            " already check every point of the task, send the report_done line again."
                        )
                    talk += [{"role": "assistant", "content": self._said(text)}, {"role": "user", "content": reply}]
                    continue
                give = min(int(size * 0.35), size - fixed - estimate_tokens(self._said(text)) - 20)
                above = {k for k, answer_ in asked.items() if any(answer_ in m["content"] for m in fitted)}
                ended, reply = await self._serve(run, item, ans.calls, shown, limits, give, asked, above)
                if ended:
                    return
                if (left := MAX_TURNS - _turn - 1) <= 2:
                    reply += f"\n\nOnly {left} more answer{'s' if left != 1 else ''} in this step can be read. Send the change now, with what you know."
                served[len(talk) + 1] = {p: h for p, h in shown.items() if before.get(p) != h}
                if ans.errors:
                    reply += "\n\nNot understood: " + "; ".join(ans.errors[:4])
                talk += [{"role": "assistant", "content": self._said(text)}, {"role": "user", "content": reply}]
                continue
            elif ans.truncated:
                errors = "the answer was cut off"
                reply = (
                    f"Your answer was cut off because it is longer than about {answer} tokens, so nothing of it was used. Change less at once: use EDIT blocks that contain"
                    " only the lines to change, and no explanations."
                )
            else:
                errors = "; ".join(ans.errors)
                reply = f"This could not be used: {errors}. Follow the answer format exactly."
            bad += 1
            if run["id"] not in self.replayed:
                event(self.db, run["id"], "answer_refused", errors[:600], role=role)
            if bad >= MAX_BAD_ANSWERS:
                more = (
                    f" after about {answer} tokens, not counting the room that some models get for thinking. A model that thinks before it answers needs more: raise the limit 'size of one answer',"
                    " or switch the thinking off in the provider's configuration"
                )
                raise Stop(
                    "unusable_answers",
                    f"the model did not give a usable change in {bad} attempts. The last problem: {errors[:600]}{more if ans.truncated else ''}",
                )
            refused.append(errors)
            if same:  # nothing of the conversation helps against this: the same request once more, with a different start
                talk, served = [], {}
            elif len(refused) == 1:
                first_bad = len(talk)
                talk += [{"role": "assistant", "content": self._said(text)}, {"role": "user", "content": reply}]
            elif len(refused) == 2:
                del talk[first_bad : first_bad + 2]  # what the model asked to see stays
                served = {i - 2 if i > first_bad else i: f for i, f in served.items()}
        raise Stop("no_result", f"the model asked for more information {MAX_TURNS} times without proposing a change")

    @staticmethod
    def _said(text: str) -> str:
        t = strip_thinking(text).strip() or "(empty answer)"
        return t if len(t) <= 6000 else f"{t[:2500]}\n[... shortened ...]\n{t[-2500:]}"

    @staticmethod
    def _fit(talk: list[dict[str, str]], room: int) -> list[dict[str, str]]:
        """Drop the oldest results if the conversation of a step gets too long; the model can ask for them again."""
        out = list(talk)
        for i in range(0, max(0, len(out) - 2)):
            if sum(estimate_tokens(m["content"]) for m in out) <= room:
                break
            if len(out[i]["content"]) > 300:
                out[i] = {
                    **out[i],
                    "content": out[i]["content"][:200] + "\n[left out to save space; ask again if you need it]",
                }
        return out

    @staticmethod
    def _bounds(opts: dict[str, Any], limits: dict[str, Any]) -> proposal.Boundaries:
        return proposal.Boundaries(
            opts.get("allowed_paths", []),
            opts.get("protected_paths", []),
            limits["max_files"],
            limits["max_changed_lines"],
        )

    def _already(self, run: dict[str, Any]) -> dict[str, tuple[int, int]]:
        return {c["path"]: proposal.changed_lines(c["old"], c["new"]) for c in self.total_changes(run)}

    def _guard_tests(self, run: dict[str, Any], checked: proposal.Checked) -> bool:
        """Weakening a test that existed before the run is sent back once; if it is proposed again, a person sees a warning."""
        weak = [w["text"] for w in checked.warnings if w["code"] == "weakened_test"]
        base = {
            r["path"]
            for r in self.db.query("SELECT path FROM agent_base_files WHERE run_id=? AND sha256!=''", (run["id"],))
        }
        weak = [w for w in weak if w.split(":", 1)[0] in base]
        if weak:
            checked.errors.append(
                f"this weakens an existing test ({weak[0]}). Correct the program instead; if the test itself is wrong, use report_blocker"
            )
        return bool(weak)

    def _guard_approved(self, run: dict[str, Any], item: dict[str, Any], checked: proposal.Checked) -> None:
        """Tests that a person approved before the change are not the author's to change. In a step that the user wrote (after looking
        at the result) it is possible, but has to be confirmed."""
        plan = loads(run["plan_json"], {}).get("steps", [])
        for path, names in self.evidence.protected(run["id"]).items():
            around = path.split("/")[:-1]
            if near := [p for p in checked.edits if p.rsplit("/", 1)[-1] == "conftest.py" and around[: len(p.split("/")) - 1] == p.split("/")[:-1]]:
                checked.warn("changes_acceptance", f"{near[0]} decides what the tests get that you approved ({path})")
            if path not in checked.edits:
                continue
            try:
                old, new = ({t.name: t.sha256 for t in acceptance.read_tests(x or "")} for x in (self.briefing.text_of(run["copy_id"], path), checked.edits[path]))
            except (SyntaxError, ValueError, RecursionError, MemoryError):
                old, new = dict.fromkeys(names, "old"), {}
            touched = sorted(n for n in names if old.get(n) != new.get(n))
            if touched and item["seq"] > len(plan):
                checked.warn("changes_acceptance", f"changes a test that you approved: {', '.join(touched[:5])} ({path})")
            elif touched:
                checked.errors.append(
                    f"{path} contains tests that the user approved before your change ({', '.join(touched[:3])}). Leave this file out of your answer and correct"
                    " the program. If a test contradicts the task, answer only with a report_wrong_test line"
                )

    def _unchanged(self, run: dict[str, Any], item: dict[str, Any], role: str) -> None:
        """Twice the files as they are. Asking a third time does not help; new information does, if there is any."""
        what = "the model sent the files back unchanged twice"
        waiting = any(t["origin"] == "acceptance" and t["before"] != "passed" for t in self.evidence.tests(run["id"]))
        if role != "implementer" or not waiting or not self.executions.enabled:
            raise Stop("no_change", f"{what}. Say more exactly what has to change, or leave the step out")
        with self.db.tx() as c:
            self.note(run, "decision", "app", f"{what[0].upper()}{what[1:]}. The tests from the task run now, so that it learns what is missing.", item_id=item["id"])
            c.execute(
                "UPDATE agent_items SET status='unverified', evidence_json=?, updated_at=? WHERE id=?", (dumps({"no_change": True}), now(), item["id"])
            )
            transition(self.db, run, S.READY, reason=what, item_id=None)

    def _only_said(self, run: dict[str, Any], ans: Answer, checked: proposal.Checked) -> list[str]:
        """Definitions that the summary calls changed although the change does not touch them, and no earlier one did either."""
        out = []
        for name in names_to_change(ans.summary):
            where = self.repo.locate(run["copy_id"], name)
            if where is None:
                continue
            path, full = where
            now = self.briefing.text_of(run["copy_id"], path)
            if now is None or path in checked.edits and definition(path, checked.edits[path] or "", full) != definition(path, now, full):
                continue
            first = self.db.one("SELECT content FROM agent_base_files WHERE run_id=? AND path=? AND content IS NOT NULL", (run["id"], path))
            if first is None or definition(path, first["content"], full) == definition(path, now, full):
                out.append(f"{name} ({path})")
        return out

    def _propose_patch(
        self,
        run: dict[str, Any],
        item: dict[str, Any],
        ans: Answer,
        checked: proposal.Checked,
        *,
        by_model: bool = True,
        renewed: set[str] | None = None,
        recheck: bool = False,
        aside: bool = False,
        corrected: list[str] | None = None,
        examples: list[str] | None = None,
    ) -> None:
        """``renewed``: the tests that were written again for the present wording of the task; ``None`` for all of a test author.
        ``examples``: tests that the application took over from the task word for word."""
        summary = redact(ans.summary or ans.text[:500])[0]
        try:
            patch = self.patches.propose(
                run["copy_id"],
                checked.edits,
                title=item["title"],
                description=summary,
                origin="agent",
                created_by="agent",
            )
        except PatchError as exc:
            raise Stop("internal_error", f"the change could not be stored: {exc.message}") from exc
        for r in ans.recovered:
            checked.warn("format", r)
        step = self.db.one(
            "SELECT id, provider_id, model FROM agent_steps WHERE run_id=? AND kind='model' ORDER BY seq DESC LIMIT 1",
            (run["id"],),
        ) if by_model else None
        opts = loads(run["options_json"], {})
        self.request_approval(
            run,
            "patch",
            S.AWAITING_PATCH_APPROVAL,
            digest=self.seal(run["id"], hashlib.sha256(patch["diff_text"].encode()).hexdigest()),
            subject_id=patch["id"],
            warnings=checked.warnings,
            stats=checked.stats,
            summary=summary,
            step_id=step["id"] if step else None,
            provider_id=step["provider_id"] if step else None,
            model=step["model"] if step else None,
            command=self.offered_command(run, opts, checked.edits),
            can_execute=self.executions.enabled,
            role=item["role"],
            revs={r["key"]: r["rev"] for r in self.req.rows(run["id"])},
            renewed=sorted(renewed) if renewed is not None else None,
            recheck=recheck,
            aside=aside,
            corrected=corrected or [],
            examples=examples or [],
            also_without=self.unproven(run, checked.edits) or item["role"] != "acceptance_author" and bool(self.evidence.from_task(run["id"]) & set(checked.edits)),
        )

    # -- tools that only read ------------------------------------------------------------------------------------------
    async def _serve(
        self,
        run: dict[str, Any],
        item: dict[str, Any],
        calls: list[Call],
        shown: dict[str, str],
        limits: dict[str, Any],
        room: int,
        asked: dict[str, str],
        above: set[str],
    ) -> tuple[bool, str]:
        """Answer the model's requests. Returns whether the step ended, and the text to send back. ``room``: tokens for all results
        together; what a short one leaves goes to the next. ``asked``: earlier requests of this step and their answers; those in ``above``
        are still part of the conversation and are not given again."""
        out: list[str] = []
        calls = calls[:6]
        for n, call in enumerate(calls):
            if call.tool == "report_blocker":
                about_tests = not call.args.get("question") and re.search(r"\btests?\b", call.args["problem"], re.I)
                if about_tests and (open_ := {t for t in self._doubtful(run, item) - self._settled(run, item) if not self._given(run, t)}):
                    # The tests are compared with the task before a person is asked.
                    self.note(run, "claim", "model", f"cannot make the tests pass: {call.args['problem']}", item_id=item["id"])
                    self.set_work(run, recheck=sorted(open_), said=call.args["problem"])
                    return True, ""
                if about_tests and (left := self._undecided(run, self._doubtful(run, item))):
                    self.note(run, "claim", "model", f"cannot make the tests pass: {call.args['problem']}", item_id=item["id"])
                    self.set_work(run, recheck=sorted(left), aside=True, stuck=True, said=call.args["problem"])
                    return True, ""
                text = call.args["problem"] + (
                    f"\nQuestion: {call.args['question']}" if call.args.get("question") else ""
                )
                raise self.question(run, item, call.args.get("question") or call.args["problem"], problem=call.args["problem"], text=text)
            if call.tool == "report_done":
                self.note(run, "claim", "model", call.args["summary"], item_id=item["id"])
                if run["state"] == S.REPAIRING:
                    raise Stop(
                        "no_change",
                        f"the model says that nothing has to be changed, but the tests still fail: {call.args['summary'][:600]}",
                    )
                self.db.execute(
                    "UPDATE agent_items SET status='unverified', evidence_json=?, updated_at=? WHERE id=?",
                    (dumps({"claim": call.args["summary"][:2000], "no_change": True}), now(), item["id"]),
                )
                transition(self.db, run, S.READY, reason="the model reports that no change is needed", item_id=None)
                return True, ""
            if call.tool == "report_wrong_test":
                ours = self._doubtful(run, item)
                want = re.split(r"::|\.", call.args["test"].split("[")[0].strip())[-1]
                hit = sorted(t for t in ours if t.split("::")[-1] == want or len(ours) == 1)
                if not hit:
                    out.append(f"Which test do you mean? These fail: {', '.join(sorted(ours)[:5])}." if ours else "This test does not fail. Correct the program.")
                    continue
                open_ = sorted(self._undecided(run, set(hit)))
                if not open_:
                    out.append("The user was asked about this test, and it stays as it is. Correct the program.")
                    continue
                self.note(run, "claim", "model", f"{', '.join(hit)} contradicts the task: {call.args['reason']}", item_id=item["id"])
                if new := [t for t in open_ if t not in self._settled(run, item) and not self._given(run, t)]:
                    self.set_work(run, recheck=new, said=call.args["reason"])
                else:  # it was compared, or a person wrote it: two say different things, so a person decides
                    self.set_work(run, recheck=open_, aside=True, stuck=True, said=call.args["reason"])
                return True, ""
            if call.tool == "request_command":
                self.note(
                    run,
                    "decision",
                    "model",
                    f"asks for the command: {call.args['command']}",
                    item_id=item["id"],
                    command=call.args["command"],
                    reason=call.args.get("reason", ""),
                )
                out.append(
                    "The user can see your request. Commands only run after a change was approved. Continue with your change."
                )
                continue
            if self.meter.usage(run["id"])["tool_calls"] >= limits["max_tool_calls"]:
                out.append(
                    f"The limit of {limits['max_tool_calls']} requests for information is reached. Work with what you have, or use report_blocker."
                )
                break
            if (key := dumps([call.tool, call.args])) in above:
                out.append(f"{call.tool}: you asked exactly this before, and the answer is still above. Asking again shows nothing new: send your change, or look somewhere else.")
                continue
            share = (room - sum(estimate_tokens(t) + 1 for t in out)) // (len(calls) - n)
            if share < 60:
                out.append(f"{call.tool}: there is no room for this in the request. Ask for a part of it, or work with what you have.")
                continue
            self.meter.add(run["id"], tool_calls=1)
            step = self.begin(run, "tool", detail_json={"tool": call.tool, "arguments": call.args})
            try:
                text = _cut(await asyncio.to_thread(self.read_tool, run, call, shown, max(160, share * 4 - 200), item), share)
                self.end(
                    step,
                    "done",
                    output_text="",
                    detail_json={"tool": call.tool, "arguments": call.args, "chars": len(text)},
                )
            except (WorkspaceError, KeyError, ValueError) as exc:
                text = f"{call.tool}: {getattr(exc, 'message', str(exc))}"
                self.end(step, "failed", error=text[:300])
            asked[key] = text
            out.append(text)
        return False, "\n\n".join(out)

    def _doubtful(self, run: dict[str, Any], item: dict[str, Any]) -> set[str]:
        """The failing tests that were written from the task and that the author of the change has seen."""
        failed = testing.Result.from_dict(loads(item["evidence_json"], {}).get("result"))
        if failed is None or run["state"] != S.REPAIRING:
            return set()
        unknown = self.briefing.unknown(run, item)
        return {t for i, t in self.evidence.ours(run["id"], failed).items() if not unknown(i)}

    def _given(self, run: dict[str, Any], test: str) -> str:
        """Why no model may doubt this test, see ``Evidence.given``."""
        return self.evidence.given(run["id"], *test.split("::", 1)) if "::" in test else ""

    def _undecided(self, run: dict[str, Any], tests: set[str]) -> set[str]:
        """Of these tests those that a person can still be asked about; each only once."""
        return {t for t in tests if "::" in t and not self.evidence.is_aside(run["id"], *t.split("::", 1))}

    def judged(self, run: dict[str, Any], result: testing.Result) -> dict[str, str]:
        """For each failing test from the task, by its name in the output, what is known about exactly the assertion at which it failed.
        Empty if that was not looked at yet. A test that passes one line and fails at the next is a new question."""
        out = {}
        for i, said in self._looked(run, result).items():
            verdicts = [v for _, v in said]
            out[i] = "" if "" in verdicts else next((v for v in verdicts if v != arbiter.PROGRAM), arbiter.PROGRAM)
        return out

    def _looked(self, run: dict[str, Any], result: testing.Result) -> dict[str, list[tuple[str, str]]]:
        """For ``judged``: what can be asked about each failing test (the set of data, if it has several), and what is known about it."""
        ours, known, out = self.evidence.ours(run["id"], result), dict[str, str | None](), {}
        for f in result.failures:
            if "::" not in (test := ours.get(f.test, "")):
                continue
            path, name = test.split("::", 1)
            if path not in known:
                known[path] = self.briefing.text_of(run["copy_id"], path)
            if self._given(run, test):
                out[f.test] = [("", "given")]
                continue
            text, found = known[path] or "", self.evidence.verdicts(run["id"], path, name)
            asked = arbiter.questions(text, f, path, test)
            out[f.test] = [(q.case, found.get(q.mark, "")) for q in asked] or [("", found.get(arbiter.place(text, f, path, test), ""))]
        return out

    def confirmed(self, run: dict[str, Any], result: testing.Result) -> set[str]:
        """Failing tests of which every failing case demands what the task says, as far as it was looked at."""
        ours, known = self.evidence.ours(run["id"], result), self.judged(run, result)
        good = {t: all(known.get(i) in ("given", arbiter.PROGRAM) for i in ours if ours[i] == t) for t in set(ours.values()) if "::" in t}
        return {t for t, ok in good.items() if ok} | {t for t in ours.values() if "::" not in t and t in self.evidence.rechecked(run["id"], confirmed=True)}

    def _settled(self, run: dict[str, Any], item: dict[str, Any]) -> set[str]:
        """Failing tests that are not compared with the task again."""
        failed = testing.Result.from_dict(loads(item["evidence_json"], {}).get("result"))
        if failed is None:
            return set()
        ours, known = self.evidence.ours(run["id"], failed), self.judged(run, failed)
        return {t for t in set(ours.values()) if all(known.get(i) for i in ours if ours[i] == t)} | {t for t in ours.values() if "::" not in t} & self.evidence.rechecked(run["id"])

    def read_tool(self, run: dict[str, Any], call: Call, shown: dict[str, str], max_chars: int, item: dict[str, Any] | None = None) -> str:
        """Tools that look at the working copy. Paths go through the same checks as every other file access."""
        pid, a = run["copy_id"], call.args
        # The author of a change learns what the tests from the task contain only from their failures.
        hidden = self.evidence.from_task(run["id"])
        paths = [f["path"] for f in self.repo.files(pid) if f["path"] not in hidden]
        if call.tool == "read_file":
            if (path := a["path"].strip().removeprefix("./")) in hidden and item is not None:
                failed = testing.Result.from_dict(loads(item["evidence_json"], {}).get("result"))
                if text := self.briefing.known_tests(run, item, path, failed):
                    return data_block(path, text[:max_chars], "only the tests that fail")[0]
            return self._read(pid, a, shown, max_chars, paths)
        if call.tool == "list_files":
            base = a.get("path", "").strip().strip("./")
            found = [p for p in paths if not base or p == base or p.startswith(base + "/")]
            return (
                data_block(
                    f"files below {base or 'the project'}",
                    "\n".join(found[:300]) + (f"\n({len(found) - 300} more)" if len(found) > 300 else ""),
                )[0]
                if found
                else f"There are no files below {base!r}."
            )
        if call.tool == "search_text" and (m := re.match(r"\s*(?:async\s+)?(?:def|class)\s+(\w+)", a["query"])):
            if any(r["path"] not in hidden for r in self.repo.find_symbol(pid, m.group(1), 12)):  # the line alone would lead to the next question
                return self.read_tool(run, Call("find_symbol", {"name": m.group(1)}), shown, max_chars, item)
        if call.tool == "search_text":
            base = a.get("path", "").strip().strip("./")
            hits, more = search_text(
                self.ws,
                pid,
                [p for p in paths if not base or p == base or p.startswith(base + "/")],
                a["query"],
                limit=40,
            )
            return (
                data_block(
                    f"lines with {a['query'][:80]!r}",
                    "\n".join(f"{h['path']}:{h['line']}: {h['text']}" for h in hits)
                    + ("\n(more lines exist)" if more else ""),
                )[0]
                if hits
                else f"No line contains {a['query'][:200]!r}."
            )
        if call.tool == "find_symbol":
            rows = [r for r in self.repo.find_symbol(pid, a["name"], 12) if r["path"] not in hidden]
            if not rows:
                return f"{a['name']} is not defined in this project."
            out = [f"{r['path']}:{r['line']}-{r['end_line']} {r['signature'] or r['qualname']}" for r in rows]
            first = rows[0]
            text = self.briefing.clean_text(pid, first["path"]) or ""
            body = "\n".join(text.split("\n")[first["line"] - 1 : min(first["end_line"], first["line"] + 120)])
            return (
                "\n".join(out)
                + "\n"
                + data_block(f"{first['path']} lines {first['line']} to {first['end_line']}", body[:max_chars])[0]
            )
        if call.tool == "find_references":
            rows = [r for r in self.repo.references(pid, a["name"], 40) if r["path"] not in hidden]
            return (
                data_block(
                    f"uses of {a['name']}",
                    "\n".join(
                        f"{r['path']}:{r['line']}" + (f" in {r['within']}" if r["within"] else "") for r in rows
                    ),
                )[0]
                if rows
                else f"No use of {a['name']} was found."
            )
        if call.tool == "read_spec":
            from .spec import parse

            sections = parse(run["spec_text"] or run["request_text"]).sections
            want = " ".join(a["section"].lower().split()).strip("#* ")
            found = [s for s in sections if want and want in s.title.lower()]
            if not found and len(sections) > 1 and not want.startswith("("):
                titles = "; ".join(s.title[:80] or "(introduction)" for s in sections[:60])
                return data_block("specification", titles, "there is no such section; these exist")[0]
            text = "\n".join(s.text for s in found or [s for s in sections if not s.title] or sections)
            part, parts = a.get("part", 1), max(1, -(-len(text) // max_chars))
            if part > parts:
                return f"This section has only {parts} part(s)."
            note = f"part {part} of {parts}" + ('; ask with "part" for another one' if parts > 1 else "")
            return data_block("specification", text[(part - 1) * max_chars : part * max_chars], note)[0]
        if call.tool == "read_test_result":
            r = self.db.one(
                "SELECT e.output, s.detail_json FROM agent_steps s JOIN executions e ON e.id=s.subject_id WHERE s.run_id=? AND s.kind='execute'"
                " ORDER BY s.seq DESC LIMIT 1",
                (run["id"],),
            )
            if r is None:
                return "No tests were run yet."
            text, want = redact(r["output"])[0], a.get("test", "")
            last = testing.Result.from_dict(loads(r["detail_json"], {}).get("result"))
            unknown = self.briefing.unknown(run, item)
            if hidden and (last is None or not last.counts_known or any(unknown(t) for t in last.failed_ids)):
                # The output as it was printed would show tests that belong to later steps, or that nobody has failed yet.
                text = testing.digest(testing.without(last, unknown), max_failures=30, max_chars=20_000) if last and last.counts_known else ""
                if not text:
                    return "The output cannot be shown."
            i = text.find(want) if want else -1
            return data_block("test output", text[max(0, i - 200) : i + max_chars] if i >= 0 else text[-max_chars:])[
                0
            ]
        if call.tool == "read_docs":
            hits, more = search_text(
                self.ws, pid, [f["path"] for f in self.repo.files(pid) if f["role"] == "docs"], a["query"], limit=20
            )
            ranked = [
                p for p, _, _ in self.repo.graph(pid).rank(a["query"], 30) if p.endswith((".md", ".rst", ".txt"))
            ][:2]
            parts = [f"{h['path']}:{h['line']}: {h['text']}" for h in hits] + [
                f"{p}:\n{(self.briefing.clean_text(pid, p) or '')[: max_chars // 3]}" for p in ranked
            ]
            return (
                data_block("documentation", "\n".join(parts))[0]
                if parts
                else "Nothing was found in the documentation."
            )
        raise ValueError("this tool cannot be used here")

    def _read(self, pid: str, a: dict[str, Any], shown: dict[str, str], max_chars: int, paths: list[str]) -> str:
        path = a["path"].strip().removeprefix("./")
        if path not in paths:
            near = [p for p in paths if p.endswith("/" + path.rsplit("/", 1)[-1]) or p == path.rsplit("/", 1)[-1]]
            return f"There is no file {path!r}." + (f" Do you mean {', '.join(near[:4])}?" if near else "")
        f = self.ws.read(pid, path)
        if f["binary"]:
            return f"{path} is not a text file."
        lines = redact(f["content"])[0].split("\n")  # before a part is taken: the middle of a key does not look like one
        first, last = a.get("start_line", 1), a.get("end_line", len(lines))
        if first == 1 and last >= len(lines) and shown.get(path) == f["sha256"]:
            return f"{path} is shown above and has not changed."
        text = "\n".join(lines[first - 1 : min(last, first + READ_LINES - 1)])
        cut = len(text) > max_chars or last - first >= READ_LINES
        text = text[:max_chars]
        end = first + text.count("\n")
        if first == 1 and not cut and end >= len(lines) - 1:
            shown[path] = f["sha256"]
        return data_block(
            path,
            text,
            f"lines {first} to {end} of {len(lines)}"
            + ("; ask for the following lines if you need them" if cut else ""),
        )[0]

    # -- running tests -------------------------------------------------------------------------------------------------
    async def _testing(self, run: dict[str, Any]) -> None:
        work = loads(run["work_json"], {})
        limits = loads(run["budget_json"], {})
        if work.get("execution_id"):  # the application was restarted in between
            row = self.db.one("SELECT status FROM executions WHERE id=?", (work["execution_id"],))
            if row is not None and row["status"] == "pending_approval":  # written down, but never started
                work.pop("execution_id")
            elif row is None or row["status"] in ("interrupted", "cancelled"):
                self.ask_to_run(
                    run,
                    work["command"],
                    work["purpose"],
                    reason="the command was interrupted, so its result is unknown;"
                    " it runs again only if you allow it",
                )
                return
        if not work.get("command"):
            last = self.db.one(
                "SELECT data_json FROM agent_approvals WHERE run_id=? AND kind='execution' AND status='approved' ORDER BY created_at DESC LIMIT 1",
                (run["id"],),
            )
            d = loads(last["data_json"], {}) if last else {}
            self.ask_to_run(
                run,
                d.get("command") or self.command_of(loads(run["options_json"], {})),
                d.get("purpose", "step"),
                reason="the result of the last run was not kept",
            )
            return
        if not work.get("execution_id"):
            step = self.begin(run, "execute", detail_json={"command": work["command"], "purpose": work["purpose"]})
            try:
                if work.get("fingerprint") != await asyncio.to_thread(self.copies.fingerprint, run):
                    raise CopyError("the files changed after the command was approved")
                without = await asyncio.to_thread(self._without_change, run) if work["purpose"] == "counter" else None
                pid = await asyncio.to_thread(self.copies.fresh_test_copy, run, without)
                await asyncio.to_thread(self._own_test_copy, pid)
                ex = self.executions.request(
                    pid,
                    command=work["command"],
                    origin="agent",
                    user_id=work["approved_by"],
                    timeout_s=limits["test_timeout_s"],
                    memory_mb=limits["test_memory_mb"],
                )
                self.set_work(run, **{**work, "execution_id": ex["id"], "step_id": step})
                self.db.execute("UPDATE agent_steps SET subject_id=? WHERE id=?", (ex["id"], step))
                self.executions.approve(
                    pid, ex["id"], work["approved_by"]
                )  # the person approved exactly this command and content
                self.meter.add(run["id"], executions=1)
            except (CopyError, ExecutionError) as exc:
                self.end(step, "failed", error=exc.message)
                self.set_work(run)
                raise Stop("execution_failed", f"the command could not be started: {exc.message}") from exc
            work = loads(run["work_json"], {})
        pid = run["test_copy_id"] or self.load(run["id"])["test_copy_id"]  # type: ignore[index]
        try:
            ex = await self._wait(run, pid, work["execution_id"], limits["test_timeout_s"] + 120)
        except Interrupted:
            self.end(work["step_id"], "cancelled", error="stopped by the user")
            raise
        result = await asyncio.to_thread(
            testing.read,
            ex["output"] or "",
            command=work["command"],
            status=ex["status"],
            exit_code=ex["exit_code"],
            truncated=bool(ex["output_truncated"]),
            duration_s=(ex["finished_at"] or 0) - (ex["started_at"] or ex["finished_at"] or 0),
        )
        self.end(
            work["step_id"],
            "done",
            detail_json={"command": work["command"], "purpose": work["purpose"], "result": result.to_dict()},
        )
        # What is to be done stays stored until the change of state that uses it: an interruption here loses nothing.
        if ex["status"] in ("cancelled", "failed") and ex["exit_code"] is None:
            raise Stop("execution_failed", f"the command gave no result: {ex['error'] or ex['status']}")
        await self._judge(run, work, result)

    def _without_change(self, run: dict[str, Any]) -> dict[str, str | None]:
        """Original texts of everything that was changed, except tests: new tests should fail with these."""
        return {c["path"]: c["old"] for c in self.total_changes(run) if role_of(c["path"], language_of(c["path"])) != "test"}

    def unproven(self, run: dict[str, Any], edits: dict[str, str | None] | None = None) -> bool:
        """Are there tests for requirements that never ran without the change? Then nobody knows whether they show anything."""
        if any(t["before"] == "" and t["origin"] != "owner" for t in self.evidence.tests(run["id"])):
            return True
        ours = self.evidence.from_task(run["id"])
        for p, text in (edits or {}).items():
            if text and p.endswith(".py") and p not in ours and role_of(p, "python") == "test":
                before = {t.name for t in evidence.tests_of(self.briefing.original(run, p))}
                if any(t.keys and t.name not in before for t in evidence.tests_of(text)):
                    return bool(self.req.rows(run["id"]))
        return False

    def _own_test_copy(self, project_id: str) -> None:
        """Hook for test harnesses that run as root; the application runs as the sandbox's user."""

    async def _wait(self, run: dict[str, Any], pid: str, exec_id: str, timeout: float) -> dict[str, Any]:
        stop = self._stop[run["id"]]
        waiter = asyncio.ensure_future(self.executions.wait(exec_id, timeout))
        stopped = asyncio.ensure_future(stop.wait())
        try:
            await asyncio.wait({waiter, stopped}, return_when=asyncio.FIRST_COMPLETED)
            if stop.is_set() and not waiter.done():
                await self.executions.cancel(pid, exec_id, "agent")
                with contextlib.suppress(Exception):
                    await wait_for(waiter, 30)
                raise Interrupted
            await waiter
        finally:
            stopped.cancel()
            if not waiter.done():
                waiter.cancel()
        return self.executions.get(pid, exec_id)

    async def _judge(self, run: dict[str, Any], work: dict[str, Any], result: testing.Result) -> None:
        purpose = work["purpose"]
        if purpose == "baseline":
            with self.db.tx() as c:
                c.execute("UPDATE agent_runs SET baseline_json=? WHERE id=?", (dumps(result.to_dict()), run["id"]))
                self.set_work(run)
                transition(self.db, run, S.READY, reason=f"before any change: {self.summary(result)}", item_id=None)
            return
        if purpose == "acceptance":
            await asyncio.to_thread(self._tests_ready, run, result)
            return
        if purpose == "counter":
            needs = await asyncio.to_thread(self._needs, run)
            with self.db.tx():
                self.evidence.before(run, result, needs)
                self.set_work(run)
                transition(self.db, run, S.READY, reason=f"without the change: {self.summary(result)}", item_id=None)
            return
        changes = await asyncio.to_thread(self.total_changes, run)
        with self.db.tx() as c:
            open_items = c.execute(
                "SELECT COUNT(*) FROM agent_items WHERE run_id=? AND status IN ('pending')", (run["id"],)
            ).fetchone()[0]
            self.set_work(run)
            verdict = self._evaluate(
                run,
                result,
                changes,
                work.get("fingerprint", ""),
                work["execution_id"],
                final=purpose == "final" or not open_items,
            )
            item_id = work.get("item_id") or run["item_id"]
            if verdict.passed:
                status = "unverified" if verdict.unsure else "verified"
                if purpose == "final" and not verdict.unsure:
                    c.execute(
                        "UPDATE agent_items SET status='verified', updated_at=? WHERE run_id=? AND status='unverified'",
                        (now(), run["id"]),
                    )
                elif item_id:
                    c.execute(
                        "UPDATE agent_items SET status=?, evidence_json=?, updated_at=? WHERE id=?",
                        (status, self._evidence(result, verdict, work["execution_id"]), now(), item_id),
                    )
                if work.get("without") and not open_items and self.unproven(run):
                    self.set_work(run, **{k: work[k] for k in ("command", "fingerprint", "approved_by")}, purpose="counter", item_id=item_id)
                    return
                transition(
                    self.db,
                    run,
                    S.READY,
                    reason="; ".join([self.summary(result), *verdict.unsure[:2]]),
                    item_id=None,
                )
            elif verdict.nothing:  # no failure that could be corrected
                if item_id:
                    c.execute(
                        "UPDATE agent_items SET status='unverified', evidence_json=?, updated_at=? WHERE id=?",
                        (self._evidence(result, verdict, work["execution_id"]), now(), item_id),
                    )
                transition(self.db, run, S.READY, reason="the project has no test, so nothing was tested", item_id=None)
            elif item_id := item_id or self._last_item(run):
                self._not_passed(run, item_id, result, verdict, work["execution_id"])
            else:  # every step was left out: nothing the agent could correct, so the user sees it with the final result
                transition(
                    self.db,
                    run,
                    S.READY,
                    reason=f"{self.summary(result)}: {'; '.join(verdict.reasons[:3])}",
                    item_id=None,
                )

    def _needs(self, run: dict[str, Any]) -> Callable[[str], dict[str, list[str]]]:
        """For the tests that are not proven yet: which names of the project do they need that did not exist before the change?"""
        modules = Modules(self, run, self.repo.graph(run["copy_id"]))
        known = {p: modules.missing(p) for p in {t["path"] for t in self.evidence.tests(run["id"]) if t["before"] == ""}}
        return lambda path: known.get(path, {})

    def _tests_ready(self, run: dict[str, Any], result: testing.Result) -> None:
        """The tests from the task ran without the change. They should fail now; one that cannot work at all is corrected once."""
        item = self._item(run)
        before = testing.Result.from_dict(loads(run["baseline_json"], {}))
        merged = testing.with_new_tests(before, result, set(loads(item["files_json"], [])))
        needs = self._needs(run)
        with self.db.tx() as c:
            self.evidence.before(run, result, needs)
            c.execute("UPDATE agent_runs SET baseline_json=? WHERE id=?", (dumps(merged.to_dict()), run["id"]))
            ours = self.evidence.ours(run["id"], result)
            faulty = {ours[f.test] for f in result.failures if (diagnosis.broken_test(f, ours) or diagnosis.doubtful_before(f, ours)) and not self._given(run, ours[f.test])}
            broken = faulty - self.evidence.rechecked(run["id"])
            found = {"result": result.to_dict(), "acceptance": True}
            c.execute("UPDATE agent_items SET evidence_json=?, updated_at=? WHERE id=?", (dumps(found), now(), item["id"]))
            if broken:
                self.set_work(run, recheck=sorted(broken))
                transition(self.db, run, S.ANALYZING_FAILURE, reason=f"a test does not work by itself: {', '.join(sorted(broken)[:3])}")
                return
            task = f"{run['request_text']}\n{run['spec_text']}"
            again = {ours[f.test] for f in result.failures if ours.get(f.test) in faulty and "::" in ours[f.test] and not (diagnosis.doubtful_before(f, ours) and diagnosis.asked_for(f, task))}
            if again := {t for t in again if not self.evidence.is_aside(run["id"], *t.split("::", 1))}:
                self.set_work(run, recheck=sorted(again), aside=True)
                transition(self.db, run, S.ANALYZING_FAILURE, reason=f"a test still does not work by itself: {', '.join(sorted(again)[:3])}")
                return
            tests = {(t["path"], t["name"]): t["before"] for t in self.evidence.tests(run["id"]) if t["origin"] == "acceptance"}
            early = sum(b == "passed" for b in tests.values())
            c.execute("UPDATE agent_items SET status='verified', updated_at=? WHERE id=?", (now(), item["id"]))
            self.set_work(run)
            text = f"{len(tests)} test(s) from the task are ready" + (f"; {early} of them pass without the change" if early else "")
            transition(self.db, run, S.READY, reason=text, item_id=None)

    def _evaluate(
        self,
        run: dict[str, Any],
        result: testing.Result,
        changes: list[dict[str, Any]],
        content: str,
        execution_id: str | None,
        *,
        final: bool,
    ) -> testing.Verdict:
        """Compare a test run with the one before any change, and store both together with the content they belong to."""
        before, other = testing.Result.from_dict(loads(run["baseline_json"], {})), ""
        if before is not None and before.command != result.command:
            before, other = None, before.command
        if before is not None and (gone := self.evidence.outdated(run["id"], before)):
            before = testing.without(before, lambda i: i in gone)
        verdict = testing.judge(
            result,
            before,
            last=final,
            removed_tests=set().union(*(testing.dropped_tests(c["path"], c["old"], c["new"]) for c in changes)),
            changed_tests={
                c["path"]
                for c in changes
                if role_of(c["path"], language_of(c["path"])) == "test"
                or testing.may_hide_tests(c["path"], c["old"], c["new"])
            },
        )
        if other:
            verdict.notes.append(
                f"the run before the change used another command ({other[:200]}), so a missing test would not be noticed"
            )
        self.set_result(
            run,
            {
                **loads(run["result_json"], {}),
                "last_result": result.to_dict(),
                "last_verdict": verdict.__dict__,
                "last_execution": execution_id,
                "tested_content": content,
                "tested_at": now(),
            },
        )
        if self.req.rows(run["id"]):
            self.evidence.record(run, result, verdict, content, execution_id, before, lambda p: self.briefing.text_of(run["copy_id"], p))
        return verdict

    @staticmethod
    def _evidence(result: testing.Result, verdict: testing.Verdict, execution_id: str | None, **more: Any) -> str:
        return dumps({"result": result.to_dict(), "verdict": verdict.__dict__, "execution_id": execution_id, **more})

    def _not_passed(
        self,
        run: dict[str, Any],
        item_id: str,
        result: testing.Result,
        verdict: testing.Verdict,
        execution_id: str | None,
    ) -> None:
        old = self.db.one("SELECT repairs, evidence_json FROM agent_items WHERE id=?", (item_id,))
        last = loads(old["evidence_json"], {}) if old and old["repairs"] else {}
        previous = {k: last.get(k) for k in ("result", "verdict", "execution_id")} if last.get("verdict") else None
        self.db.execute(
            "UPDATE agent_items SET evidence_json=?, updated_at=? WHERE id=?",
            (self._evidence(result, verdict, execution_id, previous=previous), now(), item_id),
        )
        transition(
            self.db,
            run,
            S.ANALYZING_FAILURE,
            reason=f"{self.summary(result)}: {'; '.join(verdict.reasons[:3])}",
            item_id=item_id,
        )

    def _last_item(self, run: dict[str, Any]) -> str | None:
        return self.db.scalar(
            "SELECT id FROM agent_items WHERE run_id=? AND status IN ('verified','unverified','active','failed') ORDER BY seq DESC LIMIT 1",
            (run["id"],),
        )

    @staticmethod
    def summary(r: testing.Result) -> str:
        if r.counts_known:
            return f"{r.passed} passed, {r.failed + r.errors} failed" + (
                f", {r.skipped} skipped" if r.skipped else ""
            )
        return f"{r.status}, exit code {r.exit_code}"

    async def _analyzing_failure(self, run: dict[str, Any]) -> None:
        """Is another attempt worth it, and what kind? Decided from the output of the tests, without a model."""
        if tests := loads(run["work_json"], {}).get("recheck"):
            what = "it is proposed to leave it out" if loads(run["work_json"], {}).get("aside") else "compared with the task once more"
            transition(self.db, run, S.REPAIRING, reason=f"{', '.join(tests[:3])}: {what}")
            return
        item, limits = self._item(run), loads(run["budget_json"], {})
        seen = loads(item["evidence_json"], {})
        result, verdict = testing.Result.from_dict(seen["result"]), testing.Verdict(**seen["verdict"])
        assert result is not None
        names = {part for f in self.repo.files(run["copy_id"]) for part in f["path"].removesuffix(".py").split("/")}
        ours, unknown = self.evidence.ours(run["id"], result), self.briefing.unknown(run, item, verdict)
        # Failures of tests that belong to later steps are not what this step has to correct.
        now_ = testing.without(result, unknown)
        now_ = now_ if now_.failures else result
        ours = {i: t for i, t in ours.items() if i in now_.failed_ids}
        finding = diagnosis.diagnose(now_, verdict, project_modules=names, ours=ours, wanted=self._wanted(run, now_))
        sign = testing.signature(result)
        last = self.db.one(
            "SELECT p.id, p.status, p.description, p.diff_text, a.data_json FROM agent_approvals a JOIN patches p ON p.id=a.subject_id WHERE a.item_id=? AND a.kind='patch' AND a.status='approved'"
            " ORDER BY a.decided_at DESC LIMIT 1",
            (item["id"],),
        )
        diff = hashlib.sha256((last["diff_text"] if last else "").encode()).hexdigest()[:16]
        earlier = [
            loads(r["data_json"], {})
            for r in self.db.query(
                "SELECT data_json FROM agent_notes WHERE item_id=? AND kind='failed_attempt' ORDER BY created_at",
                (item["id"],),
            )
        ]
        previous = testing.Result.from_dict((seen.get("previous") or {}).get("result"))
        taken_back = loads(run["work_json"], {}).get("taking_back", "")
        if not taken_back and item["repairs"] and last and last["status"] == "applied" and self._no_help(run, item, last, result, verdict, previous):
            self.set_work(run, taking_back=(taken_back := last["id"]))  # written down first: an interruption from here on is made good
        if taken_back and not await asyncio.to_thread(self._take_back, run, taken_back):
            taken_back = ""
        with self.db.tx():
            self.set_work(run)
            self._next_attempt(run, item, limits, now_, verdict, sign, diff, earlier, last, seen, finding, ours, previous, bool(taken_back))

    def _no_help(
        self, run: dict[str, Any], item: dict[str, Any], last: Any, result: testing.Result, verdict: testing.Verdict, previous: testing.Result | None
    ) -> bool:
        """Is the last correction to be taken back? If more fails than before, or if it was made only for tests from the task and got no further
        with them: such a test can be wrong itself, and a program that was bent to fit it is worse than the one before."""
        if loads(last["data_json"], {}).get("recheck"):  # it changed tests, not the program
            return False
        ours = self.evidence.ours(run["id"], result)
        how = diagnosis.progress(result, previous, self._broken(run, result, verdict, previous))
        if how == "worse" or previous is None:
            return how == "worse"
        if any("::" in t and self.evidence.is_later(run["id"], *t.split("::", 1)) for t in ours.values()):
            return False  # it was made for the part that is confirmed; that the rest still fails says nothing about it
        # Whoever fails at another line than before got further. That is a new question, which is asked before anything is taken back.
        state = self.judged(run, result)
        known = all(state.get(i) for i in ours)
        return how in ("same", "other") and known and self._only_from_task(run, result) and bool(self.to_leave_out(run, item, previous))

    def _broken(self, run: dict[str, Any], result: testing.Result, verdict: testing.Verdict, previous: testing.Result | None) -> set[str]:
        """Tests of the project that a correction has broken. If it was made only for tests from the task, those count as well that failed
        before the run and passed until this correction."""
        out = set(verdict.regressions)
        if previous is not None and self._only_from_task(run, previous):
            out |= set(result.failed_ids) & set(previous.passed_ids)
        return out - set(self.evidence.ours(run["id"], result))

    def _only_from_task(self, run: dict[str, Any], result: testing.Result) -> bool:
        """Does nothing fail but tests that were written from the task, one by one?"""
        ours = self.evidence.ours(run["id"], result)
        return bool(result.failed_ids) and not result.collection_error and all("::" in ours.get(i, "") for i in result.failed_ids)

    def to_leave_out(self, run: dict[str, Any], item: dict[str, Any], result: testing.Result | None) -> set[str]:
        """Failing tests from the task that a person can be asked to leave out: once for each, never those that a person wrote or that the
        task gives word for word, and only if nothing else fails."""
        if result is None or not self._only_from_task(run, result):
            return set()
        unknown = self.briefing.unknown(run, item)
        failing = {t for i, t in self.evidence.ours(run["id"], result).items() if not unknown(i)}
        if any(self._given(run, t) for t in failing):  # this one is right, so the program is certainly wrong
            return set()
        return {t for t in failing if not self.evidence.is_aside(run["id"], *t.split("::", 1))}

    def _wanted(self, run: dict[str, Any], result: testing.Result) -> set[str]:
        """Modules that could not be found and that only tests from the task import: the change has to bring them, no package can."""
        ours = self.evidence.from_task(run["id"])
        users: dict[str, set[bool]] = {}
        gone = diagnosis.modules(result)
        for r in self.db.query("SELECT path, imports_json FROM repo_files WHERE project_id=? AND language='python'", (run["copy_id"],)) if gone else ():
            for m in {i.lstrip("/").split(".")[0] for i in loads(r["imports_json"], [])} & gone:
                users.setdefault(m, set()).add(r["path"] in ours)
        return {m for m, who in users.items() if who == {True}}

    def _next_attempt(
        self,
        run: dict[str, Any],
        item: dict[str, Any],
        limits: dict[str, Any],
        result: testing.Result,
        verdict: testing.Verdict,
        sign: str,
        diff: str,
        earlier: list[dict[str, Any]],
        last: Any,
        seen: dict[str, Any],
        finding: diagnosis.Finding,
        ours: dict[str, str],
        previous: testing.Result | None,
        taken_back: bool,
    ) -> None:
        """Note the attempt and decide, all or nothing: an attempt that is noted twice would look like no progress."""
        first = result.failures[0] if result.failures else None
        what = " ".join((last["description"] if last else "").split())[:300] or "a change"
        failed = (
            f"{first.test}: {first.message.splitlines()[0] if first.message else ''}"[:300]
            if first
            else "; ".join(verdict.reasons)
        )
        self.note(
            run,
            "failed_attempt",
            "app",
            f"{what} Result: {'; '.join(verdict.reasons)} ({failed})",
            item_id=item["id"],
            signature=sign,
            diff=diff,
            failed=result.failed + result.errors,
        )
        self.db.execute("UPDATE agent_items SET status='failed', updated_at=? WHERE id=?", (now(), item["id"]))
        # Is it the test? A test from the task was written by a model as well, and most that fail are wrong themselves. Not asked as long as
        # the change breaks something that worked before, or if the program itself uses what does not exist.
        slips = {f.test for f in result.failures if diagnosis.slip(f)}
        again = set(finding.tests)
        if item["repairs"] and previous is not None:  # a file that cannot be loaded: only if a correction did not help
            again |= {t for i, t in ours.items() if "::" not in t and i not in slips} & set(self.evidence.ours(run["id"], previous).values())
        if taken_back:
            again &= set(self.evidence.ours(run["id"], previous).values()) if previous is not None else set()
        again -= self.evidence.rechecked(run["id"]) | {t for t in again if "::" in t and all(self.judged(run, result).get(i) for i in ours if ours[i] == t)}
        if not set(verdict.regressions) - set(ours):
            shown = previous if taken_back and previous is not None else result  # what fails now is what failed before the correction
            there, unknown = self.evidence.ours(run["id"], shown), self.briefing.unknown(run, item)
            again |= {there[i] for i, v in self.judged(run, shown).items() if not v and (not unknown(i) if taken_back else i in ours and i not in slips)}
            mixed = {t for t in set(there.values()) if "::" in t and self.evidence.is_later(run["id"], *t.split("::", 1)) and not self.evidence.is_aside(run["id"], *t.split("::", 1))}
            again |= {t for t in mixed if arbiter.PROGRAM not in {v for i, v in self.judged(run, shown).items() if there[i] == t}}
        again = {t for t in again if not self._given(run, t)}
        if taken_back:
            worse = diagnosis.progress(result, previous, self._broken(run, result, verdict, previous)) == "worse"
            for p in self.evidence.protected(run["id"]):
                self.evidence.register(run, p, self.briefing.text_of(run["copy_id"], p), origin="acceptance")
            self.set_result(run, self.forget_tests(run, loads(run["result_json"], {})))
            event(self.db, run["id"], "taken_back", "the last correction did not help and was taken back in the working copy")
            seen = {**seen["previous"], "previous": None}
            finding.text = f"Your last correction {'made more tests fail' if worse else 'got no further with the failing tests'}, so it was taken back; the files are as they were before it. {(seen.get('finding') or {}).get('text', '')}".strip()
            finding.quote = (seen.get("finding") or {}).get("quote", "")
        store = dumps({**seen, "finding": finding.to_dict()})
        self.db.execute("UPDATE agent_items SET evidence_json=? WHERE id=?", (store, item["id"]))
        if again:
            self.set_work(run, recheck=sorted(again))
            transition(self.db, run, S.REPAIRING, reason=f"{', '.join(sorted(again)[:3])}: compared with the task once more")
            return
        if finding.action == "stop":
            transition(self.db, run, S.BLOCKED, code="environment", reason=finding.text, item_id=item["id"])
            return
        # A correction that crashes in the program itself says nothing about the test.
        crashed = slips or previous is not None and any(f.test in previous.passed_ids and diagnosis.in_program(f) for f in result.failures)
        if item["repairs"] and (taken_back and not crashed or not self._corrections_left(run, item)):
            if left := self.to_leave_out(run, item, previous if taken_back else testing.Result.from_dict(seen["result"])):
                self.set_work(run, recheck=sorted(left), aside=True, stuck=True)
                transition(self.db, run, S.REPAIRING, reason=f"{', '.join(sorted(left)[:3])}: still not passed after {item['repairs']} correction(s)")
                return
        same = [e for e in earlier if e.get("signature") == sign]
        if any(e.get("diff") == diff for e in same) or len(same) >= 2:
            transition(
                self.db,
                run,
                S.BLOCKED,
                code="no_progress",
                reason=f"the tests fail in the same way after {len(earlier) + 1} attempts: {'; '.join(verdict.reasons)}",
                item_id=item["id"],
            )
            return
        if not self.may_correct(run, item, "; ".join(verdict.reasons)):
            return
        self.db.execute(
            "UPDATE agent_items SET repairs=repairs+1, status='active', updated_at=? WHERE id=?", (now(), item["id"])
        )
        transition(self.db, run, S.REPAIRING, reason=f"correction {item['repairs'] + 1} of {limits['max_repairs']}")

    def _corrections_left(self, run: dict[str, Any], item: dict[str, Any]) -> bool:
        """The same limits as in ``may_correct``, only looked at."""
        limit, how = loads(run["budget_json"], {})["max_repairs"], loads(run["strategy_json"], {})
        if how.get("repairs") is not None and how["repairs"] <= item["repairs"] < limit and strategy.raise_to(how, "", 0.0) is None:
            limit = how["repairs"]
        return bool(item["repairs"] < limit)

    def may_correct(self, run: dict[str, Any], item: dict[str, Any], failed: str) -> bool:
        """Is another correction within the limits? A strategy that the application chose for a small task is raised first; the limits
        that a person set are never exceeded. Otherwise the run stops here."""
        limit, how = loads(run["budget_json"], {})["max_repairs"], loads(run["strategy_json"], {})
        if how.get("repairs") is not None and how["repairs"] <= item["repairs"] < limit:
            raised = strategy.raise_to(how, f"the tests still fail after {item['repairs']} correction(s)", now())
            if raised is None:
                limit = how["repairs"]
            else:
                self.set_strategy(run, raised)
                event(self.db, run["id"], "strategy", f"{raised['changes'][-1]['to']}: {raised['changes'][-1]['why']}. The limits of the run stay as they are.")
        if item["repairs"] < limit:
            return True
        transition(
            self.db,
            run,
            S.BLOCKED,
            code="repair_limit",
            reason=f"the tests still fail after {item['repairs']} corrections: {failed}",
            item_id=item["id"],
        )
        return False

    def _take_back(self, run: dict[str, Any], patch_id: str) -> bool:
        """Undo the last correction in the working copy. Nothing that a person has not approved comes into it that way. Can be repeated
        after an interruption: files that are back already stay as they are."""
        try:
            return bool(self.patches.revert(run["copy_id"], patch_id, run["owner_id"])["status"] == "reverted")
        except PatchError:
            return bool(self.db.scalar("SELECT status FROM patches WHERE id=?", (patch_id,)) == "reverted")

    async def _reviewing(self, run: dict[str, Any]) -> None:
        changes = await asyncio.to_thread(self.total_changes, run)
        if changes and (keys := await asyncio.to_thread(self.to_inspect, run)):
            await self._inspect(run, changes, keys)
        wanted = loads(run["options_json"], {}).get("review", {}).get("enabled")
        if wanted and self.review is not None and not self._reviewed(run, changes):
            await self.review.run(self, run, changes)
        if self._stop[run["id"]].is_set():
            raise Interrupted
        run = self.load(run["id"]) or run
        self.ask_final(run, changes)

    def _reviewed(self, run: dict[str, Any], changes: list[dict[str, Any]]) -> bool:
        """Was exactly this change reviewed already (and only the last step after it interrupted)?"""
        review = loads(run["result_json"], {}).get("review") or {}
        return bool(review.get("digest")) and review["digest"] == self.digest_of(changes)

    def close(self, run_id: str) -> None:
        """Free what only a run in progress needs: both copies and the map. The change itself stays readable."""
        run = self.load(run_id)
        if (
            run is None
            or State(run["state"]) not in TERMINAL
            or run_id in self._running
            or loads(run["work_json"], {}).get("closed")
        ):
            return
        self._settle_notebook(run_id)
        try:
            changes = self.total_changes(run) if run["copy_id"] else []
        except CopyError as exc:  # restored without the working copies: the change cannot be shown any more, but the run ends
            event(self.db, run_id, "copy_missing", f"the change of this run cannot be shown: {exc.message}")
            self.set_work(run, closed=True, content_missing=True)
            self.copies.empty(run)
            return
        if run["copy_id"]:
            texts = [(c["new"], run_id, c["path"]) for c in changes]
            content = self.copies.fingerprint(run)
            unchanged = (
                "UPDATE agent_base_files SET result=content WHERE run_id=? AND content IS NOT NULL AND sha256!=''"
            )
            with self.db.tx() as c:
                c.execute(unchanged, (run_id,))
                c.executemany("UPDATE agent_base_files SET result=? WHERE run_id=? AND path=?", texts)
                self.set_result(run, {**loads(run["result_json"], {}), "content": content})  # evidence counts only for these files
                self.set_work(run, closed=True)
        self.copies.empty(run)

    # -- for the service -------------------------------------------------------------------------------------------------
    def remember_original(self, run: dict[str, Any], paths: list[str]) -> None:
        """Keep the original text of files before their first change; the total diff is made from it."""
        for p in paths:
            r = self.db.one("SELECT sha256, content FROM agent_base_files WHERE run_id=? AND path=?", (run["id"], p))
            if r is None:
                self.db.execute(
                    "INSERT INTO agent_base_files(run_id, path, sha256, size, copied, content) VALUES (?,?,'',0,0,'')",
                    (run["id"], p),
                )
            elif r["content"] is None:
                self.db.execute(
                    "UPDATE agent_base_files SET content=? WHERE run_id=? AND path=?",
                    (self.briefing.text_of(run["copy_id"], p) or "", run["id"], p),
                )


__all__ = ["Engine", "Stop", "STOPPED", "TERMINAL", "replace"]
