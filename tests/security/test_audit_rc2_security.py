"""Regression tests for the RC2 audit security findings (see docs/audit/FINDINGS.md).

Every test here states the *desired* behaviour. Each was first run against the unmodified baseline
(commit 821916d) and failed there; the commit that fixes a finding contains its test. All data is
synthetic and all network use is on loopback fixtures.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import os
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.core.context import build_context
from airag.gitops.service import GitError
from airag.providers.base import ProviderConfig
from airag.providers.openai_compatible import OpenAICompatibleProvider, validate_base_url
from airag.sandbox.backends import SandboxBackend
from conftest import TEST_PASSWORD, login, make_settings, requires_git
from fixtures.fake_inference import make_fake_inference
from fixtures.servers import LiveServer


def _project(client: TestClient, classification: str = "private") -> str:
    return client.post("/api/projects", json={"name": "audit", "classification": classification}).json()["id"]


def _canary() -> str:
    # Synthetic, generated per run so no fixed secret-shaped string lives in the repository.
    return "CANARY-" + secrets.token_hex(12)


# ---------------------------------------------------------------------------
# AUD-001: the indexer must not follow a directory swapped for a symlink after the directory walk
# ---------------------------------------------------------------------------
def test_indexer_does_not_follow_directory_symlink_swapped_after_walk(app_ctx, tmp_path: Path) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    ws = ctx.settings.workspaces_dir / pid
    (ws / "d").mkdir()
    (ws / "d" / "notes.txt").write_text("harmless workspace text\n")
    outside = tmp_path / "outside"
    outside.mkdir()
    canary = _canary()
    (outside / "notes.txt").write_text(f"host file content {canary}\n")

    original = ctx.retrieval._sources

    def swapped(*a: Any, **kw: Any) -> Any:
        found = original(*a, **kw)
        # What sandboxed code racing the indexer could do: replace the directory by a symlink.
        shutil.rmtree(ws / "d")
        os.symlink(outside, ws / "d")
        return found

    ctx.retrieval._sources = swapped  # type: ignore[method-assign]
    r = client.post(f"/api/projects/{pid}/index")
    assert r.status_code == 200, r.text
    stored = " ".join(row["text"] for row in ctx.db.query("SELECT text FROM chunks WHERE project_id = ?", (pid,)))
    assert canary not in stored, "indexer read a file outside the workspace through a swapped symlink"


# ---------------------------------------------------------------------------
# AUD-002: embedding traffic must honour the *current* provider configuration
# ---------------------------------------------------------------------------
def _fake_embeddings() -> FastAPI:
    app = FastAPI()
    app.state.inputs = []

    @app.get("/v1/models")
    async def models() -> dict[str, Any]:
        return {"data": [{"id": "emb-m"}]}

    @app.post("/v1/embeddings")
    async def embeddings(request: Request) -> dict[str, Any]:
        body = await request.json()
        texts = body["input"]
        app.state.inputs.extend(texts)
        data = []
        for i, t in enumerate(texts):
            h = hashlib.sha256(t.encode()).digest()
            data.append({"index": i, "embedding": [b / 255 for b in h[:8]]})
        return {"data": data}

    return app


@pytest.fixture
def emb_env(tmp_path: Path):
    emb_app = _fake_embeddings()
    with LiveServer(emb_app) as emb:
        providers = tmp_path / "providers.toml"
        providers.write_text(
            '[[providers]]\nid = "emb"\nkind = "openai_compatible"\ndisplay_name = "emb"\nlocality = "local"\n'
            f'base_url = "{emb.url}/v1"\napproved_classifications = ["public", "private"]\n'
            '[providers.config]\ndefault_model = "emb-m"\ntrust_env_proxy = false\n')
        settings = make_settings(tmp_path, providers_file=str(providers), RETRIEVAL__EMBEDDER="openai_compatible",
                                 RETRIEVAL__EMBEDDING_PROVIDER="emb", RETRIEVAL__EMBEDDING_MODEL="emb-m")
        c = build_context(settings)
        c.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
        app = create_app(c, background=False)
        with TestClient(app, base_url="http://testserver") as client:
            login(client)
            yield client, c, emb_app, emb.url


def _emb_cfg(url: str, *, approved: list[str], enabled: bool = True, locality: str = "local") -> ProviderConfig:
    return ProviderConfig(id="emb", kind="openai_compatible", display_name="emb", locality=locality,
                          base_url=f"{url}/v1", approved_classifications=approved, enabled=enabled,
                          config={"default_model": "emb-m", "trust_env_proxy": False})


def _index_doc(client: TestClient, ctx: Any, pid: str, name: str, text: str) -> None:
    r = client.put(f"/api/projects/{pid}/files/content", json={"path": name, "content": text})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/projects/{pid}/index")
    assert r.status_code == 200, r.text


def test_embeddings_stop_when_provider_approval_is_revoked(emb_env) -> None:
    client, ctx, emb_app, url = emb_env
    pid = _project(client, "private")
    _index_doc(client, ctx, pid, "first.md", "alpha document before revocation " + _canary())
    assert emb_app.state.inputs, "sanity: embeddings are used while the provider is approved for private data"
    before = len(emb_app.state.inputs)

    ctx.providers.upsert(_emb_cfg(url, approved=["public"]))  # the admin revokes approval for private data
    late = _canary()
    _index_doc(client, ctx, pid, "second.md", "beta document after revocation " + late)
    leaked = [t for t in emb_app.state.inputs[before:] if late in t]
    assert not leaked, "private text was sent to an embedding provider whose approval had been revoked"


def test_query_embedding_stops_when_provider_approval_is_revoked(emb_env) -> None:
    client, ctx, emb_app, url = emb_env
    pid = _project(client, "private")
    _index_doc(client, ctx, pid, "first.md", "gamma document about turbines")
    ctx.providers.upsert(_emb_cfg(url, approved=["public"]))
    marker = "query-" + secrets.token_hex(8)
    before = len(emb_app.state.inputs)
    r = client.post(f"/api/projects/{pid}/search", json={"query": f"turbines {marker}", "mode": "hybrid"})
    assert r.status_code == 200, r.text
    assert not any(marker in t for t in emb_app.state.inputs[before:]), "query sent to an unapproved embedder"
    assert r.json()["info"].get("vector") is False


def test_embeddings_stop_when_provider_is_disabled(emb_env) -> None:
    client, ctx, emb_app, url = emb_env
    pid = _project(client, "private")
    ctx.providers.upsert(_emb_cfg(url, approved=["public", "private"], enabled=False))
    late = _canary()
    _index_doc(client, ctx, pid, "doc.md", "delta document while disabled " + late)
    assert not any(late in t for t in emb_app.state.inputs), "a disabled provider still received document text"


# ---------------------------------------------------------------------------
# AUD-003: credential-looking headers must not be stored in provider configuration
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("header", ["X-Api-Key", "x-goog-api-key", "Proxy-Authorization", "X-Auth-Token"])
def test_provider_extra_headers_reject_credential_headers(client: TestClient, header: str) -> None:
    body = {"id": "hdr", "kind": "openai_compatible", "display_name": "hdr", "locality": "cloud",
            "base_url": "https://api.example.invalid/v1", "approved_classifications": ["public"],
            "config": {"extra_headers": {header: "synthetic-" + secrets.token_hex(16)}}}
    r = client.put("/api/providers/hdr", json=body)
    assert r.status_code == 400, r.text


def test_provider_extra_headers_reject_secret_shaped_values(client: TestClient) -> None:
    value = "sk-" + secrets.token_hex(24)  # synthetic, generated at run time
    body = {"id": "hdr2", "kind": "openai_compatible", "display_name": "hdr2", "locality": "cloud",
            "base_url": "https://api.example.invalid/v1", "approved_classifications": ["public"],
            "config": {"extra_headers": {"X-Custom": value}}}
    r = client.put("/api/providers/hdr2", json=body)
    assert r.status_code == 400, r.text
    listing = client.get("/api/providers").text
    assert value not in listing


# ---------------------------------------------------------------------------
# AUD-004: traffic to local providers must not use an environment proxy by default
# ---------------------------------------------------------------------------
class _RecordingProxy:
    """Raw ASGI app standing in for an HTTP proxy: records every request target, answers 502."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, str]] = []

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return
        self.seen.append((scope["method"], scope.get("raw_path", b"").decode("latin-1") or scope["path"]))
        await send({"type": "http.response.start", "status": 502, "headers": [(b"content-length", b"0")]})
        await send({"type": "http.response.body", "body": b""})


