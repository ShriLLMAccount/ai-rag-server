"""Real Docker sandbox isolation checks. Skipped when Docker or the sandbox image is unavailable.

These run actual containers with the production container policy. They verify the
configured restrictions; they do NOT prove that containers are a perfect security boundary.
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
    r = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, check=False)
    return r.returncode == 0


if not docker_available() or not _image_present():  # pragma: no cover - environment dependent
    pytest.skip("Docker or the sandbox image is not available", allow_module_level=True)


def _own(path: Path) -> None:
    """Make a workspace path usable by the sandbox user (uid 1000).

    As root (development container) chown it; as an unprivileged CI user, which cannot chown,
    open the permissions instead. The sandbox process runs as uid 1000 either way.
    """
    if os.geteuid() == 0:
        os.chown(path, 1000, 1000)
    elif os.geteuid() != 1000:
        path.chmod(0o777 if path.is_dir() else 0o666)


@pytest.fixture
def sbx(tmp_path: Path):
    from airag.core.context import build_context

    s = make_settings(tmp_path, SANDBOX__BACKEND="docker")
    s.sandbox.default_timeout_s = 20
    ctx = build_context(s)
    from airag.db import now

    u = ctx.auth.create_user("sbx", "sandbox-test-password")
    pid = "p_" + "a" * 32
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,?,?)",
                   (pid, u.id, "sbx", now(), now()))
    root = Path(ctx.workspace.ensure(pid))
    (root / "hello.py").write_text("print('hello from sandbox')\n")
    (root / "test_ok.py").write_text("def test_ok():\n    assert 1 + 1 == 2\n")
    # The sandbox runs as uid 1000; in deployment the app also runs as uid 1000.
    for p in [root, *root.rglob("*")]:
        _own(p)
    yield ctx, pid, root
    asyncio.run(ctx.sandbox.aclose())
    ctx.db.close()


def _run(ctx, pid: str, command: str, **kw) -> dict:
    async def go() -> dict:
        d = ctx.executions.request(pid, command=command, user_id="u", **kw)
        await ctx.executions.wait(d["id"], timeout=120)
        return ctx.executions.get(pid, d["id"])

    return asyncio.run(go())


def test_runs_code_and_tests(sbx) -> None:
    ctx, pid, _ = sbx
    d = _run(ctx, pid, "python hello.py && python -m pytest -q -p no:cacheprovider")
    assert d["status"] == "completed", d
    assert d["exit_code"] == 0
    assert "hello from sandbox" in d["output"]
    assert "1 passed" in d["output"]


def test_runs_as_non_root_without_capabilities(sbx) -> None:
    ctx, pid, _ = sbx
    d = _run(ctx, pid, "id -u; grep CapEff /proc/self/status; grep NoNewPrivs /proc/self/status")
    out = d["output"]
    assert out.splitlines()[0].strip() == "1000"
    assert "CapEff:\t0000000000000000" in out
    assert "NoNewPrivs:\t1" in out


def test_no_network(sbx) -> None:
    ctx, pid, _ = sbx
    code = ("import socket\ntry:\n    socket.create_connection(('1.1.1.1', 53), timeout=3)\n    print('NET-OK')\n"
            "except OSError as e:\n    print('NET-BLOCKED', type(e).__name__)\n")
    d = _run(ctx, pid, f"python -c \"{code}\"")
    assert "NET-BLOCKED" in d["output"], d["output"]
    d = _run(ctx, pid, "cat /sys/class/net/*/operstate 2>/dev/null; ls /sys/class/net")
    assert set(d["output"].split()) <= {"lo", "unknown", "down", "up"}


def test_root_filesystem_read_only_and_tmp_writable(sbx) -> None:
    ctx, pid, _ = sbx
    d = _run(ctx, pid, "touch /usr/x 2>&1; echo rc=$?; touch /tmp/ok && echo tmp-ok")
    assert "Read-only file system" in d["output"]
    assert "tmp-ok" in d["output"]


def test_workspace_writes_persist(sbx) -> None:
    ctx, pid, root = sbx
    _run(ctx, pid, "echo built > out.txt")
    assert (root / "out.txt").read_text().strip() == "built"


def test_git_metadata_is_read_only(sbx) -> None:
    ctx, pid, root = sbx
    (root / ".git" / "hooks").mkdir(parents=True)
    for p in [root / ".git", root / ".git" / "hooks"]:
        _own(p)
    d = _run(ctx, pid, "echo evil > .git/hooks/post-checkout 2>&1; echo rc=$?")
    assert "Read-only file system" in d["output"]
    assert not (root / ".git" / "hooks" / "post-checkout").exists()


def test_timeout_kills_process(sbx) -> None:
    ctx, pid, _ = sbx
    d = _run(ctx, pid, "sleep 60", timeout_s=2)
    assert d["status"] == "timeout"


def test_memory_limit(sbx) -> None:
    ctx, pid, _ = sbx
    d = _run(ctx, pid, "python -c \"x = bytearray(400 * 1024 * 1024); print('allocated')\"", memory_mb=128)
    assert "allocated" not in d["output"]
    assert d["status"] in ("oom", "completed") and d["exit_code"] != 0


def test_fork_bomb_contained_by_pids_limit(sbx) -> None:
    ctx, pid, _ = sbx
    code = ("import os\nn=0\ntry:\n    for _ in range(10000):\n        if os.fork() == 0:\n            import time; "
            "time.sleep(5); os._exit(0)\n        n += 1\nexcept OSError:\n    pass\nprint('forked', n)\n")
    (sbx[2] / "fork.py").write_text(code)
    _own(sbx[2] / "fork.py")
    d = _run(ctx, pid, "python fork.py", timeout_s=20)
    line = [ln for ln in d["output"].splitlines() if ln.startswith("forked")]
    assert line and int(line[0].split()[1]) <= ctx.settings.sandbox.pids_limit


def test_no_docker_socket_or_host_secrets_inside(sbx) -> None:
    ctx, pid, _ = sbx
    os.environ["AIRAG_GITHUB_TOKEN"] = "ghp_" + "y" * 36  # synthetic
    try:
        d = _run(ctx, pid, "ls -la /var/run/docker.sock 2>&1; env")
    finally:
        del os.environ["AIRAG_GITHUB_TOKEN"]
    assert "No such file" in d["output"]
    assert "ghp_" not in d["output"]
    assert "AIRAG_" not in d["output"]


def test_orphan_cleanup(sbx) -> None:
    ctx, _, _ = sbx
    n = asyncio.run(ctx.sandbox.cleanup_orphans())
    assert n >= 0
    out = subprocess.run(["docker", "ps", "-a", "--filter", "label=airag.execution", "-q"], capture_output=True,
                         text=True, check=False).stdout.strip()
    assert out == ""
