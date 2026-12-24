#!/usr/bin/env python3
"""What the application itself asks a model to read, if the model makes no mistake. For comparing versions and strategies.

The tasks of the coding benchmark run completely, with every approval, but a script answers instead of a model: a one-step plan, the solution of the
task, and its hidden tests where tests are asked for. So each version sends the requests that a perfect model would get. Tokens are estimated with the
application's own function (the same for all versions). Nothing here says how good an answer of a real model is.

    python scripts/context_cost.py --split dev --strategy auto --out rc6.json       # --app-root PATH for another version

Only the project's own solutions and tests are executed, directly on this machine and not in the sandbox.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import statistics
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coding_eval import ROOT, Bench, parts_of
from coding_tasks import Task, hidden_names, tasks


def perfect(t: Task, role: str, text: str) -> str:
    """The answer of a model that knows the solution."""
    keys = list(dict.fromkeys(re.findall(r"\[(R\d+)\]", text)))
    files = [p for p in t.solution if not p.startswith("tests/")] or list(t.solution)
    if role == "planner":
        return json.dumps({"understanding": "The task as it is written.", "acceptance": [], "steps": [
            {"title": "Do the task", "description": "Everything that the task asks for.", "kind": "code" if t.head["kind"] != "tests" else "test", "files": files, "depends_on": [], "covers": keys}]})
    if role in ("acceptance_author", "test_author"):
        source = "\n\n\n".join(t.hidden.values())
        if role == "acceptance_author":  # its tests have to name the requirement
            for i, name in enumerate(hidden_names(t)):
                source = re.sub(rf"\b{re.escape(name.split('::')[-1])}\b", f"test_{keys[min(i, len(keys) - 1)].lower()}_{i}" if keys else name, source)
        path = m[1] if (m := re.search(r"(tests/test_\w+\.py)", text)) and role == "acceptance_author" else "tests/test_added.py"
        return f"SUMMARY: Tests.\n<<<FILE {path}\n{source}\nFILE>>>\n"
    out = [f"<<<DELETE {p}>>>" if new.strip() == "DELETED" else f"<<<FILE {p}\n{new}FILE>>>" for p, new in t.solution.items()]
    return "SUMMARY: The whole task.\n" + "\n".join(out) + "\n"


def stand_in(b: Bench) -> Any:
    from airag.providers.base import ChatRequest, HealthStatus, Provider, StreamEvent
    from airag.retrieval.chunking import estimate_tokens

    class Perfect(Provider):
        kind = "simulated"

        async def health(self) -> HealthStatus:
            return HealthStatus(ok=True, detail="scripted")

        async def stream_chat(self, req: ChatRequest, cancel: asyncio.Event) -> AsyncIterator[StreamEvent]:
            role = b.ctx.db.scalar("SELECT role FROM agent_steps WHERE kind='model' ORDER BY rowid DESC LIMIT 1")
            sent = "\n".join(str(m["content"]) for m in req.messages)
            answer = perfect(b.task, role, sent)
            b.trace.append((role, estimate_tokens(sent)))
            yield StreamEvent(type="delta", text=answer)
            yield StreamEvent(type="usage", usage={"prompt_tokens": estimate_tokens(sent), "completion_tokens": estimate_tokens(answer), "total_tokens": 0})
            yield StreamEvent(type="done", finish_reason="stop")

    return Perfect


async def one(t: Task, a: argparse.Namespace) -> dict[str, Any]:
    from fixtures.agent_harness import LocalRunner

    t.head.pop("restart", None)
    b = Bench(t, a)
    await b.open()
    try:
        await b.ctx.startup(background=False)
        b.ctx.executions.backend = LocalRunner(b.ctx.settings.workspaces_dir)
        b.ctx.providers.get("model")
        b.ctx.providers._providers["model"] = stand_in(b)(b.ctx.providers.get_config("model"))
        sent = b.trace
        run = await b.agent()
        roles: dict[str, list[int]] = {}
        for role, n in sent:
            roles.setdefault(role, []).append(n)
        parts = parts_of([dict(r) for r in b.ctx.db.query("SELECT * FROM agent_steps WHERE run_id=? ORDER BY seq", (b.rid,))])
        return {"id": t.id, "state": run["state"], "level": run["level"], "tests_passed": run["claims_verified"], "strategy": run["strategy"], "requests": len(sent),
                "input": sum(n for _, n in sent), "largest": max((n for _, n in sent), default=0), "by_role": roles, "by_part": parts, "test_runs": run["executions"]}
    finally:
        await b.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", choices=["dev", "validation"], default="dev")
    ap.add_argument("--data", default="rc6")
    ap.add_argument("--app-root", default="")
    ap.add_argument("--strategy", default="")
    ap.add_argument("--options", default="{}")
    ap.add_argument("--one-step", action="store_true")
    ap.add_argument("--context", type=int, default=12000)
    ap.add_argument("--only", default="")
    ap.add_argument("--quiet", action="store_true", help="only the summary")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    a.__dict__ |= {"answer": 3000, "repairs": 2, "max_requests": 16, "model": "scripted", "model_config": "{}", "llm_url": "http://127.0.0.1:9/v1"}
    sys.path[:0] = [str((Path(a.app_root).resolve() if a.app_root else ROOT) / "backend"), str(ROOT / "tests")]
    logging.disable(logging.WARNING)
    rows = []
    for t in tasks(a.split, a.data):
        if a.only and t.id not in a.only.split(","):
            continue
        rows.append(r := asyncio.run(one(t, a)))
        if not a.quiet:
            print(f"{r['id']}: {r['state']} {r['level'] or r['tests_passed']} {r['strategy'] or ''}, {r['requests']} requests, {r['input']} tokens, largest {r['largest']}, {r['test_runs']} test runs, "
                  + ", ".join(f"{k} {v}" for k, v in r["by_role"].items()), flush=True)
    parts: dict[str, int] = {}
    for r in rows:
        for k, v in r["by_part"].items():
            parts[k] = parts.get(k, 0) + v
    n = len(rows)
    print(f"{n} tasks, completed {sum(r['state'] == 'COMPLETED' for r in rows)}, requests {sum(r['requests'] for r in rows) / n:.2f}, input tokens mean {sum(r['input'] for r in rows) / n:.0f},"
          f" median {statistics.median(r['input'] for r in rows):.0f}, largest request {max(r['largest'] for r in rows)}, test runs {sum(r['test_runs'] for r in rows) / n:.1f}")
    print("by part, mean for a task: " + ", ".join(f"{k} {v / n:.0f}" for k, v in sorted(parts.items(), key=lambda x: -x[1]) if k != "requests"))
    if a.out:
        Path(a.out).write_text(json.dumps({"app": Path(a.app_root).name or "this", "strategy": a.strategy, "options": a.options, "tasks": rows}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
