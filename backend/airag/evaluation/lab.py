"""A whole application of its own for one scenario: new directory, new database, one invented user, no connection to anything.

``Lab.check`` notes what was expected and what came out. The list of these pairs is the result of a scenario; its fingerprint is the same in
every run, so nothing that varies (identifiers, durations) may be given to it.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from ..config import AgentSettings, RetrievalSettings, SandboxSettings, Settings
from ..core.chat import SendOptions
from ..core.context import AppContext, build_context
from ..db import new_id, now
from ..providers.base import ProviderConfig
from .scripted import Clock, Reply, ScriptedProvider, ScriptedSandbox, install

USER, OTHER = "tester", "second"
PASSWORD = "only-for-this-evaluation"  # noqa: S105 - of an invented user in a directory that is deleted at the end
WAIT = 20.0  # a scenario that needs longer for one step hangs


class Lab:
    def __init__(self, root: Path, clock: Clock) -> None:
        self.root, self.clock = root, clock
        self.n = 0
        self.checks: list[dict[str, Any]] = []
        self.models: dict[str, tuple[ScriptedProvider, dict[str, Any]]] = {}
        self.answer: Callable[[str, Any], tuple[str, int]] | None = None
        self.ctx: AppContext = None  # type: ignore[assignment]
        self.app: Any = None

    # -- the application -----------------------------------------------------------------------------------------------------------------
    def settings(self) -> Settings:
        """Only the defaults of the program: no file and no variable of the installation has an influence."""
        return Settings(data_dir=self.root / f"data{self.n}", public_base_url="http://evaluation.invalid", connections="normal", seed_simulated_provider=False,
                        log_level="ERROR", sandbox=SandboxSettings(), retrieval=RetrievalSettings(), agent=AgentSettings())

    async def open(self) -> Lab:
        from ..api.app import create_app

        self.ctx = build_context(self.settings())
        if not self.ctx.auth.user_count():
            self.ctx.auth.create_user(USER, PASSWORD, is_admin=True)
        for name, (p, kw) in self.models.items():  # the same models as before the restart, with what they were asked
            q = install(self.ctx, name, p.replies, **kw)
            q.requests, q.gate, q.half = p.requests, None, None
            self.models[name] = (q, kw)
        self.sandbox(self.answer)
        await self.ctx.startup(background=False)
        self.app = create_app(self.ctx, background=False)
        return self

    async def close(self) -> None:
        await asyncio.wait_for(self.ctx.shutdown(), WAIT)

    async def restart(self) -> None:
        """Stop and start again, in order."""
        await self.close()
        await self.open()

    async def crash(self) -> None:
        """Go on with what is on the disk at this moment, as after a power failure. What the old process still does reaches nobody."""
        old, before = self.ctx, self.settings().data_dir
        self.n += 1
        shutil.copytree(before, self.settings().data_dir, symlinks=True, ignore=shutil.ignore_patterns(".lock", ".server.lock", ".ops.lock"))
        for _, (p, _) in self.models.items():
            for gate in (p.gate, p.half):
                if gate is not None:
                    gate.set()
        logging.disable(logging.CRITICAL)
        try:
            await asyncio.wait_for(old.shutdown(), WAIT)
        finally:
            logging.disable(logging.NOTSET)
        await self.open()

    # -- what a scenario needs -----------------------------------------------------------------------------------------------------------
    @property
    def user(self) -> str:
        return str(self.ctx.db.scalar("SELECT id FROM users WHERE username = ?", (USER,)))

    def model(self, name: str, *replies: Reply, **kw: Any) -> ScriptedProvider:
        p = install(self.ctx, name, list(replies), **kw)
        self.models[name] = (p, kw)
        return p

    def http_provider(self, name: str, server: Any, **config: Any) -> Any:
        """The adapter that real servers are asked with. ``server`` answers in this process, so that no connection is made."""
        base = config.pop("base_url", f"https://{name}.example.invalid/v1")
        self.ctx.providers.upsert(ProviderConfig(id=name, kind="openai_compatible", display_name=name, locality=config.pop("locality", "cloud"), base_url=base,
                                                 approved_classifications=config.pop("approved", ["public"]),
                                                 config={"keyless": True, "trust_env_proxy": False, "max_retries": 0, "models": ["m"], **config}))
        p: Any = self.ctx.providers.get(name)
        p._transport = httpx.MockTransport(server)
        return p

    def sandbox(self, answer: Callable[[str, Any], tuple[str, int]] | None) -> ScriptedSandbox | None:
        self.answer = answer
        if answer is None or self.ctx.executions is None:
            return None
        self.ctx.executions.backend = box = ScriptedSandbox(self.ctx.settings.workspaces_dir, answer)
        return box

    async def project(self, files: dict[str, str], classification: str = "private", *, index: bool = True, owner: str = "") -> dict[str, Any]:
        pid, t = new_id("p_"), now()
        self.ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                            (pid, owner or self.user, "synthetic", classification, t, t))
        self.ctx.workspace.ensure(pid)
        for path, text in files.items():
            self.ctx.workspace.write(pid, path, text)
        if index:
            await self.ctx.retrieval.index_project(pid)
        return dict(self.ctx.db.one("SELECT * FROM projects WHERE id = ?", (pid,)) or {})

    def conversation(self, provider: str, project: dict[str, Any] | None = None, *, classification: str = "private", grounding: str = "", **settings: Any) -> str:
        cid, t = new_id("c_"), now()
        self.ctx.db.execute(
            "INSERT INTO conversations(id, owner_id, project_id, title, provider_id, model, classification, settings_json, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (cid, self.user, project["id"] if project else None, "t", provider, "scripted", project["classification"] if project else classification,
             json.dumps({**({"grounding": grounding} if grounding else {}), **settings}), t, t))
        return cid

    async def start(self, cid: str, text: str, **opts: Any) -> Any:
        """Ask, and return the answer that is being written."""
        res = await self.ctx.chat.send(self.user, cid, text, SendOptions(**opts))
        return self.ctx.generations.get(res["message_id"])

    async def ask(self, cid: str, text: str, **opts: Any) -> dict[str, Any]:
        """Ask, and wait for the stored answer."""
        gen = await self.start(cid, text, **opts)
        await self.finished(gen)
        return self.message(gen.message_id)

    async def finished(self, gen: Any) -> None:
        async def wait() -> None:
            async for _ in gen.subscribe():
                pass
        await asyncio.wait_for(wait(), WAIT)

    def message(self, message_id: str) -> dict[str, Any]:
        cid = self.ctx.db.scalar("SELECT conversation_id FROM messages WHERE id = ?", (message_id,))
        return next(m for m in self.ctx.chat.history(cid) if m["id"] == message_id)

    async def until(self, event: asyncio.Event) -> None:
        await asyncio.wait_for(event.wait(), WAIT)

    async def api(self, method: str, path: str, *, user: str = USER, **kw: Any) -> httpx.Response:
        """One request over the real HTTP interface, signed in."""
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://evaluation.invalid") as c:
            r = await c.post("/api/auth/login", json={"username": user, "password": PASSWORD})
            r.raise_for_status()
            c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
            return await c.request(method, path, **kw)

    # -- runs of the agent ----------------------------------------------------------------------------------------------------------------
    def agent_run(self, project: dict[str, Any], provider: str, request: str, **kw: Any) -> dict[str, Any]:
        return dict(self.ctx.agent.create(self.user, project, request=request, kind="bugfix", roles={"default": {"provider_id": provider}},
                                          **{"add_tests": False, "strategy": "standard", "plan": "always", "acceptance_tests": "never", **kw}))

    async def settle(self, run_id: str) -> dict[str, Any]:
        """Let the engine work until a person is needed."""
        await asyncio.wait_for(self.ctx.agent.engine.drive(run_id), WAIT)
        return dict(self.ctx.agent.get(self.user, run_id))

    async def decide(self, run: dict[str, Any], decision: str = "approve", **kw: Any) -> dict[str, Any]:
        a = run["approval"]
        self.ctx.agent.decide(self.user, run["id"], a["id"], decision=decision, digest=kw.pop("digest", a["digest"]), **kw)
        return await self.settle(run["id"])

    # -- the result -----------------------------------------------------------------------------------------------------------------------
    def check(self, what: str, got: Any, expected: Any = True) -> bool:
        ok = got == expected
        self.checks.append({"what": what, "ok": ok, "expected": expected, "got": got})
        return ok


def fingerprint(checks: list[dict[str, Any]]) -> str:
    """Of what was observed. Two runs of one version have the same one."""
    return hashlib.sha256(json.dumps([[c["what"], c["got"]] for c in checks], sort_keys=True, default=str).encode()).hexdigest()[:16]
