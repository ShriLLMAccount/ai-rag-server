"""RC10D.3A: accounts from the command line, what belongs to them, and who may push with the credential of the server.

Git: a repository made here; what would be sent is caught before git is started, and nothing asks a real host."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from airag.auth.service import AuthError
from airag.db import now
from airag.gitops.service import GitError, GitService
from conftest import login, requires_git
from integration.test_rc7_data_safety import airag
from rc10d2b_tools import db, world
from rc10d3a_tools import NEW, OTHER, browser

Both = tuple[TestClient, Any]
TOKEN = "synthetic-push-credential"


@pytest.fixture
def two(app_ctx: Both) -> tuple[TestClient, TestClient, Any]:
    client, ctx = app_ctx
    ctx.auth.create_user("bob", OTHER)
    bob = browser(client)
    login(bob, "bob", OTHER)
    return client, bob, ctx


def say(data: Path, *args: str, stdin: str = "", code: int = 0) -> str:
    r = airag(data, *args, stdin=stdin)
    assert r.returncode == code, r.stdout + r.stderr
    return r.stdout + r.stderr


# -- the credential for pushing -----------------------------------------------------------------------------------------------------------------
@pytest.fixture
def pushes(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    """What git would have been started with to push. The address of the remote counts as checked, so that no name is looked up."""
    sent: list[dict[str, str]] = []
    real = GitService._git

    def git(self: Any, root: Any, args: list[str], **kw: Any) -> str:
        if args[:1] == ["push"]:
            sent.append(kw.get("extra_env") or {})
            return ""
        return real(self, root, args, **kw)

    monkeypatch.setattr(GitService, "_git", git)
    monkeypatch.setattr(GitService, "remote_pin", lambda self, url: [])
    monkeypatch.setenv("AIRAG_GITHUB_TOKEN", TOKEN)
    return sent


def repository(client: TestClient, ctx: Any) -> str:
    pid = client.post("/api/projects", json={"name": "r"}).json()["id"]
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "one\n"})
    assert client.post(f"/api/projects/{pid}/git/init").status_code == 200
    assert client.post(f"/api/projects/{pid}/git/commit", json={"message": "init"}).status_code == 200
    with open(Path(ctx.workspace.root(pid)) / ".git" / "config", "a") as fh:
        fh.write('[remote "origin"]\n\turl = https://github.com/example/synthetic.git\n')
    return pid


def push(client: TestClient, pid: str) -> Any:
    return client.post(f"/api/projects/{pid}/git/push", json={"branch": "feature", "confirm": True})


@requires_git
def test_defect_an_ordinary_account_does_not_push_with_the_credential_of_the_owner(two: Any, pushes: list[dict[str, str]]) -> None:
    alice, bob, ctx = two
    mine, his = repository(alice, ctx), repository(bob, ctx)
    r = push(bob, his)
    assert r.status_code == 403 and "belongs to its owner" in r.json()["detail"] and pushes == [], r.text
    assert TOKEN not in r.text and bob.post(f"/api/projects/{his}/git/commit", json={"message": "x"}).status_code in (200, 400), "committing needs no credential"
    assert push(alice, mine).status_code == 200 and [p["AIRAG_PUSH_TOKEN"] for p in pushes] == [TOKEN]
    assert push(bob, mine).status_code == 404


@requires_git
def test_it_can_be_allowed_and_taken_back(two: Any, pushes: list[dict[str, str]]) -> None:
    _, bob, ctx = two
    pid = repository(bob, ctx)
    assert bob.get("/api/auth/me").json()["user"]["may_push"] is False
    ctx.auth.set_push("bob", True)
    assert bob.get("/api/auth/me").json()["user"]["may_push"] is True and push(bob, pid).status_code == 200 and len(pushes) == 1
    ctx.auth.set_push("bob", False)
    assert push(bob, pid).status_code == 403 and len(pushes) == 1


@requires_git
@pytest.mark.parametrize("withdrawn", ["the permission", "the rights of an administrator", "the account"])
def test_a_permission_that_is_withdrawn_while_a_push_is_prepared_counts(two: Any, pushes: list[dict[str, str]], monkeypatch: pytest.MonkeyPatch, withdrawn: str) -> None:
    _, bob, ctx = two
    pid = repository(bob, ctx)
    if withdrawn == "the rights of an administrator":
        ctx.auth.set_admin("bob", True)
    else:
        ctx.auth.set_push("bob", True)
    change = {"the permission": lambda: ctx.auth.set_push("bob", False), "the rights of an administrator": lambda: ctx.auth.set_admin("bob", False),
              "the account": lambda: ctx.auth.set_disabled("bob", True)}[withdrawn]
    monkeypatch.setattr(GitService, "remote_pin", lambda self, url: (change(), [])[1])
    assert push(bob, pid).status_code == 403 and pushes == []
    assert not list(Path(ctx.git._home).glob("airag-askpass-*")), "the helper with the credential is gone"


@requires_git
def test_who_asks_the_service_without_a_permission_gets_none(two: Any, pushes: list[dict[str, str]]) -> None:
    alice, _, ctx = two
    pid = repository(alice, ctx)
    with pytest.raises(GitError, match="may not use it"):
        ctx.git.push(pid, "feature", confirm=True)
    assert pushes == []


# -- rights that end what was begun with them ------------------------------------------------------------------------------------------------------
def test_defect_an_evaluation_ends_with_the_rights_of_who_started_it(two: Any) -> None:
    """It asks providers, possibly for money, and only administrators may start one."""
    import asyncio

    _, _, ctx = two
    uid = ctx.auth.create_user("carol", OTHER, is_admin=True).id
    for i, owner in enumerate((uid, ctx.db.scalar("SELECT id FROM users WHERE username='alice'"))):
        ctx.db.execute("INSERT INTO evaluations(id, owner_id, kind, title, evidence, dataset_json, config_json, environment_json, status, created_at, holder, alive_until)"
                       " VALUES (?,?,'quality','t','','{}','{}','{}','running',?,'another process',?)", (f"ev_{i}", owner, now(), now() + 600))
    asyncio.run(ctx.end_work_of_disabled())
    assert [r[0] for r in ctx.db.query("SELECT stop_requested FROM evaluations ORDER BY id")] == [0, 0]
    ctx.db.execute("UPDATE users SET is_admin = 0 WHERE id = ?", (uid,))
    asyncio.run(ctx.end_work_of_disabled())
    assert [r[0] for r in ctx.db.query("SELECT stop_requested FROM evaluations ORDER BY id")] == [1, 0]


# -- the last administrator ----------------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def home(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    world(data)
    say(data, "user", "create", "bob", "--password-stdin", stdin=OTHER + "\n")
    return data


def test_defect_the_last_administrator_who_can_sign_in_is_not_lost_by_mistake(home: Path) -> None:
    assert "only administrator who can sign in" in say(home, "user", "disable", "alice", code=1)
    say(home, "user", "grant-admin", "bob")
    db(home, "UPDATE users SET password_hash = 'held$' || password_hash WHERE username = 'bob'")
    assert "only administrator" in say(home, "user", "revoke-admin", "alice", code=1), "one who waits cannot sign in"
    say(home, "user", "confirm", "bob")
    say(home, "user", "revoke-admin", "alice")
    assert "only administrator" in say(home, "user", "disable", "bob", code=1)
    say(home, "user", "disable", "bob", "--force")
    say(home, "user", "create", "--admin", "owner", "--password-stdin", stdin=NEW + "\n")
    assert [r[0] for r in db(home, "SELECT username FROM users WHERE is_admin = 1 AND disabled = 0")] == ["owner"]


def test_two_administrators_cannot_take_each_other_away_at_the_same_moment(two: Any) -> None:
    _, _, ctx = two
    ctx.auth.set_admin("bob", True)
    start, failed = threading.Barrier(2), []

    def take(name: str) -> None:
        start.wait()
        try:
            ctx.auth.set_admin(name, False)
        except AuthError:
            failed.append(name)

    threads = [threading.Thread(target=take, args=(n,)) for n in ("alice", "bob")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(failed) == 1 and ctx.db.scalar("SELECT COUNT(*) FROM users WHERE is_admin = 1") == 1


# -- removing ------------------------------------------------------------------------------------------------------------------------------------------------
def rows(data: Path) -> dict[str, int]:
    tables = [r[0] for r in db(data, "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    return {t: db(data, f"SELECT COUNT(*) FROM {t}")[0][0] for t in tables if t not in ("users", "audit_log", "settings", "sessions")}  # noqa: S608


def test_removing_an_account_destroys_nothing(home: Path) -> None:
    say(home, "user", "grant-admin", "bob")
    before, files = rows(home), sorted(p for p in (home / "workspaces").rglob("*"))
    assert "is not disabled" in say(home, "user", "remove", "alice", "--yes", code=1)
    say(home, "user", "disable", "alice")
    said = say(home, "user", "remove", "alice", "--yes", code=1)
    assert "owns 1 conversations, 1 files, 1 projects" in said and "--transfer-to" in said
    assert "nothing was changed" in say(home, "user", "remove", "alice", "--transfer-to", "bob", code=3)
    assert "not disabled" in say(home, "user", "remove", "alice", "--transfer-to", "alice", "--yes", code=1)
    assert "no such user" in say(home, "user", "remove", "alice", "--transfer-to", "nobody", "--yes", code=1)
    assert len(db(home, "SELECT 1 FROM users")) == 2
    alice = db(home, "SELECT id FROM users WHERE username = 'alice'")[0][0]
    say(home, "user", "remove", "alice", "--transfer-to", "bob", "--yes")
    bob = db(home, "SELECT id FROM users")[0][0]
    assert rows(home) == before and sorted(p for p in (home / "workspaces").rglob("*")) == files
    for t in ("projects", "conversations", "files"):
        assert db(home, f"SELECT DISTINCT owner_id FROM {t}") == [(bob,)]  # noqa: S608
    entry = json.loads(db(home, "SELECT details_json FROM audit_log WHERE action = 'user_removed'")[0][0])
    assert entry["username"] == "alice" and entry["transferred_to"] == bob and entry["transferred"]["projects"] == 1
    assert db(home, ("SELECT COUNT(*) FROM audit_log WHERE target_id = ?", (alice,)))[0][0] >= 2, "what was said about the account before stays"


def test_every_table_that_belongs_to_an_account_is_transferred(two: Any) -> None:
    """Asked of the database, so a table that is added later fails nowhere and is not forgotten."""
    from airag.auth.service import owning_tables

    _, _, ctx = two
    tables = owning_tables(ctx.db.conn)
    cascades = {t for (t,) in ctx.db.conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                if any(r["table"] == "users" and r["on_delete"] == "CASCADE" for r in ctx.db.conn.execute(f"PRAGMA foreign_key_list({t})"))}
    assert cascades - {"sessions"} == set(tables) and len(tables) >= 12


def test_an_account_whose_work_goes_on_is_not_removed(two: Any) -> None:
    _, bob, ctx = two
    uid = ctx.db.scalar("SELECT id FROM users WHERE username='bob'")
    cid = bob.post("/api/conversations", json={"title": "x"}).json()["id"]
    ctx.db.execute("INSERT INTO messages(id, conversation_id, role, status, created_at, updated_at) VALUES ('m1',?,'assistant','streaming',1,1)", (cid,))
    ctx.auth.set_disabled("bob", True)
    with pytest.raises(AuthError, match="has not ended"):
        ctx.auth.remove("bob", transfer_to="alice")
    ctx.db.execute("UPDATE messages SET status = 'interrupted'")
    assert ctx.auth.remove("bob", transfer_to="alice") == {"conversations": 1}
    assert ctx.db.scalar("SELECT COUNT(*) FROM users WHERE id = ?", (uid,)) == 0


def test_a_removal_that_is_interrupted_leaves_everything_as_it_was(two: Any) -> None:
    _, bob, ctx = two
    bob.post("/api/projects", json={"name": "of bob"})
    ctx.auth.set_disabled("bob", True)
    ctx.db.execute("CREATE TRIGGER broken BEFORE INSERT ON audit_log WHEN NEW.action = 'user_removed' BEGIN SELECT RAISE(ABORT, 'no'); END")
    with pytest.raises(Exception, match="no"):
        ctx.auth.remove("bob", transfer_to="alice")
    assert ctx.db.scalar("SELECT u.username FROM projects p JOIN users u ON u.id = p.owner_id WHERE p.name = 'of bob'") == "bob"


# -- what else the command line does ---------------------------------------------------------------------------------------------------------------------
def test_defect_what_the_command_line_changes_is_in_the_audit_log(home: Path) -> None:
    for args in (("disable", "bob"), ("enable", "bob"), ("grant-admin", "bob"), ("revoke-admin", "bob"), ("allow-push", "bob"), ("deny-push", "bob"), ("end-sessions", "bob"), ("disable", "bob"),
                 ("remove", "bob", "--yes")):
        say(home, "user", *args)
    assert [r[0] for r in db(home, "SELECT action FROM audit_log WHERE actor = 'cli' ORDER BY id")][-10:] == [
        "user_created", "user_disabled", "user_enabled", "admin_granted", "admin_revoked", "git_push_granted", "git_push_revoked", "sessions_ended", "user_disabled", "user_removed"]


def test_sessions_are_listed_and_ended_one_by_one_or_all(two: Any) -> None:
    alice, bob, ctx = two
    second = browser(alice)
    login(second, "bob", OTHER)
    ids = [s["id"] for s in ctx.auth.sessions("bob")]
    assert len(ids) == 2 and bob.cookies.get(ctx.settings.cookie_name) not in str(ctx.auth.sessions("bob"))
    assert ctx.auth.end_sessions("bob", session=ids[0]) == 1 and sorted(x.get("/api/auth/me").status_code for x in (bob, second)) == [200, 401]
    with pytest.raises(AuthError):
        ctx.auth.end_sessions("bob", session="%")
    assert ctx.auth.end_sessions("bob", session="0" * 12) == 0 and ctx.auth.end_sessions("alice") == 1
    login(alice, "alice")
    assert ctx.auth.end_sessions(None) == 2 and [x.get("/api/auth/me").status_code for x in (alice, bob, second)] == [401] * 3


def test_the_same_name_twice_at_the_same_moment_is_one_account(two: Any) -> None:
    _, _, ctx = two
    start, said = threading.Barrier(3), []

    def make() -> None:
        start.wait()
        try:
            ctx.auth.create_user("Dave", OTHER)
        except AuthError as exc:
            said.append(str(exc))

    threads = [threading.Thread(target=make) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert said == ["username already exists"] * 2 and ctx.db.scalar("SELECT COUNT(*) FROM users WHERE username = 'dave'") == 1


def test_no_password_and_no_token_is_shown(home: Path) -> None:
    listed = say(home, "user", "list") + say(home, "user", "sessions", "alice")
    assert "scrypt" not in listed and "alice\tadmin=True\tdisabled=False" in listed and os.environ.get("AIRAG_GITHUB_TOKEN") is None
