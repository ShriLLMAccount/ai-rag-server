"""Wrote ``state.json``: runs of 0.1.0rc5 in every state in which they can wait, made by its own code and its own test harness.

    git worktree add --detach /tmp/rc5 fc962ef && python tests/fixtures/rc5_data/make.py /tmp/rc5 tests/fixtures/rc5_data/state.json

All content is synthetic. The ids and times differ with every call."""

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any


async def make(data: Path) -> dict[str, Any]:
    from airag.config import load_settings
    from airag.core.context import build_context
    from fixtures.agent_harness import FIX, PLAN, WRONG, Harness

    ctx = build_context(load_settings(env={"AIRAG_DATA_DIR": str(data), "AIRAG_LOG_JSON": "false", "AIRAG_LOG_LEVEL": "ERROR"}))
    h, runs = Harness(ctx), {}
    for name, replies, decisions in (
        ("plan", [PLAN], 0), ("patch", [PLAN, FIX], 1), ("tests", [PLAN, FIX], 2), ("final", [PLAN, FIX], 3), ("completed", [PLAN, FIX], 4),
        ("repair", [PLAN, WRONG, FIX], 3), ("paused", [PLAN, FIX], 1),
    ):
        project = h.project()
        h.model(*replies)
        run = await h.settle(h.create(project))
        for _ in range(decisions):
            run = await h.go(run)
        if name == "paused":
            run = h.agent.pause(h.user, run["id"], immediately=True)
        runs[name] = {"run": run["id"], "project": project["id"], "state": run["state"]}
    ctx.db.close()
    return runs


def main() -> None:
    root = Path(sys.argv[1])
    sys.path[:0] = [str(root / "backend"), str(root / "tests")]
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        runs = asyncio.run(make(data))
        db = next(data.rglob("*.db"))
        with contextlib.closing(sqlite3.connect(db)) as con:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            sql = list(con.iterdump())
        files = {str(f.relative_to(data)): f.read_text() for f in sorted(data.rglob("*")) if f.is_file() and not f.name.startswith(db.name)}
        out = {"version": "0.1.0rc5", "database": str(db.relative_to(data)), "runs": runs, "sql": sql, "files": files}
    Path(sys.argv[2]).write_text(json.dumps(out, indent=0, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
