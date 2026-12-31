"""DEMONSTRATES AN EXISTING LIMIT of RC9: folders with common names are left out of the search, and nothing says so.

A project with six text files in ordinary folders is indexed. The result, the state of the index and the list of documents are searched
for a trace of the files that were left out. The coding agent and the file tree have other lists of folders.

Run:  AIRAG_SRC=<checkout> python folders_left_out.py      (no network)
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import warnings
from pathlib import Path

warnings.simplefilter("ignore")
SRC = Path(os.environ.get("AIRAG_SRC") or Path(__file__).resolve().parents[3])
sys.path.insert(0, str(SRC / "backend"))
from airag.agent.workcopy import SKIP_DIRS  # noqa: E402
from airag.config import load_settings  # noqa: E402
from airag.core.context import build_context  # noqa: E402
from airag.db import new_id, now  # noqa: E402
from airag.retrieval.service import DEFAULT_EXCLUDED_DIRS  # noqa: E402

FOLDERS = ["docs", "build", "env", "target", "vendor", "coverage"]
with tempfile.TemporaryDirectory() as tmp:
    ctx = build_context(load_settings(env={"AIRAG_DATA_DIR": tmp}))
    u = ctx.auth.create_user("alice", "correct horse battery", is_admin=True)
    uid = u.id if hasattr(u, "id") else u
    pid = new_id("p_")
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES (?,?,?,?,?,?)", (pid, uid, "x", "private", now(), now()))
    root = Path(ctx.workspace.ensure(pid))
    for f in FOLDERS:
        (root / f).mkdir()
        (root / f / "rules.md").write_text(f"# Rules of {f}\nThe pontoon {f} closes at nine.\n")
    result = asyncio.run(ctx.retrieval.index_project(pid))
    found = {r["path"].split("/")[0] for r in ctx.db.query("SELECT path FROM documents WHERE project_id = ?", (pid,))}
    out = [f for f in FOLDERS if f not in found]
    tree = json.dumps(ctx.workspace.tree(pid), default=str)
    told = json.dumps(result, default=str) + json.dumps(ctx.retrieval.state(pid), default=str)
    print("found by the search:", sorted(found), "| left out:", out)
    print("shown in the file tree:", [f for f in out if f in tree])
    print("result of the run:", {k: result[k] for k in ("seen", "indexed", "skipped", "errors", "total")})
    silent = [f for f in out if f"{f}/" not in told and "exclud" not in told]
    print("copied for the coding agent:", [f for f in out if f not in SKIP_DIRS])
    print("only in the list of the search:", sorted(DEFAULT_EXCLUDED_DIRS - set(SKIP_DIRS)))
    print("DEFECT" if silent else "PASS", "left out without a word:", silent)
raise SystemExit(bool(silent))
