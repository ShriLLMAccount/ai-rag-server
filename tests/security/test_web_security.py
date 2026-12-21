"""Authentication, session, CSRF, origin, rate limiting, headers and request-size protections."""

from __future__ import annotations

from fastapi.testclient import TestClient

from conftest import TEST_PASSWORD, login


def test_unauthenticated_api_is_rejected(app_ctx) -> None:
    client, ctx = app_ctx
    anon = TestClient(client.app, base_url="http://testserver")
    for url in ["/api/projects", "/api/conversations", "/api/providers", "/api/admin/status", "/api/workflows",
                "/api/tasks", "/api/files"]:
        assert anon.get(url).status_code == 401, url
    assert anon.get("/healthz").status_code == 200
    body = anon.get("/healthz").json()
    # The unauthenticated health endpoint reveals nothing sensitive.
    assert set(body) <= {"ok", "status", "version"}


def test_no_default_credentials(settings) -> None:
    from airag.core.context import build_context

    ctx = build_context(settings)
    assert ctx.auth.user_count() == 0
    for u, p in [("admin", "admin"), ("admin", "password"), ("root", "root")]:
        assert ctx.auth.authenticate(u, p) is None
    ctx.db.close()


def test_weak_password_rejected(ctx) -> None:
    import pytest

    from airag.auth.passwords import PasswordPolicyError

    with pytest.raises(PasswordPolicyError):
        ctx.auth.create_user("weak", "short")


def test_csrf_token_required_for_unsafe_methods(client) -> None:
    token = client.headers.pop("X-CSRF-Token")
    assert client.post("/api/projects", json={"name": "x"}).status_code == 403
    client.headers["X-CSRF-Token"] = "wrong"
    assert client.post("/api/projects", json={"name": "x"}).status_code == 403
    client.headers["X-CSRF-Token"] = token
    assert client.post("/api/projects", json={"name": "x"}).status_code == 200


