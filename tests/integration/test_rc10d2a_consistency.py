"""RC10D.2A: a search, an answer and a citation show what the files say now, whoever has changed them, and nothing old goes to a model.

CLAUDE-052, CODEX-11, CODEX-15, and what changes between the search and the moment at which a question leaves (section 8 of the assignment).

EVIDENCE LEVEL: the application in this process with the simulated provider and the built-in embedder; invented texts in temporary directories.
What happens "meanwhile" happens at a fixed place in the code, not after a pause.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import subprocess
import threading
import time
import zipfile
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.core.context import build_context
from airag.providers.base import ProviderConfig
from conftest import login, requires_git
from rc10d2a_tools import ask, attach, conversation, index, ok, project, remove, search, texts, upload, write

OLD, NEW = "Zqvorlax7731", "Xjumbrel2204"
WAS, IS = f"The {OLD} valve is opened at 23 bar.\n", f"The {NEW} valve is opened at 41 bar.\n"  # the same length
assert len(WAS) == len(IS)
MODES = ("keyword", "vector", "hybrid")


@pytest.fixture
def world(app_ctx: Any) -> tuple[Any, Any, str]:
    client, ctx = app_ctx
    p = project(client)
    write(client, p, "docs/a.md", WAS)
    write(client, p, "docs/other.md", "The Bramblewick kettle boils in 4 minutes.\n")
    index(client, p)
    for mode in MODES:  # the vectors are in memory from now on
        assert OLD in texts(client, p, f"{OLD} valve", mode)
    return client, ctx, p


def on_disk(ctx: Any, p: str, path: str) -> Any:
    return ctx.settings.workspaces_dir / p / path


# --- every way to change a file (CLAUDE-052) ----------------------------------------------------------------------------------------
def by_editor(client: Any, ctx: Any, p: str) -> None:
    write(client, p, "docs/a.md", IS)


def by_hand(client: Any, ctx: Any, p: str) -> None:
    on_disk(ctx, p, "docs/a.md").write_text(IS + "\n")


def by_hand_with_the_same_size_and_time(client: Any, ctx: Any, p: str) -> None:  # CODEX-15
    f = on_disk(ctx, p, "docs/a.md")
    st = f.stat()
    f.write_text(IS)
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert (f.stat().st_size, f.stat().st_mtime_ns) == (st.st_size, st.st_mtime_ns)


def by_patch(client: Any, ctx: Any, p: str) -> None:
    diff = f"--- a/docs/a.md\n+++ b/docs/a.md\n@@ -1 +1 @@\n-{WAS}+{IS}"
    pt = ok(client.post(f"/api/projects/{p}/patches", json={"title": "t", "diff": diff}))
    ok(client.post(f"/api/projects/{p}/patches/{pt['id']}/decision", json={"approve": True}))


def by_archive(client: Any, ctx: Any, p: str) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("docs/a.md", IS)
    ok(client.post(f"/api/projects/{p}/archive/import", files={"file": ("a.zip", buf.getvalue(), "application/zip")}, data={"overwrite": "true"}))


CHANGES = [by_editor, by_hand, by_hand_with_the_same_size_and_time, by_patch, by_archive]


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("change", CHANGES)
def test_defect_a_changed_file_is_not_found_with_its_old_text(world: Any, change: Callable[..., None], mode: str) -> None:
    client, ctx, p = world
    change(client, ctx, p)
    assert OLD not in texts(client, p, f"{OLD} valve", mode), "the first search after the change, with the vectors in memory"
    assert search(client, p, "valve", mode)["info"]["pending_documents"] == 1, "that something is missing is said"
    assert "Bramblewick" in texts(client, p, "Bramblewick kettle", mode), "the others stay"
    index(client, p)
    assert NEW in texts(client, p, f"{NEW} valve", mode) and OLD not in texts(client, p, f"{OLD} valve", mode)
    assert "pending_documents" not in search(client, p, "valve", mode)["info"]


@pytest.mark.parametrize("restart", [False, True])
def test_defect_the_same_with_nothing_in_memory(world: Any, restart: bool) -> None:
    client, ctx, p = world
    by_hand_with_the_same_size_and_time(client, ctx, p)
    ctx.retrieval.cache.invalidate(p)
    if restart:
        with TestClient(create_app(build_context(ctx.settings), background=False), base_url="http://testserver") as c:
            login(c)
            assert OLD not in texts(c, p, f"{OLD} valve", "vector")
    assert OLD not in texts(client, p, f"{OLD} valve", "vector")


GONE: dict[str, Callable[..., Any]] = {
    "editor": lambda client, ctx, p: remove(client, p, "docs/a.md", forever=False),
    "forever": lambda client, ctx, p: remove(client, p, "docs/a.md"),
    "folder": lambda client, ctx, p: remove(client, p, "docs", forever=False),
    "hand": lambda client, ctx, p: on_disk(ctx, p, "docs/a.md").unlink(),
    "hand, a folder": lambda client, ctx, p: shutil.rmtree(on_disk(ctx, p, "docs")),
    "now a link": lambda client, ctx, p: (on_disk(ctx, p, "docs/a.md").unlink(), on_disk(ctx, p, "docs/a.md").symlink_to("other.md")),
}


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("how", GONE)
def test_defect_a_deleted_file_is_not_found(world: Any, how: str, mode: str) -> None:
    client, ctx, p = world
    GONE[how](client, ctx, p)
    assert OLD not in texts(client, p, f"{OLD} valve", mode)


@pytest.mark.parametrize("src, dst, path", [("docs/a.md", "docs/b.md", "docs/b.md"), ("docs", "papers", "papers/a.md")])
def test_defect_a_renamed_file_is_not_shown_under_its_old_name(world: Any, src: str, dst: str, path: str) -> None:
    client, ctx, p = world
    before = ctx.db.scalar("SELECT id FROM documents WHERE path = 'docs/a.md'")
    ok(client.post(f"/api/projects/{p}/files/rename", json={"src": src, "dst": dst}))
    assert "docs/a.md" not in [h["path"] for h in search(client, p, f"{OLD} valve")["results"]]
    index(client, p)
    [hit] = [h for h in search(client, p, f"{OLD} valve")["results"] if OLD in h["text"]]
    assert hit["path"] == path and hit["document_id"] == before, "it is the same document in another place"


@requires_git
def test_defect_after_another_branch_is_checked_out_the_files_of_the_first_are_not_found(world: Any) -> None:
    client, ctx, p = world
    root = ctx.settings.workspaces_dir / p

    def git(*a: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], cwd=root, check=True, capture_output=True)

    ok(client.post(f"/api/projects/{p}/git/init"))
    git("add", "-A")
    git("commit", "-qm", "one")
    git("switch", "-qc", "other")
    (root / "docs/a.md").write_text(IS)
    git("commit", "-qam", "two")
    git("switch", "-q", "-")
    index(client, p)
    assert OLD in texts(client, p, f"{OLD} valve")
    ok(client.post(f"/api/projects/{p}/git/checkout", json={"name": "other"}))
    assert OLD not in texts(client, p, f"{OLD} valve")
    assert ctx.db.scalar("SELECT status FROM documents WHERE path = 'docs/a.md'") == "pending", "noticed at once, not only by the search"


def test_an_unchanged_file_stays_in_the_index(world: Any) -> None:
    """Negative control: touched, copied over with the same content, or read-only for a moment is not changed."""
    client, ctx, p = world
    f = on_disk(ctx, p, "docs/a.md")
    os.utime(f)
    f.write_text(WAS)
    ctx.retrieval.look_at_all()
    for mode in MODES:
        assert OLD in texts(client, p, f"{OLD} valve", mode)
    assert "pending_documents" not in search(client, p, "valve")["info"]
    on_disk(ctx, p, "").rename(on_disk(ctx, p + "x", ""))  # a disk that is not mounted
    assert search(client, p, f"{OLD} valve")["results"] == [], "what cannot be compared is not given out"
    ctx.retrieval.look_at_all()
    on_disk(ctx, p + "x", "").rename(on_disk(ctx, p, ""))
    assert OLD in texts(client, p, f"{OLD} valve"), "and is not thrown away either"


def test_comparing_files_that_only_got_other_times_changes_no_record_and_reads_each_once(world: Any, monkeypatch: Any) -> None:
    """As after a restore or a move to another machine: the drill of the installation compares all tables row by row."""
    from airag.retrieval import service

    client, ctx, p = world
    for f in on_disk(ctx, p, "docs").iterdir():
        os.utime(f)
    before = [tuple(r) for r in ctx.db.query("SELECT * FROM documents ORDER BY id")]
    time.sleep(0.15)  # a file that was written just now is read again, because its clock is coarse
    read, reads = service.safefs.read_file, []
    monkeypatch.setattr(service.safefs, "read_file", lambda root, rel, *a: (reads.append(rel), read(root, rel, *a))[1])
    for _ in range(3):
        assert ctx.retrieval.look_at_all() == 0
    assert sorted(r for r in reads if r != ".gitignore") == sorted(r["source_ref"] for r in ctx.db.query("SELECT source_ref FROM documents WHERE source = 'workspace'")) != []
    assert [tuple(r) for r in ctx.db.query("SELECT * FROM documents ORDER BY id")] == before


def test_a_small_change_does_not_index_the_project_anew(world: Any) -> None:
    client, ctx, p = world
    kept = ctx.db.scalar("SELECT c.id FROM chunks c WHERE path = 'docs/other.md'")
    write(client, p, "docs/a.md", IS)
    stats = index(client, p)
    assert (stats["indexed"], stats["unchanged"]) == (1, 1), stats
    assert ctx.db.scalar("SELECT c.id FROM chunks c WHERE path = 'docs/other.md'") == kept


def test_changed_files_do_not_take_the_places_of_others(world: Any) -> None:
    client, ctx, p = world
    for i in range(30):
        write(client, p, f"many/{i}.md", f"The {OLD} valve {OLD} number {i}.\n")
    write(client, p, "many/good.md", f"Once upon a time there was a long story in which somebody mentioned the {OLD} at the very end of it all.\n")
    index(client, p)
    for i in range(30):
        on_disk(ctx, p, f"many/{i}.md").write_text(f"now something else {i}\n")
    found = search(client, p, OLD, k=2)["results"]
    assert {h["path"] for h in found} <= {"docs/a.md", "many/good.md"} and len(found) == 2


def test_a_new_file_is_announced(world: Any) -> None:
    client, _, p = world
    write(client, p, "new.md", IS)
    write(client, p, ".env", "A=1\n")  # never indexed, so never missing either
    assert search(client, p, "valve")["info"]["pending_documents"] == 1
    assert ok(client.get(f"/api/projects/{p}/documents", params={"state": "waiting"}))["counts"]["waiting"] == 1


# --- citations ----------------------------------------------------------------------------------------------------------------------
def states(client: Any, cid: str) -> list[tuple[str, str]]:
    return [(c["path"], c["state"]) for m in ok(client.get(f"/api/conversations/{cid}"))["messages"] for c in m.get("citations") or [] if "a.md" in c["path"]]


@pytest.mark.parametrize("change, state", [(by_hand_with_the_same_size_and_time, "changed"), (by_editor, "changed"), (GONE["hand"], "deleted"), (GONE["editor"], "deleted")])
def test_defect_a_citation_says_that_its_file_is_not_the_same_any_more(world: Any, change: Callable[..., None], state: str) -> None:
    client, ctx, p = world
    cid = conversation(client, p, settings={"grounding": "assisted"})
    ok(ask(client, cid, f"At which pressure is the {OLD} valve opened?"))
    assert states(client, cid) == [("docs/a.md", "current")]
    change(client, ctx, p)
    assert states(client, cid) == [("docs/a.md", state)], "before the index is updated"
    index(client, p)
    assert states(client, cid) == [("docs/a.md", state)], "and after it"


def test_defect_a_citation_leads_to_the_new_name_at_once(world: Any) -> None:
    client, ctx, p = world
    cid = conversation(client, p, settings={"grounding": "assisted"})
    ok(ask(client, cid, f"At which pressure is the {OLD} valve opened?"))
    ok(client.post(f"/api/projects/{p}/files/rename", json={"src": "docs/a.md", "dst": "b.md"}))
    [c] = [c for m in ok(client.get(f"/api/conversations/{cid}"))["messages"] for c in m.get("citations") or [] if c["path"] == "docs/a.md"]
    assert c["state"] == "moved" and c["now"]["path"] == "b.md"


# --- answers -----------------------------------------------------------------------------------------------------------------------
def heard(ctx: Any, monkeypatch: Any, provider: str = "simulated") -> list[str]:
    out: list[str] = []
    p = ctx.providers.get(provider)
    real = p.stream_chat
    monkeypatch.setattr(p, "stream_chat", lambda req, cancel: (out.append(json.dumps(req.messages)), real(req, cancel))[1])
    return out


@pytest.mark.parametrize("grounding", ["assisted", "strict"])
def test_defect_a_model_does_not_get_the_text_of_a_changed_file(world: Any, grounding: str, monkeypatch: Any) -> None:
    client, ctx, p = world
    cid, got = conversation(client, p), heard(ctx, monkeypatch)
    by_hand_with_the_same_size_and_time(client, ctx, p)
    out = ok(ask(client, cid, "At which pressure is the valve opened?", grounding=grounding))
    shown = ok(client.post(f"/api/conversations/{cid}/preview", json={"content": "At which pressure is the valve opened?", "grounding": grounding}))
    assert not [t for t in got if OLD in t] and OLD not in json.dumps(shown) and OLD not in json.dumps(out)


def test_defect_a_strict_refusal_says_that_changed_files_are_missing(app_ctx: Any) -> None:
    client, _ = app_ctx
    p = project(client)
    write(client, p, "a.md", WAS)
    index(client, p)
    write(client, p, "a.md", IS)
    out = ok(ask(client, conversation(client, p), f"At which pressure is the {NEW} valve opened?", grounding="strict"))
    assert "1 new or changed file(s)" in out["content"] and "update the index" in out["content"]


# --- meanwhile (section 8) ---------------------------------------------------------------------------------------------------------
QUESTION = "At which pressure is the valve opened?"


def before_it_is_stored(ctx: Any, monkeypatch: Any, act: Callable[[], Any]) -> None:
    """After the search, and before the question is stored."""
    real = ctx.chat._first_that_fits

    def then(turn: Any) -> Any:
        out = real(turn)
        act()
        return out

    monkeypatch.setattr(ctx.chat, "_first_that_fits", then)


def before_it_leaves(ctx: Any, monkeypatch: Any, act: Callable[[], Any]) -> None:
    """After the question is stored, and before a request goes out."""
    real, done = ctx.chat._generate, []

    async def then(*a: Any, **kw: Any) -> Any:
        if not done:
            done.append(1)
            await asyncio.to_thread(act)
        return await real(*a, **kw)

    monkeypatch.setattr(ctx.chat, "_generate", then)


class Meanwhile:
    def __init__(self, client: Any, ctx: Any) -> None:
        self.client, self.ctx = client, ctx
        self.p = project(client)
        self.fid, self.spare = upload(client, self.p, "valve.md", WAS), upload(client, self.p, "kettle.md", "The Bramblewick kettle boils in 4 minutes.\n")
        write(client, self.p, "w.md", f"In the workspace: {WAS}")
        index(client, self.p)
        self.cid = conversation(client, self.p, settings={"grounding": "assisted"})
        self.a = attach(client, self.cid, self.p, "attached.txt", f"Attached: {WAS}")
        self.first = ok(ask(client, self.cid, "What is attached?", attachment_ids=[self.a], grounding="general"))

    def replace(self) -> None:
        new = upload(self.client, self.p, "valve.md", IS)
        ok(self.client.post(f"/api/projects/{self.p}/documents/replace", json={"old": self.fid, "new": new}))

    ACTS: dict[str, Callable[[Any], Any]] = {
        "document deleted": lambda s: ok(s.client.delete(f"/api/files/{s.fid}")),
        "document replaced": replace,
        "file changed by hand": lambda s: on_disk(s.ctx, s.p, "w.md").write_text(IS),
        "file changed": lambda s: write(s.client, s.p, "w.md", IS),
        "file deleted": lambda s: remove(s.client, s.p, "w.md"),
        "file moved": lambda s: ok(s.client.post(f"/api/projects/{s.p}/files/rename", json={"src": "w.md", "dst": "x.md"})),
        "document classified": lambda s: s.ctx.db.execute("UPDATE files SET classification = 'sensitive' WHERE id = ?", (s.fid,)),
        "project classified": lambda s: ok(s.client.patch(f"/api/projects/{s.p}", json={"classification": "sensitive"})),
        "attachment deleted": lambda s: ok(s.client.delete(f"/api/files/{s.a}")),
        "earlier message deleted": lambda s: ok(s.client.delete(f"/api/messages/{s.first['user_message_id']}")),
    }


@pytest.mark.parametrize("what", Meanwhile.ACTS)
def test_defect_what_changes_before_the_question_is_stored_is_not_sent(app_ctx: Any, monkeypatch: Any, what: str) -> None:
    client, ctx = app_ctx
    m = Meanwhile(client, ctx)
    got = heard(ctx, monkeypatch)
    before_it_is_stored(ctx, monkeypatch, lambda: Meanwhile.ACTS[what](m))
    r = ask(client, m.cid, QUESTION)
    assert r.status_code == 409 and "meanwhile" in r.text or "since it was searched" in r.text, r.text
    assert got == [] and QUESTION not in json.dumps(ok(client.get(f"/api/conversations/{m.cid}"))["messages"])
    monkeypatch.undo()
    if what != "project classified" and what != "document classified":  # the simulated provider may not get that any more
        assert ok(ask(client, m.cid, QUESTION))["status"] == "complete", "the same question once more"


@pytest.mark.parametrize("what", Meanwhile.ACTS)
def test_defect_what_changes_before_the_request_leaves_is_not_sent_to_anybody(app_ctx: Any, monkeypatch: Any, what: str) -> None:
    client, ctx = app_ctx
    m = Meanwhile(client, ctx)
    ctx.providers.upsert(ProviderConfig(id="second", kind="simulated", display_name="Second", locality="local", approved_classifications=["public", "private", "sensitive"], config={}))
    got, got_second = heard(ctx, monkeypatch), heard(ctx, monkeypatch, "second")
    before_it_leaves(ctx, monkeypatch, lambda: Meanwhile.ACTS[what](m))
    out = ok(ask(client, m.cid, QUESTION, fallbacks=["second"]))
    assert out["status"] == "error" and "Nothing was sent" in out["error"], out
    assert got == [] and got_second == [], "no other provider is asked either: the text may go to nobody"


@pytest.mark.parametrize("when", [before_it_is_stored, before_it_leaves])
def test_what_has_nothing_to_do_with_the_question_does_not_stop_it(app_ctx: Any, monkeypatch: Any, when: Callable[..., None]) -> None:
    """Positive control: another project, a new file, a document that was not found."""
    client, ctx = app_ctx
    m = Meanwhile(client, ctx)
    other = project(client, "Other")

    def act() -> None:
        ok(client.delete(f"/api/projects/{other}"))
        write(client, m.p, "new.md", "Something new.\n")
        os.utime(on_disk(ctx, m.p, "w.md"))

    got = heard(ctx, monkeypatch)
    when(ctx, monkeypatch, act)
    assert ok(ask(client, m.cid, QUESTION))["status"] == "complete" and len(got) == 1 and OLD in got[0]


def test_defect_a_waiting_job_with_a_deleted_document_is_not_given_to_a_worker(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    m = Meanwhile(client, ctx)
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="Pool", locality="worker_pool", approved_classifications=["public"], config={"default_model": "m"}))
    token, _ = ctx.broker.create_enrollment("pool")
    _, worker, _ = ctx.broker.register(token, name="w", models=[{"id": "m"}], capabilities={})
    w = ctx.broker.authenticate(worker)
    submit, given, tasks = ctx.broker.submit, [], []

    async def worker_comes(jid: str) -> None:
        await asyncio.to_thread(lambda: ok(client.delete(f"/api/files/{m.fid}")))
        given.append(await ctx.broker.claim(w, 0))
        if given[0] is not None:
            ctx.broker.complete(w, jid, given[0]["lease_id"], 0, ["x"], {})

    async def then(*a: Any, **kw: Any) -> str:
        jid = await submit(*a, **kw)
        tasks.append(asyncio.get_running_loop().create_task(worker_comes(jid)))  # begins when the question waits for its answer
        return str(jid)

    monkeypatch.setattr(ctx.broker, "submit", then)
    out = ok(ask(client, conversation(client, m.p, "pool", settings={"grounding": "assisted"}), QUESTION))
    assert given == [None] and out["status"] == "error" and "Nothing was sent" in out["error"], out


@pytest.mark.parametrize("what", ["document deleted", "file changed by hand", "attachment deleted"])
def test_defect_a_notebook_job_with_a_deleted_document_is_not_downloaded(app_ctx: Any, what: str) -> None:
    client, ctx = app_ctx
    m = Meanwhile(client, ctx)
    ctx.providers.upsert(ProviderConfig(id="nb", kind="batch_export", display_name="Notebook", locality="cloud", approved_classifications=["public"],
                                        config={"default_model": "m", "export_ttl_hours": 1}))
    ok(ask(client, m.cid, QUESTION, provider_id="nb", model="m"))
    [job] = [j["id"] for j in ok(client.get("/api/batch/jobs"))]
    assert client.get(f"/api/batch/jobs/{job}/file").status_code == 200, "nothing has changed yet"
    Meanwhile.ACTS[what](m)
    r = client.get(f"/api/batch/jobs/{job}/file")
    assert r.status_code == 409 and ("since this job was prepared" in r.text or "was deleted" in r.text)


def test_the_index_run_does_not_bring_back_what_changes_while_it_reads(world: Any, monkeypatch: Any) -> None:
    """A file that is changed right after it was read counts as changed, although the run stores it later."""
    client, ctx, p = world
    write(client, p, "docs/a.md", WAS + "x\n")
    real = ctx.retrieval._store

    def store(*a: Any, **kw: Any) -> Any:
        by_hand_with_the_same_size_and_time(client, ctx, p) if on_disk(ctx, p, "docs/a.md").read_text() == WAS else None
        return real(*a, **kw)

    on_disk(ctx, p, "docs/a.md").write_text(WAS)
    monkeypatch.setattr(ctx.retrieval, "_store", store)
    index(client, p)
    monkeypatch.undo()
    assert OLD not in texts(client, p, f"{OLD} valve")
    index(client, p)
    assert NEW in texts(client, p, f"{NEW} valve")


# --- at the same time ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("trial", range(3))
def test_defect_no_search_that_begins_after_a_change_finds_the_old_text(app_ctx: Any, trial: int) -> None:
    """One thread keeps the index up to date, one cleans it, two search; the others delete, replace, edit and move. As soon as a change is confirmed,
    its old text is on the list of what no search may return that begins from then on."""
    try:
        from airag.core.forget import scrub
    except ImportError:  # the version before had nothing like it
        def scrub(_: Any) -> Any:
            end.wait(0.05)

    client, ctx = app_ctx
    p = project(client)
    n = 8
    uploads = [upload(client, p, f"u{i}.md", f"valve Upload{i}old turns at {i} bar.\n") for i in range(2 * n)]
    for i in range(3 * n):
        write(client, p, f"w/{i}.md", f"valve Work{i}old turns at {i} bar.\n")
    index(client, p)
    gone: list[str] = []
    wrong: list[Any] = []
    end = threading.Event()

    def again(f: Any) -> Any:
        def run() -> None:
            try:
                while not end.is_set():
                    f()
            except Exception as e:
                wrong.append(repr(e))
        return run

    def look(mode: str) -> Any:
        def once() -> None:
            before = list(gone)
            found = texts(client, p, "valve old bar", mode, 50)
            wrong.extend((mode, w) for w in before if w in found)
        return once

    def changes(which: int) -> None:
        try:
            for i in range(n):
                if which == 0:
                    ok(client.delete(f"/api/files/{uploads[i]}"))
                    gone.append(f"Upload{i}old")
                elif which == 1:
                    new = upload(client, p, f"new{i}.md", f"valve Upload{i}new turns.\n")
                    ok(client.post(f"/api/projects/{p}/documents/replace", json={"old": uploads[n + i], "new": new}))
                    gone.append(f"Upload{n + i}old")
                elif which == 2:
                    write(client, p, f"w/{i}.md", f"valve Work{i}new turns.\n")
                    gone.append(f"Work{i}old")
                elif which == 3:
                    remove(client, p, f"w/{n + i}.md")
                    gone.append(f"Work{n + i}old")
                else:
                    ok(client.post(f"/api/projects/{p}/files/rename", json={"src": f"w/{2 * n + i}.md", "dst": f"moved/{i}.md"}))
                    gone.append(f'"w/{2 * n + i}.md"')
        except Exception as e:
            wrong.append(repr(e))

    others = [threading.Thread(target=again(f)) for f in (look("hybrid"), look("keyword"), lambda: client.post(f"/api/projects/{p}/index"), lambda: (scrub(ctx.db), end.wait(0.02)))]
    ours = [threading.Thread(target=changes, args=(i,)) for i in range(5)]
    for t in others + ours:
        t.start()
    for t in ours:
        t.join()
    end.set()
    for t in others:
        t.join()
    assert wrong == [] and len(gone) == 5 * n
    index(client, p)
    found = texts(client, p, "valve", "keyword", 50)
    assert not [w for w in gone if w in found]
    assert all(f"Upload{i}new" in found and f"Work{i}new" in found and f"moved/{i}.md" in found for i in range(n)), "nothing that stays was lost"
    assert ctx.db.one("PRAGMA integrity_check")[0] == "ok"
    ctx.db.execute("INSERT INTO chunks_fts(chunks_fts, rank) VALUES ('integrity-check', 1)")
