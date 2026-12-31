"""Tests for what the mutation run found unprotected. They all PASS with the unchanged source of RC9; each one named after a mutant (mutants.py)
fails if that mutant is applied. So they show two things: the survivor is no equivalent mutant, and the present source does the right thing.

Run: cd $AIRAG_SRC && PYTHONPATH=backend:tests python -m pytest -p no:cacheprovider -p conftest <this file>
(``-p conftest`` loads the fixtures and the network guard of the repository). Synthetic data; no other computer is contacted.
"""
import asyncio
import json
import os
import sqlite3
import tarfile
import time

import numpy as np
import pytest

from airag.agent import acceptance, arbiter
from airag.core import redaction
from airag.db import now
from airag.ops import backup
from airag.privacy import ClassificationError, validate_approvals
from airag.providers import costs
from airag.providers.base import ChatRequest, GenerationParams, ProviderConfig
from airag.retrieval import chunking, search
from airag.workers.broker import WorkerAuthError
from airag.workspace import patches, safefs
from conftest import TEST_PASSWORD, login, make_settings


# --- backups --------------------------------------------------------------------------------------------------------
def test_B01_a_record_without_its_parent_is_noticed(ctx):
    ctx.db.close()
    raw = sqlite3.connect(ctx.settings.db_path)
    raw.execute("INSERT INTO conversations(id, owner_id, title, created_at, updated_at) VALUES ('c_x', 'u_nobody', 't', 1, 1)")
    raw.commit()
    raw.close()
    with pytest.raises(backup.BackupError, match="missing record"):
        backup.create_backup(ctx.settings, ctx.settings.data_dir / "b.tar.gz")


def test_B03_a_link_to_another_project_is_not_kept():
    assert backup._link_stays_inside("data/workspaces/p_1/a/link", "../b")
    assert not backup._link_stays_inside("data/workspaces/p_1/a/link", "../../p_2/b")
    assert not backup._link_stays_inside("data/workspaces/p_1/link", "../../../airag.db")


def test_B05_the_rest_of_a_failed_upload_is_not_in_a_backup(ctx):
    ctx.settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    rest = "f_" + "0" * 32 + ".bin"
    assert backup._UPLOAD.fullmatch(rest)
    (ctx.settings.uploads_dir / rest).write_text("half")
    out = backup.create_backup(ctx.settings, ctx.settings.data_dir / "b.tar.gz")
    with tarfile.open(out) as tar:
        assert not [n for n in tar.getnames() if n.endswith(rest)]


def test_B06_files_that_change_while_they_are_copied_are_copied_again(ctx, monkeypatch):
    tree = ctx.settings.workspaces_dir / "p_1"
    tree.mkdir(parents=True)
    (tree / "a.txt").write_text("one")
    ctx.db.execute("INSERT INTO users(id, username, password_hash, created_at, updated_at) VALUES ('u_1', 'x', 'x', 1, 1)")
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES ('p_1', 'u_1', 'p', 1, 1)")
    real, times = backup._add_file, []

    def add(tar, src, arc):
        m = real(tar, src, arc)
        if arc.endswith("a.txt"):
            times.append(1)
            if len(times) == 1:
                (tree / "a.txt").write_text("another content")
        return m

    monkeypatch.setattr(backup, "_add_file", add)
    out = backup.create_backup(ctx.settings, ctx.settings.data_dir / "b.tar.gz")
    with tarfile.open(out) as tar:
        assert tar.extractfile("data/workspaces/p_1/a.txt").read() == b"another content"
    assert len(times) == 2


# --- patches, files --------------------------------------------------------------------------------------------------
def test_D01_a_hunk_never_goes_in_front_of_the_one_before_it():
    text = "a\nb\nx\na\nb\n"
    hunks = [{"old_start": 3, "lines": ["-x", "+X"]}, {"old_start": 1, "lines": [" a", "-b", "+B"]}]
    assert patches.apply_hunks(text, hunks) == "a\nb\nX\na\nB\n"


def test_D04_a_file_with_zero_bytes_is_no_text(ctx):
    ctx.workspace.ensure("p_1")
    (ctx.settings.workspaces_dir / "p_1" / "a.bin").write_bytes(b"a\x00b\n")
    with pytest.raises(patches.PatchError, match="binary"):
        ctx.patches.current_text("p_1", "a.bin")


def test_F04_a_file_that_grows_while_it_is_read_is_refused(tmp_path, monkeypatch):
    (tmp_path / "a").write_bytes(b"x" * 10)
    real = os.fstat

    def grows(fd):
        st = real(fd)
        with open(tmp_path / "a", "ab") as f:
            f.write(b"y" * 100)
        return st

    monkeypatch.setattr(os, "fstat", grows)
    with pytest.raises(safefs.PathError, match="too large"):
        safefs.read_file(str(tmp_path), "a", 50)