def test_cross_origin_rejected(client) -> None:
    r = client.post("/api/projects", json={"name": "x"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/projects", json={"name": "x"}, headers={"Origin": "http://testserver"})
    assert r.status_code == 200


def test_login_csrf_rejected(app_ctx) -> None:
    client, _ = app_ctx
    anon = TestClient(client.app, base_url="http://testserver")
    r = anon.post("/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD},
                  headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_session_cookie_flags(app_ctx) -> None:
    client, _ = app_ctx
    anon = TestClient(client.app, base_url="http://testserver")
    r = anon.post("/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "path=/" in cookie
    # The response body never contains the session token itself.
    assert anon.cookies.get("airag_session") not in r.text


def test_logout_invalidates_session(app_ctx) -> None:
    client, _ = app_ctx
    anon = TestClient(client.app, base_url="http://testserver")
    login(anon)
    assert anon.get("/api/projects").status_code == 200
    assert anon.post("/api/auth/logout").status_code == 200
    assert anon.get("/api/projects").status_code == 401


def test_password_change_revokes_other_sessions(app_ctx) -> None:
    client, _ = app_ctx
    other = TestClient(client.app, base_url="http://testserver")
    login(other)
    r = client.post("/api/auth/password", json={"current_password": TEST_PASSWORD,
                                                "new_password": "a-brand-new-long-password"})
    assert r.status_code == 200
    assert other.get("/api/projects").status_code == 401


def test_login_rate_limited(app_ctx) -> None:
    client, ctx = app_ctx
    anon = TestClient(client.app, base_url="http://testserver")
    codes = [anon.post("/api/auth/login", json={"username": "alice", "password": "wrong-password-x"}).status_code
             for _ in range(ctx.settings.login_max_failures + 2)]
    assert codes[0] == 401
    assert codes[-1] == 429
    # Even the correct password is refused while blocked (no oracle).
    r = anon.post("/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD})
    assert r.status_code == 429


def test_failed_login_does_not_reveal_user_existence(app_ctx) -> None:
    client, _ = app_ctx
    anon = TestClient(client.app, base_url="http://testserver")
    a = anon.post("/api/auth/login", json={"username": "alice", "password": "nope-nope-nope"})
    b = anon.post("/api/auth/login", json={"username": "nobody", "password": "nope-nope-nope"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_non_admin_cannot_use_admin_endpoints(app_ctx) -> None:
    client, ctx = app_ctx
    ctx.auth.create_user("bob", "bob-has-a-long-password")
    bob = TestClient(client.app, base_url="http://testserver")
    login(bob, "bob", "bob-has-a-long-password")
    assert bob.get("/api/admin/status").status_code == 403
    assert bob.get("/api/workers").status_code == 403
    assert bob.put("/api/providers/x", json={"id": "x", "kind": "simulated", "display_name": "x"}).status_code == 403
    assert bob.post("/api/workers/enrollments", json={"pool_id": "x"}).status_code == 403


def test_users_cannot_see_each_others_conversations(app_ctx) -> None:
    client, ctx = app_ctx
    conv = client.post("/api/conversations", json={"title": "mine"}).json()
    ctx.auth.create_user("bob", "bob-has-a-long-password")
    bob = TestClient(client.app, base_url="http://testserver")
    login(bob, "bob", "bob-has-a-long-password")
    assert bob.get(f"/api/conversations/{conv['id']}").status_code == 404
    assert bob.delete(f"/api/conversations/{conv['id']}").status_code == 404
    assert bob.get(f"/api/conversations/{conv['id']}/export").status_code == 404
    assert all(c["id"] != conv["id"] for c in bob.get("/api/conversations").json())


def test_security_headers_present(client) -> None:
    r = client.get("/api/projects")
    h = {k.lower(): v for k, v in r.headers.items()}
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert "default-src 'self'" in h["content-security-policy"]
    assert "unsafe-eval" not in h["content-security-policy"]
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["cache-control"] == "no-store"


def test_body_size_limit(client) -> None:
    ctx = client.app.state.ctx
    too_big = b"x" * (ctx.settings.max_request_body_mb * 1024 * 1024 + 10)
    r = client.post("/api/projects", content=too_big, headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_chunked_body_without_length_refused(client) -> None:
    def gen():
        yield b'{"name": "x"}'

    r = client.post("/api/projects", content=gen(), headers={"Content-Type": "application/json"})
    assert r.status_code in (411, 413)


def test_trusted_proxy_headers_ignored_by_default(app_ctx) -> None:
    client, ctx = app_ctx
    anon = TestClient(client.app, base_url="http://testserver")
    for i in range(ctx.settings.login_max_failures + 1):
        # Rotating X-Forwarded-For must not bypass the per-IP limiter when no proxy is trusted.
        anon.post("/api/auth/login", json={"username": f"u{i}", "password": "wrong-password-x"},
                  headers={"X-Forwarded-For": f"203.0.113.{i}"})
    r = anon.post("/api/auth/login", json={"username": "zz", "password": "wrong-password-x"},
                  headers={"X-Forwarded-For": "198.51.100.7"})
    assert r.status_code == 429


def test_secrets_not_logged(app_ctx, caplog) -> None:
    import logging

    from airag.core.logging import RedactingFilter

    rec = logging.LogRecord("airag", logging.INFO, __file__, 1, "token ghp_" + "a" * 36, None, None)
    RedactingFilter().filter(rec)
    assert "ghp_" + "a" * 36 not in rec.getMessage()


def test_provider_api_never_returns_secret_values(app_ctx, monkeypatch) -> None:
    client, _ = app_ctx
    monkeypatch.setenv("FAKE_PROVIDER_KEY", "sk-" + "z" * 40)
    r = client.put("/api/providers/remote1", json={
        "id": "remote1", "kind": "openai_compatible", "display_name": "Remote", "locality": "cloud",
        "base_url": "https://api.example.invalid/v1", "approved_classifications": ["public"],
        "config": {"api_key_ref": "env:FAKE_PROVIDER_KEY", "default_model": "m"}})
    assert r.status_code == 200, r.text
    listing = client.get("/api/providers").text
    assert "sk-" + "z" * 40 not in listing
    r = client.put("/api/providers/remote2", json={
        "id": "remote2", "kind": "openai_compatible", "display_name": "Remote", "locality": "cloud",
        "base_url": "https://api.example.invalid/v1", "config": {"api_key_ref": "sk-literal-key"}})
    assert r.status_code == 400


def test_cloud_provider_requires_https(client) -> None:
    r = client.put("/api/providers/remote3", json={
        "id": "remote3", "kind": "openai_compatible", "display_name": "Remote", "locality": "cloud",
        "base_url": "http://api.example.invalid/v1"})
    assert r.status_code == 400


def test_host_allowlist_blocks_dns_rebinding(app_ctx) -> None:
    client, _ctx = app_ctx
    anon = TestClient(client.app, base_url="http://testserver")
    # A rebinding page sends its own host name; even unauthenticated endpoints must not answer it.
    for path in ["/healthz", "/api/auth/status", "/"]:
        r = anon.get(path, headers={"host": "rebind.attacker.example:8080"})
        assert r.status_code == 400, path
    r = anon.post("/api/auth/login", json={"username": "alice", "password": TEST_PASSWORD},
                  headers={"host": "rebind.attacker.example"})
    assert r.status_code == 400 and "set-cookie" not in r.headers
    for host in ["localhost:8080", "127.0.0.1:8080", "[::1]:8080", "LOCALHOST", "localhost."]:
        assert anon.get("/healthz", headers={"host": host}).status_code == 200, host


def test_host_allowlist_configuration(tmp_path) -> None:
    import pytest

    from airag.api.app import create_app, create_worker_app
    from airag.config import ConfigError
    from airag.core.context import build_context
    from conftest import make_settings

    ctx = build_context(make_settings(tmp_path / "a", allowed_hosts="airag.example.internal",
                                      public_base_url="https://chat.example.invalid"))
    c = TestClient(create_app(ctx, background=False), base_url="http://testserver")
    assert c.get("/healthz", headers={"host": "airag.example.internal"}).status_code == 200
    assert c.get("/healthz", headers={"host": "chat.example.invalid"}).status_code == 200  # from public_base_url
    assert c.get("/healthz", headers={"host": "other.example.invalid"}).status_code == 400
    # The worker listener is not browser-facing and authenticates every call with a token instead.
    w = TestClient(create_worker_app(ctx), base_url="http://testserver")
    assert w.get("/worker-api/v1/health", headers={"host": "tunnel.example.invalid"}).status_code != 400
    ctx.db.close()

    ctx = build_context(make_settings(tmp_path / "b", allowed_hosts="*"))
    c = TestClient(create_app(ctx, background=False), base_url="http://testserver")
    assert c.get("/healthz", headers={"host": "anything.example.invalid"}).status_code == 200
    ctx.db.close()

    for bad in ["host.example:8080", "https://host.example", "host.example/path"]:
        with pytest.raises(ConfigError):
            make_settings(tmp_path / "c", allowed_hosts=bad)
