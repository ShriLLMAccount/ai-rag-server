#!/usr/bin/env python3
"""Measure the coding agent on small invented tasks with acceptance tests that it never sees.

    python scripts/coding_eval.py run --data rc6 --split dev --mode agent --llm-url http://127.0.0.1:18080/v1 --model NAME --out agent.jsonl
    python scripts/coding_eval.py run --split dev --mode single ... --out single.jsonl     # one request, no tests, no correction
    python scripts/coding_eval.py run ... --app-root ../other-version                      # the same tasks with another version of the application
    python scripts/coding_eval.py table agent.jsonl single.jsonl

Each finished task is one line in ``--out``; the same call again continues with the tasks that are missing. ``--blind`` prints no result (for
held-out tasks while the agent is still being changed). The tasks themselves are checked and frozen by ``coding_tasks.py``.

``run`` uses the application itself: the agent service, its approvals and the Docker sandbox. **It approves every step by itself.** That is
only acceptable because each task lives in a temporary directory that is deleted afterwards; the application has no such function. Code
written by a model is executed in the sandbox only, also for the acceptance tests.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import logging
import math
import os
import random
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coding_tasks import SETS, SPLITS, Task, by_requirement, hidden_names, tasks

ROOT = Path(__file__).resolve().parents[1]
KIND = {"bug": "bugfix"}
ACCEPT = "python -m pytest -v --tb=short -p no:cacheprovider"
STEP_STOPS = ("unusable_answers", "no_change", "no_progress", "repair_limit", "no_result")


# -- run ------------------------------------------------------------------------------------------------------------------
class Bench:
    """One application with one project. Stands in for the person: approves what a person would approve after reading it."""

    def __init__(self, task: Task, a: argparse.Namespace) -> None:
        self.task, self.a = task, a
        self.tmp = Path(tempfile.mkdtemp(prefix="airag-coding-"))
        self.trace: list[Any] = []  # for reading afterwards what the model said; not part of the result
        self.seen: dict[str, Any] = {"approvals": 0, "asked": 0, "answered": False, "restarts": 0, "stops": [], "warnings": [], "left_out": 0, "kept": 0}
        self.rid = self.pid = ""

    async def open(self) -> None:
        from airag.config import load_settings
        from airag.core.context import build_context
        from airag.providers.base import ProviderConfig

        self.ctx = build_context(load_settings(env={
            "AIRAG_DATA_DIR": str(self.tmp / "data"), "AIRAG_LOG_LEVEL": "ERROR", "AIRAG_SANDBOX__BACKEND": "docker"}))
        if not self.ctx.db.scalar("SELECT id FROM users LIMIT 1"):
            self.ctx.auth.create_user("bench", "synthetic-password-1234")
            model = {"id": self.a.model, "context_length": self.a.context, "max_output_tokens": self.a.answer, **json.loads(self.a.model_config)}
            self.ctx.providers.upsert(ProviderConfig(
                id="model", kind="openai_compatible", display_name="model", locality="local", base_url=self.a.llm_url,
                approved_classifications=["public", "private"], config={"timeout_s": 1800, "models": [model], "default_model": self.a.model}))
        self.user = self.ctx.db.scalar("SELECT id FROM users LIMIT 1")
        engine = self.ctx.agent.engine

        def own(project_id: str) -> None:  # in a deployment the application has the user id of the sandbox
            _give(Path(self.ctx.workspace.ensure(project_id)))

        engine._own_test_copy = own

        async def nothing() -> int:  # it would stop the containers of another benchmark on the same Docker engine
            return 0

        self.ctx.sandbox.cleanup_orphans = nothing

    def project(self) -> dict[str, Any]:
        from airag.db import new_id, now

        pid, t = new_id("p_"), now()
        self.ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES (?,?,?,'private',?,?)",
                            (pid, self.user, self.task.id, t, t))
        self.ctx.workspace.ensure(pid)
        for path, text in self.task.project.items():
            self.ctx.workspace.write(pid, path, text)
        return dict(self.ctx.db.one("SELECT * FROM projects WHERE id=?", (pid,)))

    async def close(self) -> None:
        await self.ctx.sandbox.aclose()
        self.ctx.db.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # .. the agent ........................................................................................................
    async def drive(self, rid: str) -> dict[str, Any]:
        await self.ctx.agent.engine.drive(rid)
        return self.ctx.agent.get(self.user, rid)

    async def restart(self, rid: str) -> None:
        """Stop in the middle of a request, forget everything in memory, start again."""
        work = asyncio.create_task(self.ctx.agent.engine.drive(rid))
        last = "SELECT status FROM agent_steps WHERE run_id=? ORDER BY seq DESC LIMIT 1"
        while self.ctx.db.scalar(last, (rid,)) != "running" and not work.done():  # noqa: ASYNC110 - nobody signals it
            await asyncio.sleep(0.05)
        await asyncio.sleep(2)
        for t in [work, *self.ctx.agent.engine._running.values()]:
            t.cancel()
        await asyncio.gather(work, return_exceptions=True)
        await self.ctx.sandbox.aclose()
        self.ctx.db.close()
        await self.open()
        await self.ctx.startup(background=False)
        self.seen["restarts"] += 1

    def options(self, create: Any) -> dict[str, Any]:
        """What only some versions of the application know."""
        known, wanted = inspect.signature(create).parameters, {"strategy": self.a.strategy, **json.loads(self.a.options)}
        return {k: v for k, v in wanted.items() if k in known and v != ""}

    async def agent(self) -> dict[str, Any]:
        t, a = self.task, self.a
        project = self.project()
        self.pid = project["id"]
        service = self.ctx.agent
        run = service.create(
            self.user, project, request=t.head["request"], kind=KIND.get(t.head["kind"], t.head["kind"]), spec=t.head.get("spec", ""),
            criteria=t.head.get("criteria"), test_command=t.head.get("test", ""), skip_planning=a.one_step, roles={"default": {"provider_id": "model", "model": a.model}},
            budget={"answer_tokens": a.answer, "max_requests": a.max_requests, "max_repairs": a.repairs, "test_timeout_s": 60, "request_timeout_s": 1800,
                    "context_tokens": a.context}, **self.options(service.create))
        self.rid = rid = run["id"]
        run = await self.drive(rid)
        replans = 0
        for _ in range(60):
            service = self.ctx.agent
            state, approval = run["state"], run["approval"]
            if state in ("COMPLETED", "FAILED", "CANCELLED"):
                break
            if state in ("BLOCKED", "PAUSED"):
                self.seen["stops"].append(f"{run['reason_code']}: {run['reason'][:300]}")
                if run["reason_code"] == "question" and self.seen["asked"] < 3:
                    self.seen["asked"] += 1
                    service.resume(self.user, rid, note=self.answer())
                    run = await self.drive(rid)
                    continue
                if run["reason_code"] == "restarted":
                    service.resume(self.user, rid)
                    run = await self.drive(rid)
                    continue
                if run["reason_code"] in STEP_STOPS and self.seen["left_out"] + self.seen["kept"] < 6:
                    # No hint is ever given. The only help are the two buttons that the page offers: keep a change although its tests fail
                    # (then the result is not called verified), or leave a step without a change out, and go on.
                    there = self.ctx.db.scalar("SELECT COUNT(*) FROM agent_approvals WHERE run_id=? AND item_id=? AND kind='patch' AND status='approved'", (rid, run["item_id"]))
                    self.seen["kept" if there else "left_out"] += 1
                    service.resume(self.user, rid, action="accept" if there else "skip")
                    run = await self.drive(rid)
                    continue
                break
            if approval is None:
                run = await self.drive(rid)
                continue
            self.seen["approvals"] += 1
            opt: dict[str, Any] = {}
            decision, note = "approve", ""
            if approval["kind"] == "plan":
                questions = [n for n in run["notes"] if n["kind"] == "question" and not n["answer"]]
                if questions and replans < 2:
                    self.seen["asked"] += 1
                    replans += 1
                    decision, note = "reject", self.answer()
                    opt = {"answers": {q["id"]: note for q in questions}}
                else:
                    command = self.command(approval)
                    opt = {"command": command, "run_baseline": bool(command), "ignore_questions": True}
            elif approval["kind"] == "patch":
                # A person would look closely at a warning. The benchmark accepts everything, so that mistakes show in the result.
                self.seen["warnings"] += [w["code"] for w in approval.get("warnings") or approval.get("data", {}).get("warnings", [])]
                command = self.command(approval)
                opt = {"run_tests": bool(command), "command": command, "acknowledge": True}
            elif approval["kind"] == "final" and approval.get("needs_confirmation"):
                opt = {"acknowledge": True}  # taken although the application says that it is not fulfilled: a false claim would be another matter
            service.decide(self.user, rid, approval["id"], decision=decision, digest=approval["digest"], note=note, **opt)
            if t.head.get("restart") and approval["kind"] == "plan" and decision == "approve" and not self.seen["restarts"]:
                while service.get(self.user, rid)["state"] == "TESTING":  # the tests before the change
                    await self.ctx.agent.engine.drive(rid)
                    if service.get(self.user, rid)["state"] in ("READY", "GENERATING"):
                        break
                await self.restart(rid)
            run = await self.drive(rid)
        return self.facts(run)

    def command(self, approval: dict[str, Any]) -> str:
        """The command that the page shows, as most people would accept it."""
        return str(approval["data"].get("command") or self.task.head.get("test", ""))

    def answer(self) -> str:
        if self.task.head.get("expect") == "ask":
            self.seen["answered"] = True
            return str(self.task.head["answer"])
        return "There is nothing more to say. Decide it yourself according to the request."

    def facts(self, run: dict[str, Any]) -> dict[str, Any]:
        db, rid = self.ctx.db, run["id"]
        kinds = {r["kind"]: r["n"] for r in db.query("SELECT type AS kind, COUNT(*) AS n FROM agent_events WHERE run_id=? GROUP BY type", (rid,))}
        tools = db.query("SELECT message AS text FROM agent_events WHERE run_id=? AND type='answer_refused'", (rid,))
        self.trace = [dict(r) for r in db.query(
            "SELECT seq, phase, kind, role, status, est_prompt_tokens, context_json, prompt_tokens, completion_tokens, output_text, detail_json, error FROM agent_steps WHERE run_id=? ORDER BY seq", (rid,))]
        return {
            "state": run["state"], "reason_code": run["reason_code"], "reason": run["reason"][:500], "applied": bool(run["result"].get("applied")),
            "claims_verified": bool(run["result"].get("verified")) and run["state"] == "COMPLETED",
            "requests": run["usage"]["requests"], "input_tokens": run["usage"]["measured_input_tokens"], "output_tokens": run["usage"]["measured_output_tokens"],
            "tool_calls": run["usage"]["tool_calls"], "executions": run["usage"]["executions"], "active_s": round(run["usage"]["active_s"], 1),
            "repairs": sum(i["repairs"] for i in run["items"]), "steps": len(run["items"]), "refused_answers": [r["text"][:300] for r in tools],
            "level": (run.get("completion") or {}).get("level"), "strategy": (run.get("strategy") or {}).get("name"),
            "claims": [{k: r[k] for k in ("key", "quote", "text", "type", "state")} | {"tests": len(r["tests"])} for r in run.get("requirements") or []],
            "tokens_by_part": parts_of(self.trace), "events": kinds, "plan_source": (run["plan"] or {}).get("source", "model"), "files": [f["path"] for f in run["result"].get("files", [])] or None,
        }

    # .. the comparison: one request, no tests, no correction .................................................................
    async def single(self) -> dict[str, Any]:
        from airag.agent import prompts, proposal
        from airag.agent.protocol import parse_answer
        from airag.providers.base import ChatRequest, GenerationParams
        from airag.providers.registry import RoutingPolicy

        t, project = self.task, self.project()
        self.pid = project["id"]
        ask = [f"# Task\n{t.head['request']}"]
        if t.head.get("spec"):
            ask.append(f"# Specification\n{t.head['spec']}")
        if t.head.get("criteria"):
            ask.append("# Acceptance criteria\n" + "\n".join(f"- {c}" for c in t.head["criteria"]))
        ask.append("# Files of the project\n" + "\n".join(f"<<<DATA {p}\n{x}DATA>>>" for p, x in self.fitting(sum(map(len, ask))).items()))
        # The same format text as the agent, with a real path in its example (the first source file).
        source = sorted((p for p in t.project if not p.startswith("tests/")), key=lambda p: (not p.endswith((".py", ".js")), p.endswith("__init__.py"), p))
        system = prompts.system("implementer", whole_files=True, example=(source or ["app/main.py"])[0], rules=[
            "If the task cannot be done without information that only the user has, answer with one line that starts with QUESTION: and no change."])
        cand = self.ctx.providers.route("private", RoutingPolicy(provider_id="model", model=self.a.model))[0]
        info: dict[str, Any] = {}
        t0, asked, usage_in, usage_out, n = time.monotonic(), 0, 0, 0, 0
        messages = [{"role": "system", "content": system}, {"role": "user", "content": "\n\n".join(ask)}]
        while True:
            n += 1
            req = ChatRequest(messages=messages, model=cand.model, params=GenerationParams(max_tokens=self.a.answer, temperature=0.1), timeout_s=1800)
            text, usage = await self.ctx.providers.complete(cand, req, info=info)
            usage_in += usage.get("prompt_tokens") or 0
            usage_out += usage.get("completion_tokens") or 0
            ans = parse_answer(text, known_paths=set(t.project), finish_reason=info.get("finish_reason", "stop"))
            if ans.changes or asked or "QUESTION" not in text:
                break
            asked += 1
            self.trace.append(text)
            messages += [{"role": "assistant", "content": text}, {"role": "user", "content": self.answer()}]
        self.seen["asked"] = asked
        self.trace.append(text)
        checked = proposal.check(ans.changes, lambda p: self.ctx.patches.current_text(self.pid, p), proposal.Boundaries()) if ans.changes else None
        errors = [*ans.errors, *(checked.errors if checked else ["no change in the answer"])]
        if ans.truncated:
            errors.append("the answer was cut off")
        if checked and not errors:
            for path, new in checked.edits.items():
                if new is None:
                    self.ctx.workspace.delete(self.pid, path)
                else:
                    self.ctx.workspace.write(self.pid, path, new)
        return {"state": "APPLIED" if not errors else "UNUSABLE", "reason_code": "", "reason": "; ".join(errors)[:500], "applied": not errors,
                "claims_verified": False, "requests": n, "input_tokens": usage_in, "output_tokens": usage_out, "tool_calls": 0, "executions": 0,
                "active_s": round(time.monotonic() - t0, 1), "repairs": 0, "steps": 1, "refused_answers": errors[:3], "events": {}, "plan_source": None}

    def fitting(self, used: int) -> dict[str, str]:
        """All files; of a large project those that the application's own search ranks first, as many as the context can take."""
        room = (self.a.context - self.a.answer - 700) * 3 - used
        project = self.task.project
        if sum(len(x) + len(p) + 20 for p, x in project.items()) <= room:
            return project
        repo, out = self.ctx.agent.repo, {}
        repo.update(self.pid)
        for p, _, _ in repo.graph(self.pid).rank(self.task.head["request"], 60):
            if p in project and (n := len(project[p]) + len(p) + 20) <= room:
                out[p], room = project[p], room - n
        return out

    # .. the acceptance tests ..............................................................................................
    async def judge(self) -> dict[str, Any]:
        """In the sandbox, on a copy: first the project's own original tests, then the hidden ones."""
        from airag.db import new_id
        from airag.sandbox.spec import build_spec

        final = _files(self.ctx.settings.workspaces_dir / self.pid)
        before = {k: v.encode() for k, v in self.task.project.items()}
        changed = sorted(k for k in final.keys() | before.keys() if final.get(k) != before.get(k))
        outside = [k for k in changed if k not in self.task.head.get("scope", [])]
        out: dict[str, Any] = {"changed": changed, "extra_tests": [k for k in outside if k.startswith("tests/")],
                               "unnecessary": [k for k in outside if not k.startswith("tests/")], "diff": _diff(before, final)}
        for name, extra, command in (
                ("own", {k: v.encode() for k, v in self.task.project.items() if k.startswith("tests/")}, f"{ACCEPT} tests"),
                ("accepted", {f"_accept/{k}": v.encode() for k, v in self.task.hidden.items()}, f"{ACCEPT} _accept")):
            if name == "own" and not extra:
                out[name] = True
                continue
            pid = new_id("p_")
            root = self.ctx.settings.workspaces_dir / pid
            for rel, data in {**final, **extra}.items():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_bytes(data)
            _give(root)
            spec = build_spec(self.ctx.settings.sandbox, execution_id=new_id("x_"), project_id=pid,
                              argv=["/bin/sh", "-c", command], timeout_s=90)
            text, code = "", None
            async for ev in self.ctx.sandbox.run(spec):
                if ev["type"] == "output":
                    text += ev["data"]
                elif ev["type"] == "exit":
                    code = ev.get("exit_code")
            out[name] = code == 0
            if name == "accepted":
                out["held"] = by_requirement(text, hidden_names(self.task))
            out[f"{name}_output"] = text[-1500:] if code != 0 else ""
        return out


