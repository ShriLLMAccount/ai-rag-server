"""Measures backups, to compare versions on the same data.

    python tests/rc10d2a_measure_backup.py make <empty directory> [workspace files]    invented texts, indexed with the built-in embedder
    python tests/rc10d2a_measure_backup.py run <that directory> [times]                one line of JSON: seconds, and the peak memory of this process

``run`` uses the code next to this file; copy the file into a checkout of another version to measure that one."""

from __future__ import annotations

import json
import os
import resource
import sys
import time
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests"), str(ROOT / "workers" / "common")]

from airag.ops import backup  # noqa: E402
from conftest import make_settings  # noqa: E402


def make(base: Path, files: int) -> None:
    from fastapi.testclient import TestClient

    from airag.api.app import create_app
    from airag.core.context import build_context
    from conftest import TEST_PASSWORD, login
    from rc10d2a_measure import body
    from rc10d2a_tools import index, project

    ctx = build_context(make_settings(base))
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    with TestClient(create_app(ctx, background=False)) as client:
        login(client)
        p = project(client)
        for i in range(files):
            f = Path(ctx.workspace.root(p)) / f"d{i % 40}" / f"f{i}.md"
            f.parent.mkdir(exist_ok=True, parents=True)
            f.write_text(body(f.name))
        index(client, p)
        print(json.dumps({"files": files, "passages": ctx.db.scalar("SELECT COUNT(*) FROM chunks"), "database MB": round(ctx.settings.db_path.stat().st_size / 1e6, 1)}))


def run(base: Path, times: int) -> None:
    s, out = make_settings(base), {}
    kinds: dict[str, dict[str, Any]] = {"whole": {}, "without workspaces": {"include_workspaces": False}}
    for name, kw in kinds.items():
        took = []
        for _ in range(times):
            t = time.perf_counter()
            info = backup.run_backup(s, **kw)
            took.append(time.perf_counter() - t)
            os.unlink(info["path"])
        out[name] = {"median s": round(median(took), 2), "min s": round(min(took), 2), "max s": round(max(took), 2), "MB": round(info["bytes"] / 1e6, 2),
                     "peak MB so far": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)}
    if hasattr(backup, "fingerprint"):
        t = time.perf_counter()
        backup.fingerprint(s)
        out["has anything changed since the last attempt of an upgrade? s"] = round(time.perf_counter() - t, 3)
    print(json.dumps(out))


if __name__ == "__main__":
    {"make": make, "run": run}[sys.argv[1]](Path(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 5)
