"""RC10D.3A: signing in, staying signed in, and what is decided in between by somebody else.

A test with ``defect`` in its name fails on the commit before this batch. What happens "at the same moment" is not left to chance: the other change is made at the step that is meant."""

from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from airag.auth import service
from airag.auth.passwords import hash_password, verify_password
from airag.auth.ratelimit import SlidingWindowLimiter
from conftest import TEST_PASSWORD, login
from rc10d3a_tools import NEW, OTHER, ask_without_body, browser, sign_in, while_checking

Both = tuple[TestClient, Any]


@pytest.fixture
def bob(app_ctx: Both) -> str:
    return app_ctx[1].auth.create_user("bob", OTHER).id


# -- the account changes while somebody signs in ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("change", ["disabled", "another password", "removed"])
def test_defect_a_sign_in_that_was_overtaken_by_a_change_gets_no_session(app_ctx: Both, bob: str, monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    client, ctx = app_ctx
    other = hash_password(NEW)

    def meanwhile() -> None:
        ctx.db.execute({"disabled": "UPDATE users SET disabled = 1 WHERE id = ?", "removed": "DELETE FROM users WHERE id = ?",
                        "another password": "UPDATE users SET password_hash = ? WHERE id = ?"}[change], (other, bob) if change == "another password" else (bob,))
        ctx.db.execute("DELETE FROM sessions WHERE user_id = ?", (bob,))

    done = while_checking(monkeypatch, meanwhile)
    b = browser(client)
    r = b.post("/api/auth/login", json={"username": "bob", "password": OTHER})
    assert done == [1] and r.status_code == 401 and r.json()["detail"] == "invalid username or password", r.text
    assert ctx.db.scalar("SELECT COUNT(*) FROM sessions WHERE user_id = ?", (bob,)) == 0 and b.get("/api/projects").status_code == 401


def test_rights_that_were_taken_away_while_somebody_signs_in_are_gone(app_ctx: Both, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    ctx.auth.create_user("carol", OTHER, is_admin=True)
    while_checking(monkeypatch, lambda: ctx.db.execute("UPDATE users SET is_admin = 0 WHERE username = 'carol'"))
    c = browser(client)
    assert sign_in(c, "carol", OTHER).json()["user"]["is_admin"] is False and c.get("/api/admin/status").status_code == 403


def test_defect_an_own_change_of_the_password_does_not_replace_the_one_that_was_reset_meanwhile(app_ctx: Both, bob: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody knows bob's password and sits in his session. The administrator resets it, and the other one must not win by being in the middle of a change."""
    client, ctx = app_ctx
    b = browser(client)
    login(b, "bob", OTHER)
    reset = hash_password(NEW)

    def meanwhile() -> None:
        ctx.db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (reset, bob))
        ctx.db.execute("DELETE FROM sessions WHERE user_id = ?", (bob,))

    while_checking(monkeypatch, meanwhile)
    r = b.post("/api/auth/password", json={"current_password": OTHER, "new_password": "the-password-of-the-other-one"})
    assert r.status_code == 409 and "not changed here" in r.json()["detail"], r.text
    assert ctx.db.scalar("SELECT password_hash FROM users WHERE id = ?", (bob,)) == reset


def test_a_changed_password_ends_every_session_and_is_in_the_audit_log(app_ctx: Both, bob: str) -> None:
    client, ctx = app_ctx
    one, two = browser(client), browser(client)
    login(one, "bob", OTHER)
    login(two, "bob", OTHER)
    assert one.post("/api/auth/password", json={"current_password": "wrong-wrong-wrong", "new_password": NEW}).status_code == 403
    assert one.post("/api/auth/password", json={"current_password": OTHER, "new_password": "short"}).status_code == 400
    assert one.get("/api/auth/me").status_code == 200, "nothing has changed until here"
    assert one.post("/api/auth/password", json={"current_password": OTHER, "new_password": NEW}).status_code == 200
    assert [x.get("/api/auth/me").status_code for x in (one, two, client)] == [401, 401, 200]
    assert sign_in(browser(client), "bob", OTHER).status_code == 401 and sign_in(browser(client), "bob", NEW).status_code == 200
    assert ctx.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'password_changed' AND actor = ?", (bob,)) == 1


def test_defect_a_password_is_never_computed_while_others_wait_for_the_database(app_ctx: Both, bob: str, monkeypatch: pytest.MonkeyPatch) -> None:
    client, ctx = app_ctx
    within: list[bool] = []
    for name in ("hash_password", "verify_password"):
        real = getattr(service, name)
        monkeypatch.setattr(service, name, lambda *a, _real=real: (within.append(ctx.db.in_transaction), _real(*a))[1])
    b = browser(client)
    login(b, "bob", OTHER)
    ctx.auth.set_password("bob", NEW)
    login(b, "bob", NEW)
    assert b.post("/api/auth/password", json={"current_password": NEW, "new_password": OTHER}).status_code == 200
    ctx.auth.create_user("dave", OTHER)
    assert len(within) >= 6 and not any(within)


def test_a_sign_in_that_cannot_be_written_down_is_none(app_ctx: Both, bob: str) -> None:
    """The entry in the audit log and the session stand or fall together."""
    client, ctx = app_ctx
    ctx.db.execute("CREATE TRIGGER broken BEFORE INSERT ON audit_log WHEN NEW.action = 'login' BEGIN SELECT RAISE(ABORT, 'no'); END")
    b = TestClient(client.app, base_url="http://testserver", raise_server_exceptions=False)
    r = b.post("/api/auth/login", json={"username": "bob", "password": OTHER})
    assert r.status_code == 500 and not r.cookies and ctx.db.scalar("SELECT COUNT(*) FROM sessions WHERE user_id = ?", (bob,)) == 0


# -- sessions ---------------------------------------------------------------------------------------------------------------------------
def test_defect_a_new_sign_in_ends_the_session_that_this_browser_had(app_ctx: Both, bob: str) -> None:
    """A shared device: alice has left without signing out, and bob signs in. The cookie of alice is replaced, and what it opened must not stay open."""
    client, ctx = app_ctx
    before = client.cookies.get(ctx.settings.cookie_name)
    elsewhere = browser(client)
    login(elsewhere, "alice")
    sign_in(client, "bob", OTHER)
    old = browser(client)
    old.cookies.set(ctx.settings.cookie_name, before)
    assert old.get("/api/auth/me").status_code == 401 and elsewhere.get("/api/auth/me").status_code == 200


def test_defect_a_page_of_somebody_else_does_not_act_with_the_new_session(app_ctx: Both, bob: str) -> None:
    """A tab that alice has left open sends its request with the cookie of bob, who has signed in since. Even with a valid token it is not bob who asks."""
    client, ctx = app_ctx
    alice = client.get("/api/auth/me").json()["user"]["id"]
    sign_in(client, "bob", OTHER)
    for r in (client.post("/api/projects", json={"name": "of alice"}, headers={"X-AIRAG-User": alice}), client.get("/api/projects", headers={"X-AIRAG-User": alice})):
        assert r.status_code == 409 and r.json()["code"] == "other_user", r.text
    assert ctx.db.scalar("SELECT COUNT(*) FROM projects WHERE name = 'of alice'") == 0
    assert client.get("/api/projects", headers={"X-AIRAG-User": bob}).status_code == 200 and client.get("/api/projects").status_code == 200, "programs need not say it"


def test_an_old_token_is_named_as_the_reason_and_nothing_was_done(app_ctx: Both) -> None:
    client, ctx = app_ctx
    r = client.post("/api/projects", json={"name": "twice"}, headers={"X-CSRF-Token": "old"})
    assert r.status_code == 403 and r.json()["code"] == "csrf" and ctx.db.scalar("SELECT COUNT(*) FROM projects WHERE name='twice'") == 0


@pytest.mark.parametrize("days", [1, 30, 4000])
def test_defect_a_clock_that_was_set_back_does_not_make_a_session_last(app_ctx: Both, monkeypatch: pytest.MonkeyPatch, days: int) -> None:
    """A session of 12 hours, made when the clock was ahead, would be good for 12 hours and all the days that the clock went back."""
    client, ctx = app_ctx
    t = time.time()
    monkeypatch.setattr(service, "now", lambda: t - days * 86400)
    assert client.get("/api/auth/me").status_code == 401
    monkeypatch.setattr(service, "now", lambda: t)
    assert client.get("/api/auth/me").status_code == 401, "it has ended, and does not come back with the right time"
    assert sign_in(client).status_code == 200


def test_a_clock_that_is_put_right_by_a_little_ends_nothing(app_ctx: Both, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = app_ctx
    t = time.time()
    for s in (-120, 120):
        monkeypatch.setattr(service, "now", lambda s=s: t + s)
        assert client.get("/api/auth/me").status_code == 200


def test_the_clock_also_matters_when_sessions_are_cleaned_up(app_ctx: Both) -> None:
    _, ctx = app_ctx
    ctx.db.execute("UPDATE sessions SET created_at = ?, last_seen_at = ?, expires_at = ?", (time.time() + 9e5, time.time() + 9e5, time.time() + 9.4e5))
    assert ctx.auth.purge_expired() == 1


def test_signing_out_everywhere(app_ctx: Both, bob: str) -> None:
    client, ctx = app_ctx
    other = browser(client)
    login(other, "alice")
    b = browser(client)
    login(b, "bob", OTHER)
    assert client.post("/api/auth/logout-everywhere").json()["sessions"] == 2
    assert [x.get("/api/auth/me").status_code for x in (client, other, b)] == [401, 401, 200]


def test_an_administrator_who_is_none_any_more_is_none_with_the_next_request(app_ctx: Both) -> None:
    client, ctx = app_ctx
    ctx.auth.create_user("carol", OTHER, is_admin=True)
    c = browser(client)
    login(c, "carol", OTHER)
    assert c.get("/api/admin/status").status_code == 200
    ctx.db.execute("UPDATE users SET is_admin = 0 WHERE username = 'carol'")
    assert c.get("/api/admin/status").status_code == 403 and c.get("/api/auth/me").json()["user"]["is_admin"] is False
    ctx.db.execute("UPDATE users SET disabled = 1 WHERE username = 'carol'")
    assert c.get("/api/auth/me").status_code == 401


# -- attempts that fail ------------------------------------------------------------------------------------------------------------------
def test_defect_whoever_mistypes_a_password_does_not_lock_out_the_others_at_the_same_address(app_ctx: Both, bob: str) -> None:
    """Through an SSH tunnel everybody comes from 127.0.0.1."""
    client, ctx = app_ctx
    for _ in range(ctx.settings.login_max_failures + 1):
        r = sign_in(browser(client), "bob", "mistyped-mistyped")
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    assert sign_in(browser(client), "alice").status_code == 200, "alice was locked out by bob"
    assert sign_in(browser(client), "bob", OTHER).status_code == 429, "bob has to wait, also with the right one"


def test_one_password_cannot_be_tried_on_many_names(app_ctx: Both, bob: str) -> None:
    client, ctx = app_ctx
    codes = [sign_in(browser(client), f"u{i}", "one-password-for-all").status_code for i in range(ctx.settings.login_max_failures + 2)]
    assert codes == [401] * ctx.settings.login_max_failures + [429] * 2 and sign_in(browser(client), "bob", OTHER).status_code == 429


def test_an_account_of_ones_own_does_not_help_to_try_the_names_of_others(app_ctx: Both, bob: str) -> None:
    client, ctx = app_ctx
    codes = []
    for i in range(ctx.settings.login_max_failures + 1):
        codes.append(sign_in(browser(client), f"u{i}", "one-password-for-all").status_code)
        sign_in(browser(client), "bob", OTHER)
    assert codes[-1] == 429


def test_the_right_password_makes_up_for_mistyped_ones(app_ctx: Both, bob: str) -> None:
    client, ctx = app_ctx
    for _ in range(3):
        for _ in range(ctx.settings.login_max_failures - 1):
            assert sign_in(browser(client), "bob", "mistyped-mistyped").status_code == 401
        assert sign_in(browser(client), "bob", OTHER).status_code == 200


def test_defect_whoever_is_refused_leaves_nothing_in_memory() -> None:
    """Somebody who is blocked can go on asking, with another name each time."""
    lim = SlidingWindowLimiter(5, 300)
    for i in range(500):
        assert not lim.blocked(f"user:{i}")
    for i in range(500, 1000):
        assert lim.retry_after(f"user:{i}") == 0
    assert len(lim._events) == 0
    lim.hit("a")
    assert len(lim._events) == 1


# -- before anybody is known ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", ["/api/files", "/api/projects/p_x/files/upload", "/api/projects"])
def test_defect_a_large_body_is_not_read_from_somebody_who_is_not_signed_in(app_ctx: Both, path: str) -> None:
    client, _ = app_ctx
    assert ask_without_body(client.app, path, 20 * 1024 * 1024) == (401, 0)
    assert ask_without_body(client.app, path, 20 * 1024 * 1024, {"cookie": "airag_session=s_nobody"}) == (401, 0)
    assert ask_without_body(client.app, path, 20 * 1024 * 1024, method="DELETE")[1] == 0


def test_an_expired_session_does_not_open_the_door_for_a_large_body(app_ctx: Both) -> None:
    client, ctx = app_ctx
    name = ctx.settings.cookie_name
    cookie = {"cookie": f"theme=x; {name}={client.cookies.get(name)}"}
    assert ask_without_body(client.app, "/api/files", 200_000, cookie)[1] > 0, "somebody who is signed in may send it"
    ctx.db.execute("UPDATE sessions SET expires_at = 1")
    assert ask_without_body(client.app, "/api/files", 200_000, cookie) == (401, 0)


def test_nobody_is_told_before_signing_in_who_is_there_or_who_waits(app_ctx: Both, bob: str) -> None:
    client, ctx = app_ctx
    ctx.db.execute("UPDATE users SET password_hash = 'held$' || password_hash WHERE id = ?", (bob,))
    b = browser(client)
    assert b.get("/api/auth/status").json() == {"configured": True}
    answers = [b.post("/api/auth/login", json={"username": n, "password": "not-the-password"}) for n in ("bob", "alice", "nobody")]
    assert {(r.status_code, r.text) for r in answers} == {(401, '{"detail":"invalid username or password"}')}


def test_an_unusual_password_is_still_one(app_ctx: Both) -> None:
    _, ctx = app_ctx
    ctx.auth.create_user("erin", "pässwörd with $ and held$ in it")
    assert ctx.auth.authenticate("ERIN", "pässwörd with $ and held$ in it") and verify_password(TEST_PASSWORD, hash_password(TEST_PASSWORD))