def _files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and ".pytest_cache" not in p.parts}


def _diff(a: dict[str, bytes], b: dict[str, bytes]) -> str:
    import difflib

    out = []
    for k in sorted(a.keys() | b.keys()):
        x, y = (d.get(k, b"").decode(errors="replace").splitlines(keepends=True) for d in (a, b))
        out += difflib.unified_diff(x, y, f"a/{k}", f"b/{k}")
    return "".join(out)[:20_000]


def _give(root: Path) -> None:
    for p in [root, *root.rglob("*")]:
        if os.geteuid() == 0:
            os.chown(p, 1000, 1000)
        elif os.geteuid() != 1000:
            p.chmod(0o777 if p.is_dir() else 0o666)


def parts_of(steps: list[dict[str, Any]]) -> dict[str, int]:
    """Input tokens of a run by the part of the request they were used for, scaled to what the provider counted."""
    out: dict[str, float] = {}
    system = 0
    for s in steps:
        if s["kind"] != "model" or not s["prompt_tokens"]:
            continue
        ctx = json.loads(s["context_json"])
        parts: dict[str, int] = {}
        for p in ctx.get("included", []):
            parts[p["kind"]] = parts.get(p["kind"], 0) + p["tokens"]
        rest = max(0, s["est_prompt_tokens"] - sum(parts.values()))
        if ctx.get("turn", 1) == 1 or not system:
            system = rest
        parts["system"], parts["earlier answers"] = min(system, rest), max(0, rest - system)
        whole = sum(parts.values()) or 1
        for k, n in parts.items():
            out[k] = out.get(k, 0) + n * s["prompt_tokens"] / whole
        out["requests"] = out.get("requests", 0) + 1
    return {k: round(v) for k, v in sorted(out.items())}