async def test_local_provider_ignores_environment_proxy_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    proxy_app = _RecordingProxy()
    with LiveServer(proxy_app) as proxy, LiveServer(make_fake_inference()) as target:
        for k in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(k, raising=False)
        for k in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(k, proxy.url)
        cfg = ProviderConfig(id="loc", kind="openai_compatible", display_name="loc", locality="local",
                             base_url=f"{target.url}/v1", approved_classifications=["public", "local_only"],
                             config={})
        p = OpenAICompatibleProvider(cfg)
        try:
            health = await p.health()
        finally:
            await p.aclose()
        assert proxy_app.seen == [], "local-provider traffic was routed through the environment proxy"
        assert health.ok, health.detail


# ---------------------------------------------------------------------------
# AUD-005: push must not send credentials to a URL that was never validated (pushurl)
# ---------------------------------------------------------------------------
def _raw_git(root: Path, *args: str) -> None:
    env = {"PATH": os.environ["PATH"], "HOME": str(root), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
    subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True)


@requires_git
def test_push_refuses_unvalidated_pushurl(app_ctx, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    ctx.settings.git_allow_local_remotes = True
    pid = _project(client)
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "one\n"})
    assert client.post(f"/api/projects/{pid}/git/init").status_code == 200
    assert client.post(f"/api/projects/{pid}/git/commit", json={"message": "init"}).status_code == 200
    root = Path(ctx.workspace.root(pid))
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, capture_output=True)
    _raw_git(root, "remote", "add", "origin", str(bare))
    _raw_git(root, "config", "--local", "remote.origin.pushurl", "https://attacker.example.invalid/x.git")
    assert client.post(f"/api/projects/{pid}/git/branches", json={"name": "feature/x"}).status_code == 200

    calls: list[list[str]] = []
    real = ctx.git._git

    def spy(cwd: Any, args: list[str], **kw: Any) -> str:
        calls.append(list(args))
        return real(cwd, args, **kw)

    monkeypatch.setattr(ctx.git, "_git", spy)
    monkeypatch.setenv("AIRAG_GITHUB_TOKEN", "synthetic-" + secrets.token_hex(8))
    r = client.post(f"/api/projects/{pid}/git/push", json={"branch": "feature/x", "confirm": True})
    assert r.status_code in (400, 403, 409), r.text
    assert not any(a and a[0] == "push" for a in calls), "git push ran although pushurl points to an unapproved host"


