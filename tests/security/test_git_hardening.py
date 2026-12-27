"""Git hardening: untrusted repository configuration, hooks, remote URL policy, push guards."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from airag.gitops.service import GitError
from conftest import requires_git

pytestmark = requires_git


def _project(client) -> str:
    return client.post("/api/projects", json={"name": "git"}).json()["id"]


def _init_with_commit(client, ctx) -> tuple[str, Path]:
    pid = _project(client)
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "one\n"})
    assert client.post(f"/api/projects/{pid}/git/init").status_code == 200
    assert client.post(f"/api/projects/{pid}/git/commit", json={"message": "init"}).status_code == 200
    return pid, Path(ctx.workspace.root(pid))


def _raw_git(root: Path, *args: str) -> None:
    env = {"PATH": os.environ["PATH"], "HOME": str(root), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
    subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True)


@pytest.mark.parametrize("key,value", [
    ("core.fsmonitor", "touch {marker}"),
    ("core.pager", "touch {marker}"),
    ("filter.evil.clean", "touch {marker}"),
    ("diff.evil.textconv", "touch {marker}"),
    ("core.sshCommand", "touch {marker}"),
    ("include.path", "/etc/gitconfig"),
    ("alias.st", "!touch {marker}"),
])
def test_dangerous_repo_config_is_refused(app_ctx, tmp_path: Path, key: str, value: str) -> None:
    client, ctx = app_ctx
    pid, root = _init_with_commit(client, ctx)
    marker = tmp_path / "pwned"
    _raw_git(root, "config", "--local", key, value.format(marker=marker))
    (root / ".gitattributes").write_text("* filter=evil diff=evil\n")
    for url in (f"/api/projects/{pid}/git/status", f"/api/projects/{pid}/git/diff", f"/api/projects/{pid}/git/log"):
        r = client.get(url)
        assert r.status_code == 409, (url, r.text)
    r = client.post(f"/api/projects/{pid}/git/commit", json={"message": "x"})
    assert r.status_code == 409
    assert not marker.exists()
    # Sanitize resets the configuration; operations work again and still nothing executed.
    res = client.post(f"/api/projects/{pid}/git/sanitize")
    assert res.status_code == 200
    assert client.get(f"/api/projects/{pid}/git/status").status_code == 200
    assert client.get(f"/api/projects/{pid}/git/diff").status_code == 200
    assert not marker.exists()


def test_hooks_never_run(app_ctx, tmp_path: Path) -> None:
    client, ctx = app_ctx
    pid, root = _init_with_commit(client, ctx)
    marker = tmp_path / "hook-ran"
    hook = root / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    # Active hooks are detected and refused...
    assert client.post(f"/api/projects/{pid}/git/commit", json={"message": "x"}).status_code == 409
    # ...and even if verification were bypassed, hooksPath=/dev/null prevents execution.
    ctx.git.verify_config = lambda project_id: None  # simulate a verification bug
    client.put(f"/api/projects/{pid}/files/content", json={"path": "b.txt", "content": "two\n"})
    r = client.post(f"/api/projects/{pid}/git/commit", json={"message": "x"})
    assert r.status_code == 200, r.text
    assert not marker.exists()


@pytest.mark.parametrize("url", [
    "http://github.com/a/b.git",
    "ssh://git@github.com/a/b.git",
    "git@github.com:a/b.git",
    "file:///etc",
    "/etc",
    "ext::sh -c touch% /tmp/pwned",
    "https://user:secret@github.com/a/b.git",
    "https://evil.example/a/b.git",
    "https://github.com.evil.example/a/b.git",
])
def test_remote_url_policy(ctx, url: str) -> None:
    with pytest.raises(GitError):
        ctx.git.check_remote_url(url, resolve=False)


def test_remote_url_allowed(ctx) -> None:
    assert ctx.git.check_remote_url("https://github.com/example/repo.git", resolve=False)


def test_ssrf_private_address_rejected(ctx, monkeypatch) -> None:
    import socket

    ctx.settings.git_allowed_hosts = ["internal.example"]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("10.0.0.5", 443))])
    with pytest.raises(GitError, match="non-public"):
        ctx.git.check_remote_url("https://internal.example/x.git")


def test_push_guards(app_ctx) -> None:
    client, ctx = app_ctx
    pid, _ = _init_with_commit(client, ctx)
    r = client.post(f"/api/projects/{pid}/git/push", json={"branch": "feature/x", "confirm": False})
    assert r.status_code == 400 and "confirm" in r.text.lower()
    for b in ("main", "master", "release/1.0"):
        r = client.post(f"/api/projects/{pid}/git/push", json={"branch": b, "confirm": True})
        assert r.status_code == 403, b


def test_branch_name_injection_rejected(app_ctx) -> None:
    client, ctx = app_ctx
    pid, _ = _init_with_commit(client, ctx)
    for name in ("--upload-pack=touch /tmp/x", "-b", "a..b", "a b", "refs/../x"):
        r = client.post(f"/api/projects/{pid}/git/branches", json={"name": name})
        assert r.status_code == 400, name


def test_git_dir_symlink_refused(app_ctx, tmp_path: Path) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    root = Path(ctx.workspace.ensure(pid))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.symlink(elsewhere, root / ".git")
    assert client.get(f"/api/projects/{pid}/git/status").status_code == 400


def test_git_token_never_in_model_context_or_sandbox_env(ctx) -> None:
    from airag.sandbox.spec import build_spec, container_body

    os.environ["AIRAG_GITHUB_TOKEN"] = "ghp_" + "x" * 36  # synthetic
    try:
        spec = build_spec(ctx.settings.sandbox, execution_id="x_" + "0" * 32, project_id="p_" + "0" * 32, argv=["true"])
        body = container_body(spec, "/w", git_dir_exists=True)
        flat = repr(body)
        assert "ghp_" not in flat
        assert all(not e.startswith("AIRAG_") for e in body.get("Env", []))
    finally:
        del os.environ["AIRAG_GITHUB_TOKEN"]


def test_the_folders_for_git_go_with_the_server(ctx) -> None:
    folders = [Path(ctx.git._home), Path(ctx.git._template)]
    assert all(f.is_dir() for f in folders)
    ctx.git.close()
    ctx.git.close()  # a second time does no harm
    assert not any(f.exists() for f in folders)