def outcome(r: dict[str, Any]) -> str:
    """One word for what became of the task."""
    if r.get("expect") == "none" and r["accepted"] and r["own"] and not r["unnecessary"] and not r["applied"]:
        return "solved"
    if r["applied"] and r["accepted"] and r["own"]:
        return "solved"
    if r["applied"] and r["changed"]:
        return "wrong"
    if r["mode"] == "single":
        return "unusable answer"
    return "gave up"


async def one(t: Task, a: argparse.Namespace) -> dict[str, Any]:
    b = Bench(t, a)
    t0 = time.monotonic()
    facts: dict[str, Any]
    await b.open()
    try:
        await b.ctx.startup(background=False)
        try:
            async with asyncio.timeout(a.task_minutes * 60 or None):
                facts = await (b.agent() if a.mode == "agent" else b.single())
        except TimeoutError:
            if a.mode == "single":
                raise
            for work in b.ctx.agent.engine._running.values():
                work.cancel()
            facts = b.facts(b.ctx.agent.cancel(b.user, b.rid)) | {"state": "TIMEOUT"}
        facts |= {k: v for k, v in (await b.judge()).items()}
    finally:
        await b.close()
    r = {"id": t.id, "category": t.head["category"], "size": t.head.get("size", ""), "expect": t.expect, "app": a.app, "wanted": {x["id"]: x["quote"] for x in t.requirements}, "mode": "one step" if a.one_step and a.mode == "agent" else a.mode, "model": a.label or a.model,
         "seconds": round(time.monotonic() - t0, 1), **b.seen, **facts,
         "peak_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)}
    r["outcome"] = outcome(r)
    with Path(a.out).with_suffix(".trace").open("a") as f:
        f.write(json.dumps({"id": t.id, "outcome": r["outcome"], "trace": b.trace}, ensure_ascii=False) + "\n")
    return r


def run(a: argparse.Namespace) -> int:
    root = Path(a.app_root).resolve() if a.app_root else ROOT
    sys.path.insert(0, str(root / "backend"))
    a.app = subprocess.run(["git", "describe", "--always", "--dirty", "--abbrev=7"], cwd=root, capture_output=True, text=True, check=False).stdout.strip()
    logging.disable(logging.WARNING)
    if subprocess.run(["docker", "image", "inspect", "airag-sandbox:latest"], capture_output=True, check=False).returncode:
        print("the Docker sandbox image is needed: code written by a model is not executed outside of it", file=sys.stderr)
        return 2
    out = Path(a.out)
    done = {json.loads(line)["id"] for line in out.read_text().splitlines()} if out.exists() else set()
    only = {x for x in a.only.split(",") if x}
    todo = [t for t in tasks(a.split, a.data) if t.id not in done and (not only or t.id in only or t.id.split("-", 2)[1] in only)]
    settings = {k: v for k, v in vars(a).items() if k not in ("do", "out", "only", "blind", "llm_url", "app_root")}
    (out.with_suffix(".config.json")).write_text(json.dumps(settings, indent=1) + "\n")
    failed: list[str] = []
    for i, t in enumerate(todo, 1):
        try:
            r = asyncio.run(one(t, a))
        except Exception as exc:  # an error of the application or of this script; tried again by the next call
            failed.append(t.id)
            print(f"[{i}/{len(todo)}] {t.id}: no result, {type(exc).__name__}: {'' if a.blind else str(exc)[:300]}", flush=True)
            continue
        with out.open("a") as f:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"[{i}/{len(todo)}] {t.id}: " + (f"done, {r['seconds']:.0f} s" if a.blind else
              f"{r['outcome']} ({r['state']} {r['reason_code']}), {sum(r['held'].values())}/{len(r['held'])} requirements, says {r['level'] or r['claims_verified']}, {r['requests']} requests, {r['input_tokens']} tokens,"
              f" {r['repairs']} corrections, {r['seconds']:.0f} s{', unnecessary: ' + ', '.join(r['unnecessary']) if r['unnecessary'] else ''}"), flush=True)
    left = [t.id for t in tasks(a.split, a.data) if not only and t.id not in {json.loads(x)["id"] for x in (out.read_text().splitlines() if out.exists() else [])}]
    print(f"complete: {not left}" + (f", missing {len(left)}: {', '.join(left)}" if left else ""), flush=True)
    return 1 if failed else 0