# --- search ---------------------------------------------------------------------------------------------------------
def _index(ctx, client, docs):
    pid = client.post("/api/projects", json={"name": "p"}).json()["id"]
    for name, text in docs.items():
        assert client.put(f"/api/projects/{pid}/files/content", json={"path": name, "content": text}).status_code == 200
    assert client.post(f"/api/projects/{pid}/index").status_code == 200
    return pid


def test_S03_a_name_of_a_symbol_counts_more_than_its_mention(app_ctx):
    client, ctx = app_ctx
    body = "\n".join(f"    v{i} = {i}" for i in range(6))
    pid = _index(ctx, client, {"a.py": f"def first():\n{body}\n    return gearbox\n", "b.py": f"def gearbox():\n{body}\n    return other\n"})
    hits = search.keyword_search(ctx.db, [pid], "gearbox", 5)
    assert [h.path for h in hits] == ["b.py", "a.py"] and hits[0].score > hits[1].score * 1.2


def _vector(ctx, client, **kw):
    pid = _index(ctx, client, {"a.md": "alpha words"})
    cid = ctx.db.scalar("SELECT id FROM chunks WHERE project_id = ?", (pid,))
    ctx.db.execute("DELETE FROM embeddings")
    ctx.db.execute("INSERT INTO embeddings(chunk_id, project_id, model_key, dim, vector) VALUES (?,?,'k',2,?)", (cid, pid, np.array([1, 0], dtype=np.float32).tobytes()))
    ctx.db.execute("UPDATE documents SET embedding_key = 'k'")
    ctx.db.execute("UPDATE index_state SET embedding_model_key = 'k', version = version + 1")
    return search.vector_search(ctx.db, search.VectorCache(), [pid], [3.0, 4.0], "k", 5, **kw)


def test_S07_the_score_of_a_vector_is_the_cosine(app_ctx):
    (hit,) = _vector(app_ctx[1], app_ctx[0])
    assert hit.score == pytest.approx(0.6)


def test_S08_the_least_score_leaves_out_what_is_below(app_ctx):
    assert not _vector(app_ctx[1], app_ctx[0], min_score=0.61)


def test_S08_the_least_score_keeps_what_is_above(app_ctx):
    assert len(_vector(app_ctx[1], app_ctx[0], min_score=0.59)) == 1


def test_K02_passages_overlap():
    a, b, *_ = chunking.chunk_document("\n".join(f"line number {i:04d}" for i in range(60)), "text", 400, 60)
    shared = set(a.text.split("\n")) & set(b.text.split("\n"))
    assert len(shared) >= 3 and b.start_line <= a.end_line


def test_K03_a_comment_in_a_code_block_is_no_heading():
    text = "# Setup\n\nText.\n\n```sh\n# install it\nmake\n```\n\n## Next\n\nMore.\n"
    assert {c.symbol for c in chunking.chunk_markdown(text, 60, 0)} == {"Setup", "Next"}


# --- secrets -------------------------------------------------------------------------------------------------------
def test_X02_directories_of_secrets_in_any_case():
    assert redaction.is_secret_path(".SSH/known") and redaction.is_secret_path("a/Secrets/list.txt")


def test_X03_a_value_that_is_hidden_already_stays_readable():
    assert redaction.redact("password = ************")[1] == 0


