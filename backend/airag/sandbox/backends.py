"""Sandbox execution backends.

* :class:`DisabledSandbox` – default. Execution is refused.
* :class:`DockerSandbox` – runs commands in locked-down containers via the
  Docker Engine API. Whoever holds the Docker socket is root-equivalent on the
  host, so this class should run inside the dedicated *broker* process, not in
  the web application (``sandbox.backend = "docker"`` in the app is intended
  for single-user development only).
* :class:`BrokerSandbox` – the application's client for the broker.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
import os
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ..aio import wait_for
from ..config import SandboxSettings
from ..workspace import safefs
from .docker_engine import DockerEngine, DockerError
from .spec import RunSpec, SpecError, container_body, validate_spec

log = logging.getLogger("airag.sandbox")


class SandboxUnavailable(Exception):
    pass


class SandboxBackend:
    name = "abstract"

    async def available(self) -> bool:
        return False

    def run(self, spec: RunSpec) -> AsyncIterator[dict[str, Any]]:
        raise NotImplementedError

    async def kill(self, execution_id: str) -> None:
        return None

    async def cleanup_orphans(self) -> int:
        return 0

    async def aclose(self) -> None:
        return None


class DisabledSandbox(SandboxBackend):
    name = "disabled"

    async def run(self, spec: RunSpec) -> AsyncIterator[dict[str, Any]]:  # type: ignore[override]
        raise SandboxUnavailable("code execution is disabled (sandbox.backend = 'disabled')")
        yield {}  # pragma: no cover


class DockerSandbox(SandboxBackend):
    name = "docker"

    def __init__(self, settings: SandboxSettings, workspaces_dir: str, *, uid: int = 0) -> None:
        self.settings = settings
        self.engine = DockerEngine(settings.docker_socket)
        self.workspaces_dir = workspaces_dir
        self.uid = uid or settings.uid
        self._running: dict[str, str] = {}
        self._ending: set[asyncio.Task[None]] = set()
        self._stopping = False
        self._cpus: int | None = None
        self._mine = os.path.normpath(settings.host_workspace_root or workspaces_dir) + "/"

    async def available(self) -> bool:
        if not await self.engine.ping():
            return False
        try:
            return await self.engine.image_exists(self.settings.image)
        except DockerError:
            return False

    def _host_path(self, project_id: str) -> tuple[str, bool]:
        local = os.path.join(self.workspaces_dir, project_id)
        if os.path.islink(local) or not os.path.isdir(local):
            raise SpecError("workspace does not exist or is not a directory")
        git = os.path.join(local, ".git")
        git_exists = os.path.isdir(git) and not os.path.islink(git)
        host_root = self.settings.host_workspace_root or self.workspaces_dir
        return os.path.join(host_root, project_id), git_exists

    async def run(self, spec: RunSpec) -> AsyncIterator[dict[str, Any]]:  # type: ignore[override]
        validate_spec(spec, self.settings)
        if self._cpus is None:
            self._cpus = await self.engine.cpus()
        if self._cpus:
            spec = dataclasses.replace(spec, cpus=min(spec.cpus, self._cpus))  # a machine with fewer processors than the limit
        host_ws, git_exists = self._host_path(spec.project_id)
        local_ws = os.path.join(self.workspaces_dir, spec.project_id)
        quota_bytes = max(0, self.settings.workspace_quota_mb) * 1024 * 1024
        body = container_body(spec, host_ws, git_dir_exists=git_exists, runtime=self.settings.runtime,
                              uid=self.uid, fsize_bytes=quota_bytes)
        # An already over-quota workspace may run (it must not grow beyond what it was at the start).
        quota_limit = max(quota_bytes, await asyncio.to_thread(safefs.tree_size, local_ws)) if quota_bytes else 0
        cid = await self.engine.create(body, name=f"airag-exec-{spec.execution_id[2:14]}")
        self._running[spec.execution_id] = cid
        t0 = time.monotonic()
        q: asyncio.Queue[tuple[int, bytes] | None] = asyncio.Queue(maxsize=1000)
        total = 0
        truncated = False
        status = "completed"
        exit_code: int | None = None

        async def pump() -> None:
            try:
                async for frame in self.engine.logs(cid, follow=True):
                    await q.put(frame)
            except DockerError as exc:
                log.warning("log stream ended: %s", exc)
            finally:
                await q.put(None)

        pump_task: asyncio.Task[None] | None = None
        quota_task: asyncio.Task[int] | None = None
        next_quota_check = 0.0
        scan_started = 0.0
        try:
            if self._stopping:  # while the container was being made: stop_all() did not see it
                yield {"type": "exit", "status": "interrupted", "exit_code": None, "error": "the sandbox was stopped"}
                return
            await self.engine.start(cid)
            if self._stopping:
                await self.engine.kill(cid)
            yield {"type": "started", "container": cid[:12]}
            pump_task = asyncio.create_task(pump())
            wait_task = asyncio.create_task(self.engine.wait(cid))
            deadline = t0 + spec.timeout_s
            logs_done = False
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    status = "timeout"
                    await self.engine.kill(cid)
                    break
                if quota_limit:
                    if quota_task is not None and quota_task.done():
                        try:
                            scanned = quota_task.result()
                        except Exception:
                            scanned = 0
                        quota_task = None
                        # Re-scan soon, but never spend more than ~1/3 of the time scanning a huge tree.
                        next_quota_check = time.monotonic() + max(0.1, 2 * (time.monotonic() - scan_started))
                        if scanned > quota_limit:
                            status = "quota"
                            await self.engine.kill(cid)
                            break
                    if quota_task is None and time.monotonic() >= next_quota_check:
                        scan_started = time.monotonic()
                        quota_task = asyncio.create_task(asyncio.to_thread(safefs.tree_size, local_ws))
                if logs_done and wait_task.done():
                    break
                try:
                    item = await wait_for(q.get(), timeout=min(remaining, 0.1 if quota_limit else 0.5))
                except TimeoutError:
                    if wait_task.done() and logs_done:
                        break
                    continue
                if item is None:
                    logs_done = True
                    if wait_task.done():
                        break
                    with contextlib.suppress(TimeoutError):
                        await wait_for(asyncio.shield(wait_task), timeout=max(0.1, deadline - time.monotonic()))
                    if wait_task.done():
                        break
                    continue
                stream, data = item
                if total >= spec.max_output_bytes:
                    truncated = True
                    continue
                piece = data[: spec.max_output_bytes - total]
                total += len(piece)
                if len(piece) < len(data):
                    truncated = True
                yield {"type": "output", "stream": "stderr" if stream == 2 else "stdout",
                       "data": piece.decode("utf-8", "replace")}
            if wait_task.done() and not wait_task.cancelled() and status not in ("timeout", "quota"):
                exit_code = wait_task.result()
            else:
                wait_task.cancel()
            if status not in ("timeout", "quota"):
                info = await self.engine.inspect(cid)
                st = info.get("State", {})
                if st.get("OOMKilled"):
                    status = "oom"
                exit_code = st.get("ExitCode", exit_code)
            result: dict[str, Any] = {"type": "exit", "status": status, "exit_code": exit_code,
                                      "truncated": truncated, "seconds": round(time.monotonic() - t0, 3)}
            if self._stopping:
                result.update(status="interrupted", exit_code=None, error="the sandbox was stopped")
            elif status == "quota":
                result["error"] = f"workspace quota exceeded ({self.settings.workspace_quota_mb} MB); execution stopped"
            yield result
        finally:
            if quota_task is not None:
                quota_task.cancel()
            if pump_task is not None:
                pump_task.cancel()
            # In a task of its own: when the application goes away, the web server cancels everything that is awaited here,
            # and the container would go on without anybody who knows it.
            end = asyncio.create_task(self._end(spec.execution_id, cid))
            self._ending.add(end)
            end.add_done_callback(self._ending.discard)
            await asyncio.shield(end)

    async def _end(self, execution_id: str, cid: str) -> None:
        with contextlib.suppress(Exception):
            await self.engine.kill(cid)
        with contextlib.suppress(Exception):
            await self.engine.remove(cid)
        self._running.pop(execution_id, None)

    async def stop_all(self) -> None:
        """No command outlives the process that watches it."""
        self._stopping = True
        for cid in list(self._running.values()):
            with contextlib.suppress(Exception):
                await self.engine.kill(cid)

    async def kill(self, execution_id: str) -> None:
        cid = self._running.get(execution_id)
        if cid:
            await self.engine.kill(cid)
            return
        for c in await self.engine.list_labeled(f"airag.execution={execution_id}"):
            await self.engine.kill(c["Id"])

    async def cleanup_orphans(self) -> int:
        """Containers of this installation that nobody waits for. Another installation on the same engine has other workspaces."""
        n = 0
        try:
            for c in await self.engine.list_labeled("airag.execution"):
                exec_id = c.get("Labels", {}).get("airag.execution")
                if exec_id in self._running or not any(str(m.get("Source", "")).startswith(self._mine) for m in c.get("Mounts") or []):
                    continue
                await self.engine.remove(c["Id"])
                n += 1
        except DockerError as exc:
            log.warning("orphan cleanup failed: %s", exc)
        return n

    async def aclose(self) -> None:
        await self.stop_all()
        if self._ending:
            await asyncio.wait(self._ending, timeout=8)
        for execution_id, cid in list(self._running.items()):
            await self._end(execution_id, cid)
        await self.engine.aclose()


class BrokerSandbox(SandboxBackend):
    """Application-side client of the sandbox broker (HTTP, shared bearer token)."""

    name = "broker"

    def __init__(self, settings: SandboxSettings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = settings
        token = os.environ.get(settings.broker_token_env, "")
        self._token = token
        self._client = httpx.AsyncClient(base_url=settings.broker_url.rstrip("/"), transport=transport,
                                         timeout=httpx.Timeout(10, read=None), trust_env=False)

    def _headers(self) -> dict[str, str]:
        if len(self._token) < 32:
            raise SandboxUnavailable(f"{self.settings.broker_token_env} is not set (>= 32 chars required)")
        return {"Authorization": f"Bearer {self._token}"}

    async def available(self) -> bool:
        try:
            r = await self._client.get("/v1/health", headers=self._headers(), timeout=5)
            return r.status_code == 200 and bool(r.json().get("ready"))
        except (httpx.HTTPError, SandboxUnavailable, ValueError):
            return False

    async def run(self, spec: RunSpec) -> AsyncIterator[dict[str, Any]]:  # type: ignore[override]
        try:
            async with self._client.stream("POST", "/v1/run", json=spec.to_dict(), headers=self._headers(),
                                           timeout=httpx.Timeout(10, read=spec.timeout_s + 60)) as r:
                if r.status_code != 200:
                    body = (await r.aread()).decode("utf-8", "replace")[:300]
                    raise SandboxUnavailable(f"broker refused execution ({r.status_code}): {body}")
                async for line in r.aiter_lines():
                    if line.strip():
                        yield json.loads(line)
        except httpx.HTTPError as exc:
            raise SandboxUnavailable(f"sandbox broker unreachable: {type(exc).__name__}") from exc

    async def kill(self, execution_id: str) -> None:
        with contextlib.suppress(httpx.HTTPError, SandboxUnavailable):
            await self._client.post(f"/v1/kill/{execution_id}", headers=self._headers(), timeout=10)

    async def cleanup_orphans(self) -> int:
        try:
            r = await self._client.post("/v1/cleanup", headers=self._headers(), timeout=30)
            return int(r.json().get("removed", 0)) if r.status_code == 200 else 0
        except (httpx.HTTPError, SandboxUnavailable, ValueError):
            return 0

    async def aclose(self) -> None:
        await self._client.aclose()