# -- table ----------------------------------------------------------------------------------------------------------------
def says_complete(r: dict[str, Any]) -> bool:
    """Does the application tell the user that the task is done and checked? RC6 has a level for it; RC5 said "the tests pass"."""
    return r["level"] == "verified" if r.get("level") else bool(r["claims_verified"])


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def same_passage(a: str, b: str) -> bool:
    """Two quotations of one text that mean the same passage, or one a part of the other."""
    x, y = _words(a), _words(b)
    return bool(x and y) and len(x & y) >= 0.7 * min(len(x), len(y))


def points(r: dict[str, Any]) -> dict[str, int]:
    """What the application says about single requirements, against the hidden tests of the requirements of the benchmark.

    A statement "verified" counts as wrong if any requirement whose passage it shares is not met. That is strict: a passage can hold
    two statements of which only the other one is not met."""
    wanted, held = r.get("wanted") or {}, r["held"]
    out = {"wanted": len(held), "met": sum(held.values()), "recognised": 0, "verified": 0, "verified, but not met": 0, "met, but not verified": 0}
    if not r.get("claims"):
        return out
    shared = {c["key"]: [w for w, q in wanted.items() if w in held and same_passage(c["quote"], q)] for c in r["claims"]}
    out["recognised"] = len({w for ws in shared.values() for w in ws})
    for c in r["claims"]:
        if c["state"] == "verified" and shared[c["key"]]:
            out["verified"] += 1
            out["verified, but not met"] += not all(held[w] for w in shared[c["key"]])
    sure = {w for c in r["claims"] if c["state"] == "verified" for w in shared[c["key"]]}
    out["met, but not verified"] = sum(ok and w not in sure for w, ok in held.items())
    return out


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95 % interval of a proportion; also usable for few tasks and for 0 of n."""
    if not n:
        return 0.0, 1.0
    p, d = k / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, mid - half), min(1.0, mid + half)


def share(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{k} of {n} ({100 * lo:.0f}–{100 * hi:.0f} %)"


def sign_test(better: int, worse: int) -> float:
    """Exact two-sided test of the tasks on which two versions differ (McNemar)."""
    n = better + worse
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(better, worse) + 1)) / 2**n) if n else 1.0


def ratio(a: list[float], b: list[float], rounds: int = 4000) -> tuple[float, float, float]:
    """Sum of ``a`` divided by the sum of ``b``, with a 95 % interval from drawing the tasks again (fixed seed)."""
    rng, n = random.Random(6), len(a)  # noqa: S311 - reproducible statistics
    drawn = []
    for _ in range(rounds):
        ids = [rng.randrange(n) for _ in range(n)]
        drawn.append(sum(a[i] for i in ids) / (sum(b[i] for i in ids) or 1))
    drawn.sort()
    return sum(a) / (sum(b) or 1), drawn[int(0.025 * rounds)], drawn[int(0.975 * rounds) - 1]


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n, solved = len(rows), [r for r in rows if r["outcome"] == "solved"]
    asks = [r for r in rows if r["expect"] == "ask"]
    pts = [points(r) for r in rows]

    def mean(k: str) -> float:
        return round(sum(r[k] or 0 for r in rows) / n, 1)

    def total(k: str) -> int:
        return sum(p[k] for p in pts)

    levels = Counter(r["level"] for r in rows if r.get("level"))
    says = [r for r in rows if says_complete(r)]
    out = {
        "tasks": n, "solved": share(len(solved), n), "solved without a correction": sum(r["repairs"] == 0 and not r["left_out"] for r in solved),
        "solved after a correction": sum(r["repairs"] > 0 and not r["left_out"] for r in solved),
        "solved, but a step was left out": sum(r["left_out"] > 0 for r in solved),
        "wrong result": sum(r["outcome"] == "wrong" for r in rows), "gave up or unusable": sum(r["outcome"] in ("gave up", "unusable answer") for r in rows),
        "requirements met": share(total("met"), total("wanted")),
        "says that it is done and checked": len(says), "says so, but it is wrong": sum(r["outcome"] != "solved" for r in says),
        "solved, but does not say so": sum(not says_complete(r) for r in solved),
        "change applied": sum(r["applied"] for r in rows), "own tests of the project fail afterwards": sum(not r["own"] for r in rows),
        "with unnecessary files": sum(bool(r["unnecessary"]) for r in rows),
        "with tests that were not asked for": sum(bool(r.get("extra_tests")) for r in rows), "refused answers": sum(len(r["refused_answers"]) for r in rows),
        "asked when it had to": f"{sum(r['asked'] > 0 for r in asks)} of {len(asks)}", "asked without need": sum(r["asked"] > 0 for r in rows if r["expect"] != "ask"),
        "requests (mean)": mean("requests"), "input tokens (mean)": mean("input_tokens"), "output tokens (mean)": mean("output_tokens"),
        "input tokens for each solved task": round(sum(r["input_tokens"] or 0 for r in rows) / len(solved)) if solved else "–",
        "test runs (mean)": mean("executions"), "minutes (mean)": round(mean("seconds") / 60, 1), "peak memory MB": max(r["peak_mb"] for r in rows),
    }
    if levels:
        out |= {f"level: {k}": v for k, v in sorted(levels.items())}
        out |= {"requirements recognised": f"{total('recognised')} of {total('wanted')}", "single requirements called verified": total("verified"),
                "of them not met": total("verified, but not met"), "met, but not called verified": total("met, but not verified")}
    return out


def compare(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> dict[str, str]:
    """``b`` against ``a`` on the same tasks."""
    first, second = {r["id"]: r for r in a}, {r["id"]: r for r in b}
    ids = sorted(first)

    def pair(name: str, yes: Callable[[dict[str, Any]], bool]) -> str:
        more = sum(yes(second[i]) and not yes(first[i]) for i in ids)
        less = sum(yes(first[i]) and not yes(second[i]) for i in ids)
        return f"{more} more, {less} fewer, p = {sign_test(more, less):.2f}"

    out = {"solved": pair("solved", lambda r: r["outcome"] == "solved"),
           "says that it is done, but it is wrong": pair("claims", lambda r: says_complete(r) and r["outcome"] != "solved")}
    for k in ("input_tokens", "output_tokens", "requests", "seconds"):
        mid, lo, hi = ratio([second[i][k] or 0 for i in ids], [first[i][k] or 0 for i in ids])
        out[k.replace("_", " ")] = f"{100 * mid:.0f} % ({100 * lo:.0f}–{100 * hi:.0f} %)"
    return out


def table(files: list[str], as_json: str, *, summary_only: bool = False) -> int:
    all_rows = {f: [json.loads(line) for line in Path(f).read_text().splitlines()] for f in files}
    common = set.intersection(*({r["id"] for r in rows} for rows in all_rows.values()))
    all_rows = {f: [r for r in rows if r["id"] in common] for f, rows in all_rows.items()}
    sums = {f: summarise(rows) for f, rows in all_rows.items()}
    names = [Path(f).stem for f in files]
    keys = list(dict.fromkeys(k for s in sums.values() for k in s))
    print("| | " + " | ".join(names) + " |\n|---|" + "---|" * len(files))
    for k in keys:
        print(f"| {k} | " + " | ".join(str(s.get(k, "–")) for s in sums.values()) + " |")
    against = {names[i]: compare(all_rows[files[0]], all_rows[files[i]]) for i in range(1, len(files))}
    if against:
        print(f"\nAgainst {names[0]}, task by task (95 % intervals; p: exact test of the tasks that differ)\n")
        print("| | " + " | ".join(against) + " |\n|---|" + "---|" * len(against))
        for k in next(iter(against.values())):
            print(f"| {k} | " + " | ".join(c[k] for c in against.values()) + " |")
    if not summary_only:
        print("\n| task | " + " | ".join(names) + " |\n|---|" + "---|" * len(files))
        for i in sorted(common):
            cells = [next(r for r in rows if r["id"] == i) for rows in all_rows.values()]
            print(f"| {i} | " + " | ".join(
                f"{r['outcome']}, {sum(r['held'].values())}/{len(r['held'])}" + (f" ({r['repairs']} corr.)" if r["repairs"] else "") + (" – claims done" if says_complete(r) and r["outcome"] != "solved" else "")
                for r in cells) + " |")
    if as_json:
        Path(as_json).write_text(json.dumps({"summary": sums, f"against {names[0]}": against}, indent=1, ensure_ascii=False) + "\n")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    r = sub.add_parser("run")
    r.add_argument("--data", choices=sorted(SETS), default="rc6")
    r.add_argument("--split", choices=sorted({s for x in SPLITS.values() for s in x}), required=True)
    r.add_argument("--mode", choices=["agent", "single"], required=True)
    r.add_argument("--llm-url", required=True)
    r.add_argument("--model", required=True)
    r.add_argument("--label", default="")
    r.add_argument("--context", type=int, default=12000)
    r.add_argument("--answer", type=int, default=3000)
    r.add_argument("--repairs", type=int, default=2)
    r.add_argument("--max-requests", type=int, default=16)
    r.add_argument("--task-minutes", type=float, default=240, help="stops only a run that hangs; the limits that count are requests and tokens, which do not depend on the load of the machine")
    r.add_argument("--model-config", default="{}", help="JSON merged into the model's entry")
    r.add_argument("--one-step", action="store_true", help="agent: the one-step plan that the page offers for small tasks, not a plan of the model")
    r.add_argument("--strategy", default="", help="agent: quick, standard, thorough or auto (versions that know it)")
    r.add_argument("--options", default="{}", help="agent: JSON with more options for a run, for comparisons that switch one thing off")
    r.add_argument("--only", default="", help="comma-separated ids or numbers")
    r.add_argument("--app-root", default="", help="another checkout of the application")
    r.add_argument("--blind", action="store_true")
    r.add_argument("--out", required=True)
    t = sub.add_parser("table")
    t.add_argument("files", nargs="+")
    t.add_argument("--json", default="")
    t.add_argument("--summary-only", action="store_true", help="do not print single tasks (for held-out tasks before the final evaluation)")
    a = ap.parse_args()
    return run(a) if a.do == "run" else table(a.files, a.json, summary_only=a.summary_only)


if __name__ == "__main__":
    raise SystemExit(main())
