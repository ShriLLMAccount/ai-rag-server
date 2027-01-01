"""Execution requests, approval, scheduling and output persistence (app side)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator, Callable
from typing import Any

from ..aio import wait_for
from ..config import SandboxSettings, Settings
from ..core.audit import audit
from ..core.connections import OUTSIDE, Connections
from ..core.later import Later
from ..db import Database, dumps, loads, new_id, now
from ..workspace.service import WorkspaceError, WorkspaceService
from .backends import BrokerSandbox, DisabledSandbox, DockerSandbox, SandboxBackend, SandboxUnavailable
from .spec import SpecError, build_spec

log = logging.getLogger("airag.executions")


def make_sandbox_backend(s: Settings) -> SandboxBackend:
    b = s.sandbox.backend
    if b == "broker":
        return BrokerSandbox(s.sandbox)
    if b == "docker":
        log.warning("sandbox.backend=docker: the application process holds the Docker socket (root-equivalent);"
                    " prefer the separate broker in deployments")
        return DockerSandbox(s.sandbox, str(s.workspaces_dir))
    return DisabledSandbox()


class ExecutionError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


class _Live:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.cond = asyncio.Condition()
        self.done = False

    async def push(self, ev: dict[str, Any]) -> None:
        async with self.cond:
            self.events.append(ev)
            if ev.get("type") == "end":
                self.done = True
            self.cond.notify_all()


class ExecutionService:
    def __init__(self, db: Database, ws: WorkspaceService, backend: SandboxBackend, settings: SandboxSettings,
                 git_busy: Callable[[str], bool] | None = None, connections: Connections | None = None) -> None:
        self.db = db
        self.connections = connections
        self.ws = ws
        self.backend = backend
        self.settings = settings
        self.git_busy = git_busy or (lambda project_id: False)
        # Running executions per project that started without a read-only .git (see GitService._quiesce).
        self._unprotected: dict[str, int] = {}
        self._sem = asyncio.Semaphore(max(1, settings.max_concurrent))
        self._live: dict[str, _Live] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._cancelled: set[str] = set()  # cancel was asked for while the command ran
        self._later = Later()
        self._after: set[asyncio.Task[None]] = set()
        self._stopping = False

    @property
    def enabled(self) -> bool:
        return not isinstance(self.backend, DisabledSandbox)

    async def recover_on_startup(self) -> None:
        self.db.execute("UPDATE executions SET status='interrupted', finished_at=?, error='application restarted'"
                        " WHERE status IN ('running','queued')", (now(),))
        if self.enabled:
            with contextlib.suppress(Exception):
                await self.backend.cleanup_orphans()

    def unprotected_running(self, project_id: str) -> bool:
        """True while an execution that started without a read-only ``.git`` is still active for the project."""
        return self._unprotected.get(project_id, 0) > 0

    def _git_dir_protected(self, project_id: str) -> bool:
        gd = os.path.join(self.ws.root(project_id), ".git")
        return os.path.isdir(gd) and not os.path.islink(gd)

    def get(self, project_id: str, exec_id: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM executions WHERE id = ? AND project_id = ?", (exec_id, project_id))
        if r is None:
            raise ExecutionError("execution not found", 404)
        d = dict(r)
        d["command"] = loads(d.pop("command_json"), {})
        d["limits"] = loads(d.pop("limits_json"), {})
        return d

    def list(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT id, command_json, status, origin, exit_code, created_at, started_at,"
                             " finished_at, output_truncated, error FROM executions WHERE project_id = ?"
                             " ORDER BY created_at DESC LIMIT 100", (project_id,))
        out = []
        for r in rows:
            d = dict(r)
            d["command"] = loads(d.pop("command_json"), {})
            out.append(d)
        return out

    def request(self, project_id: str, *, command: str | None = None, argv: list[str] | None = None,
                origin: str = "user", user_id: str = "", timeout_s: int | None = None,
                memory_mb: int | None = None, cpus: float | None = None, network: bool = False) -> dict[str, Any]:
        if not self.enabled:
            raise ExecutionError("code execution is disabled on this server (sandbox.backend = 'disabled')", 503)
        if (command is None) == (argv is None):
            raise ExecutionError("provide exactly one of command or argv")
        if command is not None:
            if not command.strip() or len(command) > 8000 or "\x00" in command:
                raise ExecutionError("invalid command")
            argv = ["/bin/sh", "-c", command]
        assert argv is not None
        self._offline(network)
        self.ws.ensure(project_id)
        self._writable(project_id)
        if self.git_busy(project_id):
            raise ExecutionError("a git init/clone is running for this project; retry in a moment", 409)
        eid = new_id("x_")
        try:
            spec = build_spec(self.settings, execution_id=eid, project_id=project_id, argv=argv,
                              timeout_s=timeout_s, cpus=cpus, memory_mb=memory_mb, network=network)
        except SpecError as exc:
            raise ExecutionError(str(exc)) from exc
        # Model-originated commands always require a separate explicit approval.
        status = "pending_approval" if origin != "user" else "queued"
        self.db.execute(
            "INSERT INTO executions(id, project_id, command_json, status, origin, requested_by, limits_json,"
            " created_at) VALUES (?,?,?,?,?,?,?,?)",
            (eid, project_id, dumps({"argv": argv, "display": command or " ".join(argv)}), status, origin, user_id,
             dumps({k: v for k, v in spec.to_dict().items() if k not in ("argv", "env")}), now()),
        )
        audit(self.db, user_id or origin, "execution_requested", "execution", eid, project_id=project_id,
              origin=origin, command=(command or " ".join(argv))[:500])
        if status == "queued":
            self._start(project_id, eid, spec)
        return self.get(project_id, eid)

    def _writable(self, project_id: str) -> None:
        try:
            self.ws.check_writable(project_id)  # a command can change files
        except WorkspaceError as exc:
            raise ExecutionError(exc.message, exc.status) from exc

    def _offline(self, network: bool) -> None:
        if network and self.connections is not None and (why := self.connections.blocks(OUTSIDE)):
            raise ExecutionError(f"{why}, so no command gets network access", 409)

    def approve(self, project_id: str, exec_id: str, user_id: str) -> dict[str, Any]:
        with self.db.tx() as c:
            r = c.execute("SELECT * FROM executions WHERE id=? AND project_id=?", (exec_id, project_id)).fetchone()
            if r is None:
                raise ExecutionError("execution not found", 404)
            self._offline(loads(r["limits_json"], {}).get("network") == "bridge")
            self._writable(project_id)
            if r["status"] != "pending_approval":
                raise ExecutionError(f"execution is {r['status']}", 409)
            c.execute("UPDATE executions SET status='queued', approved_by=? WHERE id=?", (user_id, exec_id))
        cmd = loads(r["command_json"], {})
        lim = loads(r["limits_json"], {})
        spec = build_spec(self.settings, execution_id=exec_id, project_id=project_id, argv=cmd["argv"],
                          timeout_s=lim.get("timeout_s"), cpus=lim.get("cpus"), memory_mb=lim.get("memory_mb"),
                          network=lim.get("network") == "bridge")
        audit(self.db, user_id, "execution_approved", "execution", exec_id)
        self._start(project_id, exec_id, spec)
        return self.get(project_id, exec_id)

    def reject(self, project_id: str, exec_id: str, user_id: str) -> dict[str, Any]:
        cur = self.db.execute("UPDATE executions SET status='rejected', finished_at=? WHERE id=? AND project_id=?"
                              " AND status='pending_approval'", (now(), exec_id, project_id))
        if cur.rowcount != 1:
            raise ExecutionError("execution is not awaiting approval", 409)
        audit(self.db, user_id, "execution_rejected", "execution", exec_id)
        return self.get(project_id, exec_id)

    def _start(self, project_id: str, exec_id: str, spec: Any) -> None:
        live = _Live()
        self._live[exec_id] = live
        task = asyncio.get_running_loop().create_task(self._run(project_id, exec_id, spec, live))
        self._tasks[exec_id] = task
        if not self._git_dir_protected(project_id):
            self._unprotected[project_id] = self._unprotected.get(project_id, 0) + 1

            def _release(_: asyncio.Task[None]) -> None:
                n = self._unprotected.get(project_id, 1) - 1
                if n > 0:
                    self._unprotected[project_id] = n
                else:
                    self._unprotected.pop(project_id, None)

            task.add_done_callback(_release)

    async def _run(self, project_id: str, exec_id: str, spec: Any, live: _Live) -> None:
        output: list[str] = []
        size = 0
        truncated = False
        status, exit_code, error = "failed", None, None
        try:
            async with self._sem:
                self.db.execute("UPDATE executions SET status='running', started_at=? WHERE id=?", (now(), exec_id))
                await live.push({"type": "status", "status": "running"})
                async for ev in self.backend.run(spec):
                    if ev.get("type") == "output":
                        data = ev.get("data", "")
                        room = self.settings.max_output_bytes - size
                        if room > 0:
                            piece = data[:room]
                            output.append(piece)
                            size += len(piece)
                        if len(data) > max(room, 0):
                            truncated = True
                        await live.push(ev)
                    elif ev.get("type") == "exit":
                        status = ev.get("status", "failed")
                        exit_code = ev.get("exit_code")
                        truncated = truncated or bool(ev.get("truncated"))
                        error = ev.get("error")
                        # The end of the killed container can be seen before cancel() gets to cancel this task.
                        if exec_id in self._cancelled and exit_code != 0:
                            status, error = "cancelled", "cancelled"
                    elif ev.get("type") == "started":
                        self.db.execute("UPDATE executions SET container_id=? WHERE id=?", (ev.get("container"), exec_id))
        except SandboxUnavailable as exc:
            status, error = "failed", str(exc)
        except asyncio.CancelledError:
            status, error = ("interrupted", "application stopped") if self._stopping else ("cancelled", "cancelled")
            with contextlib.suppress(Exception):
                await self.backend.kill(exec_id)
        except Exception as exc:
            log.exception("execution failed")
            status, error = "failed", f"{type(exc).__name__}: {str(exc)[:300]}"
        finally:
            row = (status, exit_code, "".join(output), int(truncated), error, now(), exec_id)
            try:  # the command may have filled the disk itself
                self._later.write(f"command {exec_id}", lambda: self.db.execute(
                    "UPDATE executions SET status=?, exit_code=?, output=?, output_truncated=?, error=?, finished_at=?"
                    " WHERE id=?", row))
            finally:
                self._tasks.pop(exec_id, None)
                self._cancelled.discard(exec_id)
                await live.push({"type": "end", "status": status, "exit_code": exit_code, "error": error,
                                 "truncated": truncated})

            async def _forget() -> None:
                await asyncio.sleep(300)
                self._live.pop(exec_id, None)

            async def _changed() -> None:
                await asyncio.to_thread(self.ws.changed, project_id)

            with contextlib.suppress(RuntimeError):
                for after in (_changed(), _forget()):
                    task = asyncio.get_running_loop().create_task(after)
                    self._after.add(task)
                    task.add_done_callback(self._after.discard)

    async def cancel(self, project_id: str, exec_id: str, user_id: str) -> dict[str, Any]:
        self.get(project_id, exec_id)
        task = self._tasks.get(exec_id)
        if task is not None:
            self._cancelled.add(exec_id)
        await self.backend.kill(exec_id)
        if task is not None:
            task.cancel()
        audit(self.db, user_id, "execution_cancelled", "execution", exec_id)
        return self.get(project_id, exec_id)

    async def aclose(self) -> None:
        """Before the database closes: a command does not outlive the application, and its end is written down."""
        self._stopping = True
        tasks = list(self._tasks.values())
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=8)
        await self._later.aclose()

    def live_output(self, exec_id: str) -> str | None:
        """What a command has printed so far; None when it is over (the output is then in the database)."""
        live = self._live.get(exec_id)
        if live is None or live.done:
            return None
        return "".join(ev["data"] for ev in live.events if ev.get("type") == "output")

    async def wait(self, exec_id: str, timeout: float = 600) -> None:
        task = self._tasks.get(exec_id)
        if task is not None:
            await wait_for(asyncio.shield(task), timeout)

    async def subscribe(self, project_id: str, exec_id: str) -> AsyncIterator[dict[str, Any]]:
        live = self._live.get(exec_id)
        if live is None:
            d = self.get(project_id, exec_id)
            yield {"type": "output", "stream": "stdout", "data": d["output"]}
            yield {"type": "end", "status": d["status"], "exit_code": d["exit_code"], "error": d["error"]}
            return
        idx = 0
        while True:
            async with live.cond:
                while idx >= len(live.events) and not live.done:
                    await live.cond.wait()
                batch = live.events[idx:]
                idx = len(live.events)
                done = live.done
            for ev in batch:
                yield ev
            if done and idx >= len(live.events):
                return