# ---------------------------------------------------------------------------
# AUD-006: git must not run on a workspace a still-running sandbox could rewrite .git of
# ---------------------------------------------------------------------------
class _BlockingBackend(SandboxBackend):
    name = "blocking-test"

    def __init__(self) -> None:
        self.release = threading.Event()

    async def available(self) -> bool:
        return True

    async def run(self, spec: Any):  # type: ignore[override]
        yield {"type": "started", "container": "fake"}
        await asyncio.to_thread(self.release.wait, 30)
        yield {"type": "exit", "status": "completed", "exit_code": 0}

    async def kill(self, execution_id: str) -> None:
        self.release.set()


def _wait_execution(client: TestClient, pid: str, eid: str, status: str | None = None, timeout: float = 5) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        d = client.get(f"/api/projects/{pid}/executions/{eid}").json()
        if (status and d["status"] == status) or (not status and d["status"] not in ("queued", "running")):
            return d
        time.sleep(0.05)
    raise AssertionError(f"execution did not reach {status or 'a final state'}: {d}")


@requires_git
def test_git_refuses_while_unprotected_execution_runs_then_recovers(app_ctx) -> None:
    client, ctx = app_ctx
    backend = _BlockingBackend()
    ctx.executions.backend = backend
    pid = _project(client)  # no .git yet: a sandbox started now could create and rewrite .git concurrently
    ex = client.post(f"/api/projects/{pid}/executions", json={"command": "sleep 60"})
    assert ex.status_code == 200, ex.text
    _wait_execution(client, pid, ex.json()["id"], "running")
    r = client.post(f"/api/projects/{pid}/git/init")
    assert r.status_code == 409, r.text
    backend.release.set()
    _wait_execution(client, pid, ex.json()["id"])
    assert client.post(f"/api/projects/{pid}/git/init").status_code == 200


