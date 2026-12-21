"""Real-Docker regression tests for the RC2 audit sandbox findings (AUD-008). Skipped without Docker.

Containerised tests on the dev container / CI runner. They check configured limits; they do not prove that a
container is a perfect security boundary.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path

import pytest

from conftest import docker_available, make_settings

pytestmark = [pytest.mark.docker]

IMAGE = "airag-sandbox:latest"


def _image_present() -> bool:
    return subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, check=False).returncode == 0


if not docker_available() or not _image_present():  # pragma: no cover - environment dependent
    pytest.skip("Docker or the sandbox image is not available", allow_module_level=True)

QUOTA_MB = 8


def _own(path: Path) -> None:
    if os.geteuid() == 0:
        os.chown(path, 1000, 1000)
    elif os.geteuid() != 1000:
        path.chmod(0o777 if path.is_dir() else 0o666)


@pytest.fixture
def sbx(tmp_path: Path):
    from airag.core.context import build_context
    from airag.db import now

    s = make_settings(tmp_path, SANDBOX__BACKEND="docker")
    s.sandbox.default_timeout_s = 30
    s.sandbox.workspace_quota_mb = QUOTA_MB
    ctx = build_context(s)
    u = ctx.auth.create_user("sbxq", "sandbox-test-password")
    pid = "p_" + "c" * 32
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)",
                   (pid, u.id, "q", now(), now()))
    root = Path(ctx.workspace.ensure(pid))
    _own(root)
    yield ctx, pid, root
    asyncio.run(ctx.sandbox.aclose())
    ctx.db.close()


def _run(ctx, pid: str, command: str, **kw) -> dict:
    async def go() -> dict:
        d = ctx.executions.request(pid, command=command, user_id="u", **kw)
        await ctx.executions.wait(d["id"], timeout=120)
        return ctx.executions.get(pid, d["id"])

    return asyncio.run(go())


def _tree_bytes(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def test_many_small_writes_are_stopped_at_the_workspace_quota(sbx) -> None:
    ctx, pid, root = sbx
    cmd = "i=0; while [ $i -lt 80 ]; do dd if=/dev/zero of=f$i bs=1M count=1 2>/dev/null; i=$((i+1)); sleep 0.05; done"
    d = _run(ctx, pid, cmd)
    total = _tree_bytes(root)
    assert total <= (QUOTA_MB + 12) * 1024 * 1024, f"sandbox wrote {total} bytes against a {QUOTA_MB} MB quota"
    assert d["status"] == "quota", d["status"]


def test_a_single_huge_file_is_capped(sbx) -> None:
    ctx, pid, root = sbx
    d = _run(ctx, pid, "dd if=/dev/zero of=big bs=1M count=200 2>/dev/null; echo done")
    big = root / "big"
    size = big.stat().st_size if big.exists() else 0
    assert size <= (QUOTA_MB + 2) * 1024 * 1024, f"a single file grew to {size} bytes"
    assert d["status"] in ("completed", "quota")


def test_normal_execution_inside_quota_still_works(sbx) -> None:
    ctx, pid, root = sbx
    d = _run(ctx, pid, "echo hello > out.txt && cat out.txt")
    assert d["status"] == "completed" and d["exit_code"] == 0
    assert "hello" in d["output"]


def test_cancel_removes_the_container_and_ends_the_execution(sbx) -> None:
    ctx, pid, root = sbx

    async def go() -> str:
        d = ctx.executions.request(pid, command="sleep 60", user_id="u")
        for _ in range(100):  # wait until the container exists
            if ctx.executions.get(pid, d["id"]).get("container_id"):
                break
            await asyncio.sleep(0.05)
        await ctx.executions.cancel(pid, d["id"], "u")
        await ctx.executions.wait(d["id"], timeout=30)
        return d["id"]

    eid = asyncio.run(go())
    assert ctx.executions.get(pid, eid)["status"] in ("cancelled", "failed")
    left = subprocess.run(["docker", "ps", "-a", "-q", "--filter", f"label=airag.execution={eid}"],
                          capture_output=True, text=True, check=False).stdout.strip()
    assert left == "", "a cancelled execution left its container behind"