# --- money ---------------------------------------------------------------------------------------------------------
def test_C05_a_picture_counts_before_the_request():
    m = [{"role": "user", "content": [{"type": "text", "text": "what is this?"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]}]
    assert costs.size_of(ChatRequest(messages=m, model="m", params=GenerationParams())) >= 3000


async def test_C08_an_ended_request_is_no_longer_open(ctx):
    cfg = ProviderConfig(id="p", kind="openai_compatible", display_name="p", locality="cloud", base_url="https://x.example.invalid/v1", approved_classifications=["public"], config={"may_cost": True})
    t = await ctx.providers.costs.reserve(cfg, "m", "chat", price=costs.Price(1e-6, 1e-6, 0.0, "owner"), prompt_tokens=1, max_tokens=1)
    assert len(ctx.providers.costs.open) == 1
    t.end("complete")
    assert not ctx.providers.costs.open


# --- sign-in, requests ---------------------------------------------------------------------------------------------
def test_A02_a_disabled_account_cannot_sign_in(app_ctx):
    client, ctx = app_ctx
    ctx.auth.create_user("bob", TEST_PASSWORD)
    ctx.auth.set_disabled("bob", True)
    assert client.post("/api/auth/login", json={"username": "bob", "password": TEST_PASSWORD}).status_code == 401


def test_A03_a_session_ends_after_a_pause(app_ctx):
    client, ctx = app_ctx
    assert client.get("/api/projects").status_code == 200
    ctx.db.execute("UPDATE sessions SET last_seen_at = ?", (now() - ctx.auth.idle_s - 1,))
    assert client.get("/api/projects").status_code == 401


def _asgi(app, headers, method="GET", path="/api/health", body=b""):
    said = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(m):
        said.append(m)

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "path": path, "raw_path": path.encode(), "query_string": b"",
             "headers": headers, "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80), "scheme": "http", "root_path": ""}
    asyncio.run(app(scope, receive, send))
    return said[0]["status"]


def test_W02_a_request_without_a_host_is_refused(app_ctx):
    app = app_ctx[0].app
    assert _asgi(app, []) == 400 and _asgi(app, [(b"host", b"testserver")]) != 400


def test_W03_the_body_of_a_patch_has_a_limit(app_ctx):
    client, _ = app_ctx
    pid = client.post("/api/projects", json={"name": "p"}).json()["id"]
    r = client.patch(f"/api/projects/{pid}", content=b"{}", headers={"Content-Type": "application/json", "Content-Length": str(10**12)})
    assert r.status_code == 413


# --- privacy -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("locality", ["private_remote", "worker_pool", "cloud"])
def test_P02_local_only_cannot_be_approved_for_another_computer(locality):
    with pytest.raises(ClassificationError):
        validate_approvals(["local_only"], locality)


def _models(ctx):
    from airag.evaluation.scripted import install
    return install(ctx, "here", ["from here"]), install(ctx, "away", ["from outside"], locality="cloud", approved=["public", "private"])


def test_H03_a_file_of_another_project_cannot_be_attached(app_ctx):
    client, ctx = app_ctx
    here, _ = _models(ctx)
    a, b = (client.post("/api/projects", json={"name": n}).json()["id"] for n in "ab")
    f = client.post("/api/files", files={"file": ("a.txt", b"text of a", "text/plain")}, data={"project_id": a, "kind": "attachment"}).json()["id"]
    cid = client.post("/api/conversations", json={"project_id": b, "provider_id": "here"}).json()["id"]
    r = client.post(f"/api/conversations/{cid}/messages", json={"content": "x", "stream": False, "attachment_ids": [f]})
    assert r.status_code == 403 and not here.requests


@pytest.mark.parametrize("where", ["message", "conversation"])
def test_H04_the_choice_only_this_computer_keeps_a_question_here(app_ctx, where):
    client, ctx = app_ctx
    _, away = _models(ctx)
    cid = client.post("/api/conversations", json={"provider_id": "away"}).json()["id"]
    if where == "conversation":
        assert client.patch(f"/api/conversations/{cid}", json={"settings": {"local_only": True}}).status_code == 200
    r = client.post(f"/api/conversations/{cid}/messages", json={"content": "x", "stream": False, **({"local_only": True} if where == "message" else {})})
    assert r.status_code == 409 and not away.requests, r.text


# --- workers -------------------------------------------------------------------------------------------------------
@pytest.fixture
def broker(ctx):
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="Pool", locality="worker_pool", approved_classifications=["public"]))
    return ctx.broker


def test_J02_a_worker_does_not_outlive_its_enrollment(broker):
    token, info = broker.create_enrollment("pool", ttl_hours=1)
    broker.token_ttl_s = 100 * 3600
    _, _, expires = broker.register(token, name="w", models=[], capabilities={})
    assert expires <= info["expires_at"] + 1


def test_J03_a_stale_worker_does_not_return_after_its_token_was_withdrawn(broker):
    token, info = broker.create_enrollment("pool")
    wid, wtoken, _ = broker.register(token, name="w", models=[], capabilities={})
    broker.db.execute("UPDATE workers SET status = 'stale' WHERE id = ?", (wid,))
    broker.revoke_enrollment(info["id"])
    with pytest.raises(WorkerAuthError):
        broker.authenticate(wtoken)


# --- agent, database -----------------------------------------------------------------------------------------------
def test_G02_numbers_that_differ_are_not_equal():
    assert arbiter._equal(1.5, 1.5000000001) and not arbiter._equal(3.14, 3.1) and not arbiter._equal(1.05, 1.0)


def test_G05_a_test_that_always_passes_is_taken_out():
    text = "def test_r1_a():\n    assert f(1) == 2\n\n\ndef test_r1_b():\n    assert f(1) == 2\n    assert True\n"
    left, why = acceptance.prune(text, {"R1"})
    assert "test_r1_a" in left and "test_r1_b" not in left and "always passes" in why[0]


def test_Q03_a_database_file_that_was_exchanged_is_noticed(ctx):
    assert ctx.db.readable()
    copy = ctx.settings.db_path.with_name("copy")
    copy.write_bytes(ctx.settings.db_path.read_bytes())
    os.replace(copy, ctx.settings.db_path)
    assert not ctx.db.readable()


_ = (json, time, login, make_settings)