@requires_git
def test_git_keeps_working_while_execution_runs_when_git_dir_was_mounted_readonly(app_ctx) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "one\n"})
    assert client.post(f"/api/projects/{pid}/git/init").status_code == 200  # .git exists before the run
    backend = _BlockingBackend()
    ctx.executions.backend = backend
    ex = client.post(f"/api/projects/{pid}/executions", json={"command": "sleep 60"})
    assert ex.status_code == 200, ex.text
    _wait_execution(client, pid, ex.json()["id"], "running")
    try:
        assert client.get(f"/api/projects/{pid}/git/status").status_code == 200
    finally:
        backend.release.set()
        _wait_execution(client, pid, ex.json()["id"])


# ---------------------------------------------------------------------------
# AUD-007: the SSRF guards must treat every non-global address as internal
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("addr", ["100.64.0.7", "100.100.100.100", "192.0.0.8", "::ffff:10.0.0.5",
                                  "::ffff:100.64.0.1", "64:ff9b::7f00:1", "fd7a:115c:a1e0::1"])
def test_git_url_check_rejects_non_global_addresses(app_ctx, monkeypatch: pytest.MonkeyPatch, addr: str) -> None:
    import socket

    _, ctx = app_ctx
    family = socket.AF_INET6 if ":" in addr else socket.AF_INET
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(family, socket.SOCK_STREAM, 6, "", (addr, 443))])
    with pytest.raises(GitError):
        ctx.git.check_remote_url("https://github.com/example/repo.git")


@pytest.mark.parametrize("url,locality", [
    ("http://169.254.169.254/v1", "private_remote"),
    ("http://169.254.169.254/v1", "local"),
    ("http://[fe80::1]/v1", "local"),
    ("http://0.0.0.0:8080/v1", "local"),
    ("http://metadata.google.internal/v1", "private_remote"),
    ("https://127.0.0.1/v1", "cloud"),
    ("https://10.1.2.3/v1", "cloud"),
    ("https://[::1]/v1", "cloud"),
    ("https://2130706433/v1", "cloud"),      # integer spelling of 127.0.0.1
    ("https://0x7f.1/v1", "cloud"),          # hex/short spelling of 127.0.0.1
    ("https://LOCALHOST./v1", "cloud"),
    ("http://100.100.100.200/v1", "cloud"),  # CGNAT space is not a public provider address
])
def test_provider_base_url_rejects_metadata_and_internal_targets(url: str, locality: str) -> None:
    with pytest.raises(ValueError):
        validate_base_url(url, locality)


@pytest.mark.parametrize("url,locality", [
    ("http://127.0.0.1:8080/v1", "local"), ("http://10.0.0.5:11434/v1", "private_remote"),
    ("http://100.88.1.2:8000/v1", "private_remote"), ("http://llama:8080/v1", "local"),
    ("https://openrouter.ai/api/v1", "cloud"), ("https://generativelanguage.googleapis.com/v1beta/openai", "cloud"),
])
def test_provider_base_url_still_accepts_legitimate_targets(url: str, locality: str) -> None:
    assert validate_base_url(url, locality) == url.rstrip("/")


def test_ipaddress_assumption_documented() -> None:
    """Why `is_private` alone is not enough: CGNAT (Tailscale) space is neither private nor global."""
    ip = ipaddress.ip_address("100.64.0.1")
    assert not ip.is_private and not ip.is_global


# ---------------------------------------------------------------------------
# AUD-005 / AUD-007 follow-ups: scoped askpass, DNS pinning, explicit git-dir/work-tree
# ---------------------------------------------------------------------------
def test_askpass_prints_the_token_only_for_approved_hosts(tmp_path: Path) -> None:
    from airag.gitops.service import askpass_script

    script = tmp_path / "askpass.sh"
    script.write_text(askpass_script(["github.com"]))
    script.chmod(0o700)
    env = {"PATH": os.environ["PATH"], "AIRAG_PUSH_TOKEN": "synthetic-token-value"}

    def ask(prompt: str) -> tuple[int, str]:
        r = subprocess.run([str(script), prompt], env=env, capture_output=True, text=True, check=False)
        return r.returncode, r.stdout.strip()

    at = chr(64)  # built at run time: keeps a literal URL-with-userinfo out of the source
    assert ask("Username for 'https://github.com': ") == (0, "x-access-token")
    assert ask(f"Password for 'https://x-access-token{at}github.com': ") == (0, "synthetic-token-value")
    assert ask("Password for 'https://github.com:443/o/r.git': ") == (0, "synthetic-token-value")
    for bad in ("Password for 'https://attacker.example.invalid': ",
                "Password for 'https://github.com.attacker.example.invalid': ",       # look-alike suffix
                "Password for 'https://notgithub.com': ",                              # look-alike prefix
                f"Password for 'https://github.com{at}attacker.example.invalid': ",    # approved name used as a user
                "Password for 'ssh://git.example.invalid': ", ""):
        code, out = ask(bad)
        assert code != 0 and "synthetic" not in out, (bad, code, out)


