"""Common parts of the scripts of this review. AIRAG_SOURCE: the checked out source (default: three directories up, folder 9b72d87).

No container and no network: the harness of the project's own tests runs the test command directly. Everything it runs is text of these scripts.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

SRC = Path(os.environ.get("AIRAG_SOURCE") or Path(__file__).resolve().parents[3] / "9b72d87")
sys.dont_write_bytecode = True
sys.path[:0] = [str(SRC / "backend"), str(SRC / "workers" / "common"), str(SRC / "tests")]

from airag.config import load_settings  # noqa: E402
from airag.core.context import build_context  # noqa: E402
from fixtures.agent_harness import Harness  # noqa: E402

from tasks import CMD, Task  # noqa: E402

if not Path(sys.modules["airag"].__file__).is_relative_to(SRC):  # another installed copy must never be measured by mistake
    raise SystemExit(f"wrong source: {sys.modules['airag'].__file__}; import lab before airag")

logging.disable(logging.CRITICAL)
ROLE = {"You plan software": "planner", "You are a careful programmer. You make": "implementer", "You are a careful programmer. A change": "repairer", "You write tests.": "test_author",
        "You write documentation": "documenter", "You write acceptance": "acceptance_author", "You check acceptance": "recheck", "You check whether": "evaluator", "You work out": "arbiter"}


def role_of(req: Any) -> str:
    text = req.messages[0]["content"]
    return next((r for start, r in ROLE.items() if text.startswith(start)), "?")


class Script:
    """Answers by role; each role has a list, its last entry again and again. ``asked``: every request that arrived, in order."""

    def __init__(self, **by_role: Any) -> None:
        self.by_role = {k: v if isinstance(v, list) else [v] for k, v in by_role.items()}
        self.asked: list[str] = []
        self.requests: list[Any] = []

    def __call__(self, req: Any) -> str:
        role = role_of(req)
        self.asked.append(role)
        self.requests.append(req)
        list_ = self.by_role.get(role) or self.by_role.get({"repairer": "implementer"}.get(role, ""), [])
        n = sum(r == role for r in self.asked) - 1
        if role == "repairer" and "repairer" not in self.by_role:
            n += sum(r == "implementer" for r in self.asked)
        if not list_:
            raise AssertionError(f"no answer for {role}")
        a = list_[min(n, len(list_) - 1)]
        return a(req) if callable(a) else a


def plan_of(t: Task) -> str:
    return json.dumps({"understanding": "What the task says.", "steps": [{"title": "Make the change", "description": "As the task says.", "kind": "tests" if t.kind == "tests" else "code",
                                                                          "files": t.plan_files, "depends_on": []}], "assumptions": [], "questions": []})


def settings_at(tmp: str) -> Any:
    return load_settings(env={"AIRAG_DATA_DIR": f"{tmp}/data", "AIRAG_LOG_JSON": "false", "AIRAG_WORKER_API_ON_MAIN": "true"})


async def open_lab(tmp: str) -> Harness:
    ctx = build_context(settings_at(tmp))
    h = Harness(ctx)
    await ctx.startup(background=False)
    return h


async def reopen(h: Harness, script: Any, **kw: Any) -> Harness:
    """The normal way: close the context, build it again on the same data."""
    for x in list(h.agent.engine._running.values()):
        x.cancel()
    await asyncio.sleep(0)
    await h.ctx.agent.aclose()
    h.ctx.db.close()
    ctx = build_context(h.ctx.settings)
    new = Harness(ctx)
    new.model(script, **kw)
    await ctx.startup(background=False)
    return new


def options(run: dict[str, Any]) -> dict[str, Any]:
    """What a person who agrees with everything sends."""
    a = run["approval"]
    cmd = a["data"].get("command") or CMD
    return {"plan": {"run_baseline": True, "command": cmd}, "patch": {"run_tests": True, "command": cmd, "acknowledge": True}, "execution": {}, "final": {"acknowledge": True}}[a["kind"]]


def files_of(h: Harness, pid: str) -> dict[str, str]:
    root = h.ctx.settings.workspaces_dir / pid
    return {p.relative_to(root).as_posix(): p.read_text() for p in sorted(root.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


async def through(h: Harness, run: dict[str, Any], *, stop: Callable[[dict[str, Any]], bool] = lambda r: False, limit: int = 40) -> dict[str, Any]:
    """Say yes until the run ends, stops, or ``stop`` says so."""
    run = await h.settle(run)
    for _ in range(limit):
        if run["approval"] is None or run["state"] in ("BLOCKED", "PAUSED") or stop(run):
            return run
        run = await h.go(run, **options(run))
    raise AssertionError("does not end")


def says(run: dict[str, Any]) -> dict[str, Any]:
    done = run.get("completion") or {}
    return {"state": run["state"], "code": run["reason_code"], "reason": run["reason"][:400], "next": run["next"], "tests_text": run["result"].get("tests_text"), "tests_show": run["result"].get("tests_show"),
            "verified": bool(run["result"].get("verified")), "applied": bool(run["result"].get("applied")), "level": done.get("level"), "level_text": done.get("text"),
            "points": {r["key"]: r["state"] for r in run["requirements"]}, "requests": run["usage"]["requests"], "repairs": sum(i["repairs"] for i in run["items"])}


def fresh() -> tempfile.TemporaryDirectory[str]:
    return tempfile.TemporaryDirectory(prefix="lab-")
