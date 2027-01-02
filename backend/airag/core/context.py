"""Application context: wires settings, database and services together."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import time
from dataclasses import dataclass, field
from typing import Any

from .. import outcome
from ..agent.states import ACTIVE
from ..auth.ratelimit import DistinctLimiter, SlidingWindowLimiter
from ..auth.service import AuthService
from ..config import Settings
from ..db import Database
from ..db.migrate import migrate
from ..ops import datadir, restored, storage
from ..providers.base import ProviderConfig
from ..providers.registry import ProviderRegistry, not_as_stored
from ..providers.worker_pool import WorkerPoolProvider
from ..retrieval import reranking
from ..retrieval.service import RetrievalService
from ..workers.broker import JobBroker
from . import embedding, forget
from .audit import last_attempt, store_waiting
from .chat import ChatService
from .connections import Connections
from .generation import GenerationRegistry

log = logging.getLogger("airag")


@dataclass
class AppContext:
    settings: Settings
    db: Database
    auth: AuthService
    providers: ProviderRegistry
    connections: Connections
    broker: JobBroker
    retrieval: RetrievalService
    generations: GenerationRegistry
    chat: ChatService
    login_limiter: DistinctLimiter  # per address: names with which a sign-in has failed
    login_user_limiter: SlidingWindowLimiter  # per address and name: failures
    api_limiter: SlidingWindowLimiter
    worker_limiter: SlidingWindowLimiter
    extras: dict[str, Any] = field(default_factory=dict)
    started: bool = False
    # Failed worker authentications per client IP (slows token guessing; tokens are 256-bit anyway).
    worker_auth_limiter: SlidingWindowLimiter = field(default_factory=lambda: SlidingWindowLimiter(30, 60))
    # Ceiling on failed logins for one username from ALL sources (distributed guessing); the strict limit is per
    # (username, client). Kept high so an anonymous party cannot lock the owner out.
    login_user_global_limiter: SlidingWindowLimiter = field(default_factory=lambda: SlidingWindowLimiter(50, 300))

    # Late-bound services (set in build_context to avoid import cycles)
    workspace: Any = None
    patches: Any = None
    sandbox: Any = None
    executions: Any = None
    git: Any = None
    orchestrator: Any = None
    agent: Any = None
    operations: Any = None
    evaluations: Any = None
    research: Any = None
    started_at: float = field(default_factory=time.time)
    health: Any = None
    _housekeeper: asyncio.Task[None] | None = None
    _watch: asyncio.Task[None] | None = None
    _scrubber: asyncio.Task[None] | None = None
    _catcher: asyncio.Task[None] | None = None
    _stopping: bool = False

    async def startup(self, *, background: bool = True) -> None:
        if self.started:
            return
        self.started = True
        n = self.chat.mark_interrupted()
        if n:
            log.warning("marked %d interrupted message(s) after restart", n)
        self.retrieval.mark_interrupted()
        if n := forget.documents_without_upload(self.db):
            log.warning("removed %d document(s) from the search whose file was deleted before; the deletion had been interrupted", n)
        self.retrieval.settle_consent()
        self.broker.recover_on_startup()
        if n := self.providers.costs.recover_on_startup():
            log.warning("%d request(s) were on their way to a provider when the application stopped: what they cost is unknown", n)
        if self.patches is not None:
            n = self.patches.recover_on_startup()
            if n:
                log.warning("recovered %d patch(es) interrupted while applying", n)
        if self.executions is not None:
            await self.executions.recover_on_startup()
        if self.orchestrator is not None:
            self.orchestrator.recover_on_startup()
        if self.agent is not None:
            self.agent.recover_on_startup()      # after patches and executions: it reads what became of them
        if self.evaluations is not None:
            self.evaluations.recover_on_startup()
        if self.research is not None:
            self.research.recover_on_startup()
        restored.hold(self.db)  # after a restore nothing continues without a person
        for pid, why in not_as_stored(self.db.conn).items():  # after an upgrade, for example, until somebody decides
            log.warning("provider %s: %s", pid, why)
        await self.end_work_of_disabled()
        if background:
            self._watch = asyncio.get_running_loop().create_task(self._accounts())
            self.broker.start_reaper()
            self.providers.start_background_health()
            if self.orchestrator is not None:
                self.orchestrator.start()
            if self.agent is not None:
                self.agent.start()
            self._housekeeper = asyncio.get_running_loop().create_task(self._housekeeping())
            self._scrubber = asyncio.get_running_loop().create_task(self._scrubbing())
            self._catcher = asyncio.get_running_loop().create_task(self._catching_up())

    async def _scrubbing(self, every_s: float = 15.0) -> None:
        """Soon after a deletion its words leave the full-text index as well, see ``forget.scrub``."""
        while True:
            await asyncio.sleep(every_s)
            try:
                if await asyncio.to_thread(forget.scrub_due, self.db):
                    done = await asyncio.to_thread(forget.scrub, self.db, lambda: self._stopping)
                    log.info("the search index was cleaned of deleted text", extra=done)
                    await asyncio.sleep(min(600.0, 50 * float(done.get("seconds", 0))))  # a large index is not written anew all the time
            except Exception:
                log.exception("the search index could not be cleaned of deleted text; next attempt soon")

    def catch_up(self) -> None:
        """What a full or broken disk has prevented, as soon as it can be done: entries of the audit log, the end of indexing, and files of patches that
        were not put back."""
        store_waiting(self.db)
        self.retrieval.settle()
        if self.patches is not None and self.patches.unfinished() and (n := self.patches.recover()):
            log.warning("brought %d patch(es) in order that had been interrupted", n)

    async def _catching_up(self, every_s: float = 20.0) -> None:
        while True:
            await asyncio.sleep(every_s)
            try:
                await asyncio.to_thread(self.catch_up)
            except Exception as exc:
                if not outcome.storage_trouble(exc):
                    log.exception("catching up failed; next attempt in %d s", every_s)

    async def _accounts(self, every_s: float = 5.0) -> None:
        while True:
            await asyncio.sleep(every_s)
            try:
                await self.end_work_of_disabled()
            except Exception:
                log.exception("looking for work of disabled accounts failed")

    async def end_work_of_disabled(self) -> int:
        """An account that was disabled has no session left, but what it has started would go on and ask providers. An administrator disables
        an account with the command line, in another process, so the server has to look. An evaluation is work of an administrator, and ends when its owner is none any more."""
        n = 0
        if self.evaluations is not None:
            for r in self.db.query("SELECT e.id, e.owner_id FROM evaluations e JOIN users u ON u.id = e.owner_id WHERE u.is_admin = 0 AND u.disabled = 0 AND e.status IN ('queued','running') AND e.stop_requested = 0"):
                with contextlib.suppress(Exception):  # it has just ended; otherwise the next look tries again
                    await asyncio.to_thread(self.evaluations.cancel, r["owner_id"], r["id"])
                    n += 1
        for u in [r["id"] for r in self.db.query("SELECT id FROM users WHERE disabled = 1")]:
            for g in self.generations.active():
                if g.owner_id == u and not g.cancel.is_set():
                    g.cancel.set()
                    n += 1
            for table, service, end in (("workflow_runs", self.orchestrator, "cancel"), ("agent_runs", self.agent, "pause"), ("evaluations", self.evaluations, "cancel")):
                if service is None:
                    continue
                going = {"workflow_runs": "status IN ('pending','running') AND cancel_requested = 0", "evaluations": "status IN ('queued','running') AND stop_requested = 0",
                         "agent_runs": f"state IN ({', '.join(repr(str(s.value)) for s in sorted(ACTIVE))}) AND pause_requested = 0"}[table]
                for r in self.db.query(f"SELECT id FROM {table} WHERE owner_id = ? AND {going}", (u,)):  # noqa: S608 - fixed text from here
                    more = {"immediately": True} if end == "pause" else {}
                    try:
                        await asyncio.to_thread(getattr(service, end), u, r["id"], **more)
                        n += 1
                    except Exception as exc:  # it ended at this moment, or cannot be ended; the next look tries again
                        log.info("work of a disabled account not ended: %s", type(exc).__name__)
            for r in self.db.query("SELECT id FROM projects WHERE owner_id = ?", (u,)):
                n += self.retrieval.stop_indexing(r["id"])
                if self.executions is not None:
                    for e in self.db.query("SELECT id FROM executions WHERE project_id = ? AND status IN ('queued','running')", (r["id"],)):
                        await self.executions.cancel(r["id"], e["id"], u)
                        n += 1
        if n:
            log.warning("ended %d piece(s) of work of accounts that were disabled, or are no administrators any more", n)
        return n

    async def _housekeeping(self, every_s: float = 3600.0) -> None:
        """For a server that runs for months."""
        from ..ops.checks import LOW_FREE

        try:
            if n := await asyncio.to_thread(datadir.remove_half_written, self.settings.data_dir, self.started_at):
                log.warning("removed %d half-written file(s) of an earlier run from workspaces", n)
        except Exception:
            log.exception("looking for half-written files failed")
        try:
            await asyncio.to_thread(self.retrieval.look_at_all)
        except Exception:
            log.exception("comparing the index with the workspaces failed")
        while True:
            await asyncio.sleep(every_s)
            try:
                self.auth.purge_expired()
                await asyncio.to_thread(self.providers.costs.prune)
                await asyncio.to_thread(self.tidy)
                await asyncio.to_thread(self.retrieval.look_at_all)
                free = shutil.disk_usage(self.settings.data_dir).free
                if free < LOW_FREE:
                    log.warning("only %d MB are free for the data", free >> 20)
            except Exception:
                log.exception("housekeeping failed; next attempt in %d s", every_s)

    def tidy(self) -> None:
        """Remove what interrupted operations left behind, unless one is at work."""
        with contextlib.suppress(datadir.InUse), datadir.operation(self.settings.data_dir, "clean-up"):
            done = datadir.remove_leftovers(self.settings.data_dir, *self.known_files())
            if done["removed"]:
                log.warning("removed %d leftover(s) of interrupted operations and deleted projects (%d bytes)", done["removed"], done["bytes"])
            if done["left"]:
                log.warning("%d leftover(s) could not be removed; airag cleanup --dry-run names them", done["left"])

    def known_files(self) -> tuple[set[str], set[str], set[str]]:
        """Names of the uploads that the database knows, of the patches whose originals can still be needed (not after an undo: it ends with all of them
        back in their place), and of projects that were deleted (the audit log says so) or never came into being."""
        return ({r["storage_name"] for r in self.db.query("SELECT storage_name FROM files")}, {r["id"] for r in self.db.query("SELECT id FROM patches WHERE status != 'reverted' OR error IS NOT NULL")},
                {r["target_id"] for r in self.db.query("SELECT target_id FROM audit_log WHERE action = 'project_deleted'"
                                                       " AND target_id NOT IN (SELECT id FROM projects)")}
                | datadir.empty_workspaces(self.settings.data_dir, {r["id"] for r in self.db.query("SELECT id FROM projects")}))

    def unclear_files(self) -> dict[str, Any]:
        """What nothing leads to any more and what nevertheless nobody is known to have deleted. It is shown, and a person decides."""
        data = self.settings.data_dir
        unused = self.db.query(
            "SELECT id, storage_name, size, created_at FROM files f WHERE kind = 'attachment' AND conversation_id IS NULL AND created_at < ?"
            " AND NOT EXISTS (SELECT 1 FROM conversations c JOIN messages m ON m.conversation_id = c.id, json_each(m.attachments_json) a"
            " WHERE c.owner_id = f.owner_id AND json_extract(a.value, '$.id') = f.id) ORDER BY created_at", (time.time() - 86400,))
        return {"workspaces": datadir.unknown_workspaces(data, {r["id"] for r in self.db.query("SELECT id FROM projects")}, self.known_files()[2]),
                "attachments": [dict(r) for r in unused]}

    async def shutdown(self) -> None:
        self._stopping = True
        for t in (self._housekeeper, self._watch, self._scrubber, self._catcher):
            if t is not None:
                t.cancel()
        await self.generations.shutdown()
        await self.chat.aclose()
        if self.agent is not None:
            await self.agent.aclose()
        if self.orchestrator is not None:
            await self.orchestrator.aclose()
        if self.evaluations is not None:
            await self.evaluations.aclose()
        if self.executions is not None:
            await self.executions.aclose()
        await self.broker.aclose()
        await self.providers.aclose()
        if self.sandbox is not None and hasattr(self.sandbox, "aclose"):
            await self.sandbox.aclose()
        if self.git is not None:
            self.git.close()
        await self._scrub_before_the_end()
        await asyncio.to_thread(last_attempt, self.db)
        if self.health is not None:
            self.health.close()
        self.db.close()

    async def _scrub_before_the_end(self, limit_s: float = 3.0) -> None:
        """Text that was deleted a moment ago does not stay in the file until the next start. What takes longer than this goes on then."""
        end = time.monotonic() + limit_s
        try:
            if await asyncio.to_thread(forget.scrub_owed, self.db):
                await asyncio.to_thread(forget.scrub, self.db, lambda: time.monotonic() > end, limit_s)
        except Exception as exc:
            log.error("the search index could not be cleaned of deleted text at the end; it is done after the next start", exc_info=None if outcome.storage_trouble(exc) else exc)


def build_context(settings: Settings) -> AppContext:
    settings.ensure_dirs()
    db = Database(settings.db_path)
    migrate(db)
    auth = AuthService(db, ttl_hours=settings.session_ttl_hours, idle_hours=settings.session_idle_hours)
    connections = Connections(db, settings.connections)
    broker = JobBroker(db, connections=connections, token_ttl_hours=settings.worker_token_ttl_hours,
                       heartbeat_timeout_s=settings.worker_heartbeat_timeout_s, lease_s=settings.worker_lease_s,
                       max_output_chars=settings.worker_job_max_output_chars)

    def pool_factory(cfg: ProviderConfig) -> WorkerPoolProvider:
        return WorkerPoolProvider(cfg, broker, queue_timeout_s=settings.job_queue_timeout_s)

    providers = ProviderRegistry(db, worker_pool_factory=pool_factory, connections=connections)
    providers.seed_defaults(simulated=settings.seed_simulated_provider)
    if settings.providers_file:
        providers.load_file(settings.providers_file)

    retrieval = RetrievalService(db, settings.retrieval, settings.uploads_dir, settings.workspaces_dir)
    retrieval.reranker = reranking.build(reranking.chosen(db), providers)
    retrieval.embedder = embedding.build(embedding.chosen(db) or embedding.configured(settings.retrieval), providers, settings.retrieval)

    generations = GenerationRegistry()
    chat = ChatService(db, providers, retrieval, generations, settings.uploads_dir,
                       context_token_budget=settings.retrieval.context_token_budget,
                       log_prompts=settings.log_prompts, max_output_chars=settings.chat_max_output_chars)
    ctx = AppContext(
        settings=settings,
        db=db,
        health=storage.Health(db, settings.data_dir),
        auth=auth,
        providers=providers,
        connections=connections,
        broker=broker,
        retrieval=retrieval,
        generations=generations,
        chat=chat,
        login_limiter=DistinctLimiter(settings.login_max_failures, settings.login_window_s),
        login_user_limiter=SlidingWindowLimiter(settings.login_max_failures, settings.login_window_s),
        login_user_global_limiter=SlidingWindowLimiter(settings.login_max_failures * 10, settings.login_window_s),
        api_limiter=SlidingWindowLimiter(settings.api_rate_per_minute, 60),
        worker_limiter=SlidingWindowLimiter(600, 60),  # per authenticated worker
    )
    _wire_optional(ctx)
    return ctx


def _wire_optional(ctx: AppContext) -> None:
    """Attach workspace/sandbox/git/orchestration services."""
    from ..ops.overview import Operations

    ctx.operations = Operations(ctx)
    from ..evaluation.service import Evaluations

    ctx.evaluations = Evaluations(ctx)
    from ..agent.service import AgentService
    from ..gitops.service import GitService
    from ..orchestration.runner import Orchestrator
    from ..sandbox.service import ExecutionService, make_sandbox_backend
    from ..workspace.patches import PatchService
    from ..workspace.service import WorkspaceService

    s = ctx.settings
    ctx.workspace = WorkspaceService(ctx.db, s)
    ctx.workspace.on_change = ctx.retrieval.files_changed
    ctx.patches = PatchService(ctx.db, ctx.workspace, s.patch_backups_dir)
    ctx.sandbox = make_sandbox_backend(s)
    ctx.git = GitService(s, ctx.workspace, connections=ctx.connections)
    ctx.executions = ExecutionService(ctx.db, ctx.workspace, ctx.sandbox, s.sandbox, git_busy=ctx.git.is_busy, connections=ctx.connections)
    ctx.git.exec_active = ctx.executions.unprotected_running
    ctx.orchestrator = Orchestrator(ctx.db, ctx.providers, ctx.workspace, ctx.retrieval)
    ctx.agent = AgentService(ctx.db, s.agent, providers=ctx.providers, workspace=ctx.workspace, patches=ctx.patches,
                             executions=ctx.executions, retrieval=ctx.retrieval, orchestrator=ctx.orchestrator)
    ctx.chat.notes = ctx.agent.briefing
    ctx.chat.workspace = ctx.workspace
    from ..research.service import Research

    ctx.research = ctx.chat.research = Research(ctx.db, ctx.connections)