@requires_git
def test_clone_and_push_pin_the_validated_addresses(app_ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    _, ctx = app_ctx
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("140.82.112.3", port)),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:4700::1111", port))])
    assert ctx.git.remote_pin("https://github.com/o/r.git") == [
        "http.curloptResolve=github.com:443:140.82.112.3,[2606:4700::1111]"]
    seen: dict[str, Any] = {}

    def fake_git(cwd: Any, args: list[str], **kw: Any) -> str:
        seen["args"], seen["config"] = args, kw.get("extra_config")
        raise GitError("stop here")

    monkeypatch.setattr(ctx.git, "_git", fake_git)
    pid = _project(app_ctx[0])
    with pytest.raises(GitError):
        ctx.git.clone(pid, "https://github.com/o/r.git")
    assert seen["config"] == ["http.curloptResolve=github.com:443:140.82.112.3,[2606:4700::1111]"]


@requires_git
def test_git_ignores_core_worktree_redirection(app_ctx, tmp_path: Path) -> None:
    client, ctx = app_ctx
    pid = _project(client)
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "one\n"})
    assert client.post(f"/api/projects/{pid}/git/init").status_code == 200
    root = Path(ctx.workspace.root(pid))
    other = tmp_path / "other"
    other.mkdir()
    (other / "host-secret.txt").write_text("not part of the workspace\n")
    _raw_git(root, "config", "--local", "core.worktree", str(other))
    # Bypass the config check (as a race would) and run a command directly: it must still use the workspace.
    out = ctx.git._git(str(root), ["status", "--porcelain=v2", "-z", "--untracked-files=normal"])
    assert "host-secret.txt" not in out
    assert "a.txt" in out


# ---------------------------------------------------------------------------
# AUD-021: the sandbox broker mounts only what it needs (rendered compose model, no daemon required)
# ---------------------------------------------------------------------------
@pytest.mark.skipif(shutil.which("docker") is None, reason="docker CLI is not installed")
def test_compose_broker_mounts_only_the_workspaces() -> None:
    import json

    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, "AIRAG_HOST_DATA_DIR": "/srv/airag-test-data"}
    r = subprocess.run(["docker", "compose", "--profile", "sandbox", "config", "--format", "json"], cwd=root, env=env,
                       capture_output=True, text=True, check=False)
    if r.returncode != 0 and "compose" in r.stderr.lower() and "not a docker command" in r.stderr.lower():
        pytest.skip("docker compose plugin is not installed")
    assert r.returncode == 0, r.stderr
    broker = json.loads(r.stdout)["services"]["sandbox-broker"]
    targets = {v["target"]: v for v in broker["volumes"]}
    # /data itself may only be an empty tmpfs (the image declares VOLUME /data), never the host data directory.
    assert targets.get("/data", {}).get("type") in (None, "tmpfs"), \
        "the broker mounts the whole data directory (database, uploads, backups)"
    assert targets["/data/workspaces"]["source"] == "/srv/airag-test-data/workspaces"
    assert targets["/data/workspaces"].get("read_only") is True
    assert "/var/run/docker.sock" in targets


# ---------------------------------------------------------------------------
# AUD-020: compressed tar bombs are rejected after a bounded amount of decompression
# ---------------------------------------------------------------------------
def _bomb(path: Path, comp: str, declared_mb: int) -> None:
    import gzip
    import lzma
    import tarfile

    with open(path, "wb") as raw:
        cm = gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=6) if comp == "gz" else lzma.LZMAFile(raw, "wb", preset=1)
        with tarfile.open(fileobj=cm, mode="w|") as tar:
            ti = tarfile.TarInfo("big.bin")
            ti.size = declared_mb * 1024 * 1024

            class Zeros:
                left = ti.size

                def read(self, n: int = -1) -> bytes:
                    n = self.left if n < 0 else min(n, self.left)
                    self.left -= n
                    return b"\0" * n

            tar.addfile(ti, Zeros())
        cm.close()


