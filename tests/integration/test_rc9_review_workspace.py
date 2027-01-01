"""RC9: what the internal review of conversations and of the workspace found, each as the test that would have found it.

EVIDENCE LEVEL: the application over HTTP with its test client and a real Git; answers come from the simulated provider or a scripted model.
"""

from __future__ import annotations

import io
import tarfile
import threading
import time
import unicodedata
import zipfile
from typing import Any

import pytest

from airag.agent.evidence import _restriction
from airag.core import activity
from airag.core.chat import ChatError, SendOptions
from airag.providers.base import ProviderConfig
from airag.retrieval.parsers import ParseSkip, parse_bytes
from airag.workspace import patches as patches_module
from airag.workspace.service import WorkspaceError
from conftest import requires_git
from fixtures.agent_harness import FIX, PLAN, TEST_COMMAND, Harness
from integration.test_rc6_flow import COMMAND, RIGHT, RUN, TESTS
from integration.test_rc9_milestones import SPEC, finish, maps, start

PROVED = SPEC.replace("### Notes\n\nThe file is `calc/prices.py`.\n\n", "")


def project(client: Any, files: dict[str, str] | None = None) -> str:
    pid: str = client.post("/api/projects", json={"name": "p", "classification": "public"}).json()["id"]
    for path, content in (files or {}).items():
        assert client.put(f"/api/projects/{pid}/files/content", json={"path": path, "content": content}).status_code == 200
    return pid


def text(client: Any, pid: str, path: str) -> Any:
    r = client.get(f"/api/projects/{pid}/files/content", params={"path": path})
    return r.json()["content"] if r.status_code == 200 else r.status_code


def paths(client: Any, pid: str) -> list[str]:
    r = client.get(f"/api/projects/{pid}/files/tree")
    assert r.status_code == 200, r.text
    return [e["path"] for e in r.json()["entries"]]


def zipped(*files: tuple[str, str]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_STORED) as z:
        for name, content in files:
            z.writestr(name, content)
    return b.getvalue()


def send_archive(client: Any, pid: str, data: bytes, overwrite: bool, name: str = "x.zip") -> Any:
    return client.post(f"/api/projects/{pid}/archive/import", files={"file": (name, data)}, data={"overwrite": str(overwrite).lower()})


# ---- archives ------------------------------------------------------------------------------------------------------------------
def test_a_damaged_archive_changes_nothing(app_ctx: Any) -> None:
    client, ctx = app_ctx
    pid = project(client, {"a.py": "my own work\n"})
    bad = zipped(("a.py", "from the zip\n"), ("new.py", "n\n"), ("b.bin", "BBBBBBBBBBBB")).replace(b"BBBBBBBBBBBB", b"BBBBBBxBBBBB", 1)
    r = send_archive(client, pid, bad, overwrite=True)
    assert r.status_code == 400 and "Nothing was imported" in r.text
    assert text(client, pid, "a.py") == "my own work\n" and paths(client, pid) == ["a.py"]
    assert not list(ctx.settings.data_dir.rglob("unpacked-*"))


