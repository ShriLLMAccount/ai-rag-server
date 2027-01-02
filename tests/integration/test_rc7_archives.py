"""Archives that were made on other machines: x86-64 and ARM64, each restored wherever these tests run (tests/fixtures/archives/)."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest

from airag.core.context import build_context
from airag.ops.backup import restore_backup
from conftest import TEST_PASSWORD, make_settings, requires_git
from fixtures.archives.make import FILES

ARCHIVES = sorted((Path(__file__).resolve().parents[1] / "fixtures" / "archives").glob("*.tar.gz"))
PID = "p_00000000000000000000000000000001"


def test_there_is_one_of_each_kind() -> None:
    assert [a.name for a in ARCHIVES] == ["aarch64.tar.gz", "x86_64.tar.gz"]


@pytest.mark.parametrize("archive", ARCHIVES, ids=lambda a: a.name.split(".")[0])
@requires_git
def test_everything_of_another_machine_arrives(archive: Path, tmp_path: Path) -> None:
    info = restore_backup(archive, tmp_path / "data")
    assert info["problems"] == [] and info["app_version"].startswith("0.1.0rc7")
    ctx = build_context(make_settings(tmp_path, data_dir=tmp_path / "data"))
    ws = ctx.settings.workspaces_dir / PID
    assert {str(p.relative_to(ws)): p.read_text() for p in ws.rglob("*") if p.is_file() and not p.is_symlink() and ".git" not in p.parts} == FILES
    assert (ws / "run.sh").stat().st_mode & 0o100 and not (ws / "src" / "main.py").stat().st_mode & 0o100
    assert (ws / "empty").is_dir() and (ws / "link.md").read_text() == FILES["docs/harbor.md"]
    for args in (["fsck", "--strict"], ["status", "--porcelain"]):
        r = subprocess.run(["git", "-c", "safe.directory=*", *args], cwd=ws, capture_output=True, text=True, check=True)
        assert r.stdout == ""
    assert ctx.db.scalar("PRAGMA integrity_check") == "ok" and ctx.db.query("PRAGMA foreign_key_check") == []
    assert not ctx.auth.authenticate("alice", TEST_PASSWORD) and ctx.auth.confirm(["alice"]), "on another machine it waits (RC10D.3A)"
    assert ctx.auth.authenticate("alice", TEST_PASSWORD)
    row = ctx.db.one("SELECT c.title, c.updated_at, m.content FROM conversations c JOIN messages m ON m.conversation_id = c.id")
    assert tuple(row) == ("About the lantern", 2.25, "Of what is it made?")
    assert ctx.db.scalar("SELECT classification FROM projects") == "sensitive"
    before = ctx.db.scalar("SELECT COUNT(*) FROM chunks")
    out = asyncio.run(ctx.retrieval.index_project(PID))  # vectors and hashes mean the same here: nothing has to be made again
    assert before and ctx.db.scalar("SELECT COUNT(*) FROM chunks") == before and out["indexed"] == 0, out
    hits = asyncio.run(ctx.retrieval.search([PID], "copper lantern at the pier", top_k=2))
    assert "docs/harbor.md" in str(hits)
    ctx.db.close()