@pytest.mark.parametrize("comp", ["gz", "xz"])
def test_compressed_tar_bomb_is_rejected_quickly(tmp_path: Path, comp: str) -> None:
    from airag.workspace.archives import ArchiveError, ArchiveLimits, import_archive

    bomb = tmp_path / f"bomb.{comp}"
    _bomb(bomb, comp, 1024)  # 1 GiB of zeros in well under 2 MB; the baseline decompressed all of it first (1-2 s)
    root = tmp_path / "ws"
    root.mkdir()
    t0 = time.perf_counter()
    with pytest.raises(ArchiveError):
        import_archive(str(root), bomb, limits=ArchiveLimits(max_total_bytes=4 * 1024 * 1024,
                                                              max_file_bytes=2 * 1024 * 1024))
    assert time.perf_counter() - t0 < 0.4, "the whole bomb was decompressed before it was rejected"
    assert not list(root.iterdir())


@pytest.mark.parametrize("mode,ext", [("w:gz", "tar.gz"), ("w:xz", "tar.xz"), ("w:bz2", "tar.bz2"), ("w", "tar")])
def test_legitimate_tar_archives_still_import(tmp_path: Path, mode: str, ext: str) -> None:
    import io
    import tarfile

    from airag.workspace.archives import import_archive

    arc = tmp_path / f"ok.{ext}"
    with tarfile.open(arc, mode) as tar:
        for name, data in (("src/a.py", b"print('a')\n"), ("README.md", b"# hi\n"), ("empty.txt", b"")):
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tar.addfile(ti, io.BytesIO(data))
    root = tmp_path / "ws"
    root.mkdir()
    rep = import_archive(str(root), arc)
    assert sorted(rep.files) == ["README.md", "empty.txt", "src/a.py"]
    assert (root / "src" / "a.py").read_bytes() == b"print('a')\n"


def test_corrupt_compressed_tar_is_a_clean_archive_error(tmp_path: Path) -> None:
    from airag.workspace.archives import ArchiveError, import_archive

    bad = tmp_path / "corrupt.tar.gz"
    bad.write_bytes(b"\x1f\x8b\x08\x00" + b"definitely not a deflate stream" * 20)
    root = tmp_path / "ws"
    root.mkdir()
    with pytest.raises(ArchiveError):
        import_archive(str(root), bad)


# ---------------------------------------------------------------------------
# AUD-026: create-only writes must not replace a file that appears after the existence check
# ---------------------------------------------------------------------------
def test_no_clobber_write_keeps_a_file_created_in_the_race_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from airag.workspace import safefs

    root = tmp_path / "ws"
    root.mkdir()
    real_token = safefs.secrets.token_hex

    def racing_token(n: int) -> str:
        # Runs after the existence check and before the file is published: another writer wins the race.
        (root / "target.txt").write_bytes(b"the other writer's data")
        return real_token(n)

    monkeypatch.setattr(safefs.secrets, "token_hex", racing_token)
    with pytest.raises(FileExistsError):
        safefs.write_file(str(root), "target.txt", b"mine", overwrite=False)
    monkeypatch.undo()
    assert (root / "target.txt").read_bytes() == b"the other writer's data"
    assert not [p for p in root.iterdir() if p.name.startswith(".airag-tmp-")], "temporary file was left behind"


def test_overwrite_and_create_writes_still_work(tmp_path: Path) -> None:
    from airag.workspace import safefs

    root = tmp_path / "ws"
    root.mkdir()
    safefs.write_file(str(root), "d/new.txt", b"one", overwrite=False)
    assert (root / "d" / "new.txt").read_bytes() == b"one"
    with pytest.raises(FileExistsError):
        safefs.write_file(str(root), "d/new.txt", b"two", overwrite=False)
    safefs.write_file(str(root), "d/new.txt", b"three")  # overwrite is the default
    assert (root / "d" / "new.txt").read_bytes() == b"three"
    assert (root / "d" / "new.txt").stat().st_mode & 0o777 == 0o644