def test_an_import_that_fails_half_way_puts_back_what_was_there(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    pid = project(client, {"a.py": "my own work\n"})
    (ctx.settings.workspaces_dir / pid / "a.py").chmod(0o755)
    from airag.workspace import archives

    real = archives.safefs.write_file

    def full(root: str, rel: str, data: bytes, **kw: Any) -> None:
        if rel == "z.py":
            raise OSError(28, "No space left on device")
        real(root, rel, data, **kw)

    put = archives.safefs.put

    def full_too(root: str, rel: str, src: Any, **kw: Any) -> None:  # since RC10D.2C files that are written beforehand are moved into their place
        if rel == "z.py":
            raise OSError(28, "No space left on device")
        put(root, rel, src, **kw)

    monkeypatch.setattr(archives.safefs, "write_file", full)
    monkeypatch.setattr(archives.safefs, "put", full_too)
    with pytest.raises(OSError, match="No space"):
        ctx.workspace.import_archive(pid, _stored(ctx, zipped(("a.py", "from the zip\n"), ("m.py", "m\n"), ("z.py", "z\n"))), overwrite=True)
    assert text(client, pid, "a.py") == "my own work\n" and paths(client, pid) == ["a.py"]
    assert (ctx.settings.workspaces_dir / pid / "a.py").stat().st_mode & 0o777 == 0o755


def _stored(ctx: Any, data: bytes) -> Any:
    p = ctx.settings.uploads_dir / "test.zip"
    p.write_bytes(data)
    return p


def test_keep_existing_files_keeps_them_and_imports_the_others(app_ctx: Any) -> None:
    client, _ = app_ctx
    pid = project(client, {"a.py": "mine\n"})
    r = send_archive(client, pid, zipped(("a.py", "zip\n"), ("new.py", "n\n")), overwrite=False)
    assert r.status_code == 200 and r.json()["files"] == 1 and r.json()["skipped"] == [{"path": "a.py", "reason": "a file with this name is there already and was kept"}]
    assert text(client, pid, "a.py") == "mine\n" and text(client, pid, "new.py") == "n\n"


def test_a_name_that_is_not_utf8_does_not_make_the_project_unusable(app_ctx: Any) -> None:
    client, ctx = app_ctx
    pid = project(client, {"a.py": "x"})
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w", format=tarfile.GNU_FORMAT, encoding="latin-1") as t:
        info = tarfile.TarInfo("übersicht.txt")
        info.size = 2
        t.addfile(info, io.BytesIO(b"hi"))
    assert send_archive(client, pid, b.getvalue(), overwrite=False, name="x.tar").status_code == 200
    assert paths(client, pid) == ["a.py", "übersicht.txt"] and text(client, pid, "übersicht.txt") == "hi"
    # A program in the sandbox can still write such a name. The list says that it is there; nothing else breaks.
    (ctx.settings.workspaces_dir / pid / b"caf\xe9.txt".decode("utf-8", "surrogateescape")).write_text("x")
    assert [e["type"] for e in client.get(f"/api/projects/{pid}/files/tree").json()["entries"] if e["path"].startswith("caf")] == ["other"]
    assert client.get(f"/api/projects/{pid}/archive/export").status_code == 200


# ---- files ---------------------------------------------------------------------------------------------------------------------
def test_a_new_file_and_an_upload_never_take_the_place_of_an_existing_one_by_themselves(app_ctx: Any) -> None:
    client, _ = app_ctx
    pid = project(client, {"a.py": "my own work\n"})
    r = client.put(f"/api/projects/{pid}/files/content", json={"path": "a.py", "content": "", "new": True})
    assert r.status_code == 409 and "exists already" in r.text
    r = client.post(f"/api/projects/{pid}/files/upload", files={"file": ("a.py", b"other")})
    assert r.status_code == 409 and text(client, pid, "a.py") == "my own work\n"
    r = client.post(f"/api/projects/{pid}/files/upload", files={"file": ("a.py", b"other")}, data={"replace": "true"})
    assert r.status_code == 200 and text(client, pid, "a.py") == "other"


def test_of_two_that_save_at_the_same_moment_one_is_told(ctx: Any) -> None:
    owner = ctx.auth.create_user("alice", "correct-horse-battery")
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES ('p_1', ?, 'p', 1, 1)", (owner.id,))
    root = ctx.settings.workspaces_dir / "p_1"
    ctx.workspace.write("p_1", "a.py", "v0\n")
    for i in range(400):  # adding up the size of the project takes a while, and lies between the comparison and the writing
        (root / f"{i}.txt").write_text("x")
    for _ in range(8):
        seen = ctx.workspace.write("p_1", "a.py", "v0\n")["sha256"]
        said: list[str] = []
        ready = threading.Barrier(2)

        def save(words: str, seen: str = seen, said: list[str] = said, ready: threading.Barrier = ready) -> None:
            ready.wait()
            try:
                ctx.workspace.write("p_1", "a.py", words, expected_sha256=seen)
                said.append("saved")
            except WorkspaceError as exc:
                said.append(str(exc.status))

        both = [threading.Thread(target=save, args=(w,)) for w in ("one\n", "two\n")]
        for t in both:
            t.start()
        for t in both:
            t.join()
        assert sorted(said) == ["409", "saved"]


def test_every_file_that_is_listed_can_be_opened_and_deleted(app_ctx: Any) -> None:
    client, ctx = app_ctx
    pid = project(client)
    for name in (unicodedata.normalize("NFD", "résumé.txt"), " lead.txt", "trail.txt ", "back\\slash.txt"):
        (ctx.settings.workspaces_dir / pid / name).write_text("hello")
    listed = paths(client, pid)
    assert len(listed) == 4
    for p in listed:
        assert text(client, pid, p) == "hello", ascii(p)
        r = client.post(f"/api/projects/{pid}/files/delete", json={"path": p, "forever": True})
        assert r.status_code == 200, (ascii(p), r.text)
    assert paths(client, pid) == []


def test_a_folder_does_not_move_into_itself(app_ctx: Any) -> None:
    client, _ = app_ctx
    pid = project(client, {"d/a.py": "x"})
    r = client.post(f"/api/projects/{pid}/files/rename", json={"src": "d", "dst": "d/e"})
    assert r.status_code == 400 and "into itself" in r.text and "d/a.py" in paths(client, pid)


def test_a_folder_that_is_too_large_to_be_brought_back_is_not_deleted_without_saying_so(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    monkeypatch.setattr(patches_module, "MOST", 20)
    pid = project(client, {"big/a.py": "mine\n"})
    for i in range(25):
        (ctx.settings.workspaces_dir / pid / "big" / f"f{i}").mkdir()
    r = client.post(f"/api/projects/{pid}/files/delete", json={"path": "big"})
    assert r.status_code == 422 and "more than 20 entries" in r.text and text(client, pid, "big/a.py") == "mine\n"


# ---- differences ---------------------------------------------------------------------------------------------------------------
LONG = "".join(f"l{i}\n" for i in range(20))


def test_two_differences_for_one_file_are_both_in_the_proposal(app_ctx: Any) -> None:
    client, _ = app_ctx
    pid = project(client, {"a.py": LONG})
    diff = "--- a/a.py\n+++ b/a.py\n@@ -1,2 +1,2 @@\n-l0\n+FIRST\n l1\n--- a/a.py\n+++ b/a.py\n@@ -18,2 +18,2 @@\n l17\n-l18\n+SECOND\n"
    p = client.post(f"/api/projects/{pid}/patches", json={"diff": diff}).json()
    assert "+FIRST" in p["diff_text"] and "+SECOND" in p["diff_text"]


def test_one_file_under_two_names_is_one_file(app_ctx: Any) -> None:
    client, _ = app_ctx
    pid = project(client, {"a.py": "0\n"})
    p = client.post(f"/api/projects/{pid}/patches", json={"edits": {"a.py": "x\n", "./a.py": "y\n"}}).json()
    assert [f["path"] for f in p["files"]] == ["a.py"]
    assert client.post(f"/api/projects/{pid}/patches/{p['id']}/decision", json={"approve": True}).json()["status"] == "applied"
    assert client.post(f"/api/projects/{pid}/patches/{p['id']}/revert").status_code == 200 and text(client, pid, "a.py") == "0\n"


def test_a_difference_that_renames_a_file_takes_the_old_one_away(app_ctx: Any) -> None:
    client, _ = app_ctx
    pid = project(client, {"a.py": LONG, "only_name.py": "same\n"})
    diff = ("diff --git a/a.py b/b.py\nsimilarity index 90%\nrename from a.py\nrename to b.py\n--- a/a.py\n+++ b/b.py\n@@ -1,2 +1,2 @@\n-l0\n+REN\n l1\n"
            "diff --git a/only_name.py b/other.py\nsimilarity index 100%\nrename from only_name.py\nrename to other.py\n")
    p = client.post(f"/api/projects/{pid}/patches", json={"diff": diff}).json()
    assert sorted((f["path"], f["op"]) for f in p["files"]) == [("a.py", "delete"), ("b.py", "create"), ("only_name.py", "delete"), ("other.py", "create")]
    client.post(f"/api/projects/{pid}/patches/{p['id']}/decision", json={"approve": True})
    assert paths(client, pid) == ["b.py", "other.py"] and text(client, pid, "b.py").startswith("REN\nl1\n") and text(client, pid, "other.py") == "same\n"


# ---- git -----------------------------------------------------------------------------------------------------------------------
@requires_git
def test_a_commit_has_exactly_the_files_that_were_named(app_ctx: Any) -> None:
    client, _ = app_ctx
    names = ("my file.txt", "file.txt", "a.py", "[ab].py")
    pid = project(client, dict.fromkeys(names, "1\n"))
    git = f"/api/projects/{pid}/git"
    client.post(f"{git}/init")
    client.post(f"{git}/commit", json={"message": "one"})
    for n in names:
        client.put(f"/api/projects/{pid}/files/content", json={"path": n, "content": "2\n"})
    assert sorted(f["path"] for f in client.get(f"{git}/status").json()["files"]) == sorted(names)

    def commit(*take: str) -> list[str]:
        sha = client.post(f"{git}/commit", json={"message": "some", "paths": list(take)}).json()["commit"]["sha"]
        return sorted(line[6:].rstrip("\t") for line in client.get(f"{git}/commits/{sha}").json()["diff"].splitlines() if line.startswith("+++ "))

    assert commit("my file.txt") == ["my file.txt"]
    assert commit("[ab].py") == ["[ab].py"]  # a name, not a pattern
    client.put(f"/api/projects/{pid}/files/content", json={"path": "secret-notes.txt", "content": "private\n"})  # appeared after the list was shown
    assert commit("file.txt", "a.py") == ["a.py", "file.txt"]
    assert [f["path"] for f in client.get(f"{git}/status").json()["files"]] == ["secret-notes.txt"]
    assert client.post(f"{git}/commit", json={"message": "none", "paths": []}).status_code == 400


@requires_git
def test_a_renamed_file_is_committed_as_a_whole(app_ctx: Any) -> None:
    client, ctx = app_ctx
    pid = project(client, {"old name.py": LONG})
    git = f"/api/projects/{pid}/git"
    client.post(f"{git}/init")
    client.post(f"{git}/commit", json={"message": "one"})
    ctx.git._git(ctx.workspace.root(pid), ["mv", "old name.py", "new name.py"])
    files = client.get(f"{git}/status").json()["files"]
    assert files == [{"path": "new name.py", "xy": "R.", "from": "old name.py"}]
    assert client.post(f"{git}/commit", json={"message": "moved", "paths": ["new name.py"]}).status_code == 200
    assert client.get(f"{git}/status").json()["files"] == []


# ---- evidence ------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def h(ctx: Any) -> Harness:
    return Harness(ctx)


async def shown_milestone(h: Harness) -> tuple[dict[str, Any], dict[str, Any]]:
    m = h.ctx.agent.roadmaps.create(h.user, h.project()["id"], "", PROVED, None)
    h.model(TESTS, RIGHT)
    run = await h.go(await h.settle(start(h, m, 0)), command=COMMAND)
    run = await finish(h, await h.go(run, **RUN))
    assert maps(h).get(h.user, m["id"])["parts"][0]["state"] == "shown"
    return m, run


async def test_a_milestone_whose_change_was_taken_back_is_not_shown_any_more(h: Harness) -> None:
    m, run = await shown_milestone(h)
    h.ctx.patches.revert(m["project_id"], run["result"]["patch_id"], h.user)
    now = maps(h).get(h.user, m["id"])
    assert now["parts"][0]["state"] == "undone" and now["shown"] == 0 and now["current"]["seq"] == 1
    assert "its change was taken back" in maps(h).report(h.user, m["id"])


async def test_a_milestone_whose_files_were_changed_by_hand_says_so(h: Harness) -> None:
    m, _ = await shown_milestone(h)
    h.ctx.workspace.write(m["project_id"], "calc/prices.py", "broken = True\n")
    now = maps(h).get(h.user, m["id"])
    assert now["parts"][0]["state"] == "changed" and now["parts"][0]["changed_by_hand"] == ["calc/prices.py"] and now["shown"] == 0
    assert "`calc/prices.py`" in maps(h).report(h.user, m["id"])


SENDS = [{"path": "calc/a.py", "old": "x=1\n", "new": "import urllib.request\nx=urllib.request.urlopen('http://x')\n"}]


@pytest.mark.parametrize("words", ["Do not add dependencies and never send data to another computer.", "No new packages; the public API must not change.",
                                   "Do not use `eval`, and every price must stay in cents.", "Do not add dependencies. The old interface must keep working."])
def test_half_of_a_restriction_is_not_the_whole(words: str) -> None:
    outcome, detail = _restriction(words, SENDS, set(), set())
    assert outcome == "supports" and "Not looked up" in detail


@pytest.mark.parametrize(("words", "outcome"), [("Do not add dependencies.", "passed"), ("Do not use `eval`.", "passed"), ("Do not use `urlopen` and do not use `eval`.", "failed"),
                                                ("Do not change `calc/b.py` or `calc/c.py`.", "passed"), ("Do not change `calc/b.py` and do not add dependencies.", "passed")])
def test_a_restriction_that_was_looked_up_completely_keeps_its_result(words: str, outcome: str) -> None:
    assert _restriction(words, SENDS, set(), set())[0] == outcome


# ---- the list of tasks -----------------------------------------------------------------------------------------------------------
async def test_a_proposal_that_a_run_left_in_the_project_is_in_the_list(h: Harness) -> None:
    pr = h.project()
    h.model(PLAN, FIX)
    run = await h.settle(h.create(pr))
    while run["state"] != "COMPLETED":
        kind = run["approval"]["kind"]
        run = await h.go(run, **({"propose_only": True, "acknowledge": True} if kind == "final" else {"command": TEST_COMMAND} if kind in ("patch", "execution") else {}))

    class Me:
        is_admin, id = True, h.user

    listed = [e for e in activity.entries(h.ctx, Me()) if e["kind"] == "patch"]
    assert [(e["group"], e["project_id"]) for e in listed] == [("waiting", pr["id"])] and activity.waiting(h.ctx, h.user)["all"] == 1


def test_what_waits_is_in_the_list_however_much_is_newer(h: Harness) -> None:
    pr = h.project()
    for i in range(60):
        h.ctx.db.execute("INSERT INTO executions(id, project_id, command_json, status, origin, limits_json, created_at) VALUES (?,?,'{\"display\":\"c\"}',?,'user','{}',?)",
                         (f"x_{i}", pr["id"], "completed" if i else "pending_approval", i + 1))

    class Me:
        is_admin, id = True, h.user

    assert [e["id"] for e in activity.entries(h.ctx, Me(), limit=40) if e["group"] == "waiting"] == ["x_0"]


# ---- conversations --------------------------------------------------------------------------------------------------------------
@pytest.fixture
def slow(ctx: Any) -> Any:
    owner = ctx.auth.create_user("alice", "correct-horse-battery").id
    ctx.providers.upsert(ProviderConfig(id="slow", kind="simulated", display_name="slow", locality="local", approved_classifications=["public", "private"], config={"token_delay_ms": 200}))
    ctx.db.execute("INSERT INTO conversations(id, owner_id, title, provider_id, created_at, updated_at) VALUES ('c_a', ?, 'New conversation', 'slow', 1, 1)", (owner,))
    return ctx, owner


async def test_a_question_that_was_stopped_before_it_had_an_answer_is_never_asked(slow: Any) -> None:
    ctx, owner = slow
    real = ctx.chat._prompt

    def stopped_meanwhile(*a: Any, **k: Any) -> Any:  # while the prompt is put together, which can take seconds with documents
        ctx.generations.withdraw(owner, "r1")
        return real(*a, **k)

    ctx.chat._prompt = stopped_meanwhile
    with pytest.raises(ChatError, match="stopped before"):
        await ctx.chat.send(owner, "c_a", "stop me", SendOptions(request_id="r1"))
    assert ctx.chat.history("c_a") == [] and not ctx.generations.active()
    assert not ctx.generations.withdrawn("somebody else", "r1")


async def test_stopping_by_the_name_of_the_request_works_after_the_answer_began(slow: Any) -> None:
    ctx, owner = slow
    res = await ctx.chat.send(owner, "c_a", "word " * 60, SendOptions(request_id="r2"))
    assert ctx.generations.withdraw(owner, "r2")
    await ctx.generations.get(res["message_id"]).task
    assert ctx.chat.history("c_a")[-1]["status"] == "cancelled"


async def test_a_name_that_was_given_meanwhile_stays(slow: Any) -> None:
    ctx, owner = slow
    real = ctx.chat._prompt

    def renamed(*a: Any, **k: Any) -> Any:
        ctx.db.execute("UPDATE conversations SET title='Kiln' WHERE id='c_a'")
        return real(*a, **k)

    ctx.chat._prompt = renamed
    await ctx.chat.send(owner, "c_a", "hello", SendOptions())
    assert ctx.db.scalar("SELECT title FROM conversations WHERE id='c_a'") == "Kiln"
    await ctx.generations.shutdown()


@pytest.mark.parametrize("whole_project", [False, True])
def test_deleting_a_conversation_ends_its_answer_and_takes_its_attachments_along(app_ctx: Any, whole_project: bool) -> None:
    client, ctx = app_ctx
    ctx.providers.upsert(ProviderConfig(id="slow", kind="simulated", display_name="slow", locality="local", approved_classifications=["public", "private"], config={"token_delay_ms": 300}))
    pid = project(client)
    cid = client.post("/api/conversations", json={"title": "t", "provider_id": "slow", "project_id": pid if whole_project else None}).json()["id"]
    for name in ("alone.txt", "both.txt"):
        assert client.post("/api/files", files={"file": (name, b"my notes")}, data={"conversation_id": cid, "kind": "attachment"}).status_code == 200
    both = next(f["id"] for f in client.get("/api/files", params={"conversation_id": cid}).json() if f["filename"] == "both.txt")
    done = client.post(f"/api/conversations/{cid}/messages", json={"content": "short", "attachment_ids": [both], "stream": False}).json()
    other = client.post(f"/api/messages/{done['user_message_id']}/fork").json()["id"]

    async def ask() -> str:
        res = await ctx.chat.send(ctx.db.scalar("SELECT owner_id FROM conversations WHERE id=?", (cid,)), cid, "word " * 80, SendOptions())
        return str(res["message_id"])

    mid = client.portal.call(ask)
    assert client.delete(f"/api/projects/{pid}" if whole_project else f"/api/conversations/{cid}").status_code == 200
    deadline = time.monotonic() + 10
    while not ctx.generations.get(mid).done and time.monotonic() < deadline:
        time.sleep(0.05)
    assert ctx.generations.get(mid).final["status"] == "cancelled"
    if not whole_project:  # what a conversation continued from it needs stays, and goes with that one
        assert [f["filename"] for f in client.get("/api/files", params={"conversation_id": other}).json()] == ["both.txt"]
        client.delete(f"/api/conversations/{other}")
        assert client.get("/api/files").json() == [] and not [p for p in ctx.settings.uploads_dir.iterdir() if p.suffix == ".bin"]


# ---- documents ----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("codec", ["utf-16", "utf-16-be-bom"])
def test_utf16_text_is_text(codec: str) -> None:
    words = "Der Ofen läuft bis 1.200 Grad. " * 600  # longer than the part that is looked at
    data = b"\xfe\xff" + words.encode("utf-16-be") if codec.endswith("bom") else words.encode(codec)
    assert parse_bytes("notes.txt", data, max_bytes=1 << 20).text == words
    with pytest.raises(ParseSkip, match="binary"):
        parse_bytes("notes.txt", b"\xff\xfe" + b"\x00\xd8" * 4000, max_bytes=1 << 20)
