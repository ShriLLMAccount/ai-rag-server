"""Sessions, cookies, CSRF, Origin/Host, throttling, password storage and response headers, checked through the HTTP interface.

Reusable check. Prints PASS/DEFECT per property. Run: AIRAG_SRC=<repo root> python sessions_and_browser.py
"""
import os, sys, tempfile, time
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in Path(__file__).resolve().parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
from airag.api.app import create_app   # noqa: E402
from airag.config import load_settings                    # noqa: E402
from airag.core.context import build_context              # noqa: E402
from fastapi.testclient import TestClient                 # noqa: E402

PW = "synthetic-pass-phrase-1"
n = {"PASS": 0, "DEFECT": 0}


def ok(cond, what, seen=""):
    n["PASS" if cond else "DEFECT"] += 1
    print("PASS  " if cond else "DEFECT", what, f"[{seen}]" if seen != "" else "")


def make(tmp, **kw):
    s = load_settings(env={"AIRAG_DATA_DIR": str(tmp), "AIRAG_ALLOWED_HOSTS": "testserver", "AIRAG_LOG_LEVEL": "ERROR", **kw})
    ctx = build_context(s)
    for u, a in (("root", True), ("alice", False), ("bob", False)):
        if not ctx.db.one("SELECT 1 FROM users WHERE username=?", (u,)):
            ctx.auth.create_user(u, PW, is_admin=a)
    return s, ctx, create_app(ctx, background=False)


def login(app, name="alice", pw=PW, client=("127.0.0.1", 5000), **h):
    c = TestClient(app, base_url="http://testserver", client=client)
    r = c.post("/api/auth/login", json={"username": name, "password": pw}, headers=h)
    if r.status_code == 200:
        c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return c, r


with tempfile.TemporaryDirectory() as tmp:
    s, ctx, app = make(Path(tmp) / "a")
    a, r = login(app)
    ck = r.headers["set-cookie"]
    ok("HttpOnly" in ck and "SameSite=strict" in ck and "Path=/" in ck and "Domain" not in ck, "cookie: HttpOnly, SameSite=Strict, host-only", ck.split("=", 1)[1][44:])
    ok("Secure" not in ck, "cookie without Secure by default (loopback http); documented")
    tok = a.cookies["airag_session"]
    raw = b"".join(p.read_bytes() for p in s.data_dir.glob("airag.db*"))
    ok(tok.encode() not in raw, "session token is not stored in clear in the database files")
    ok(PW.encode() not in raw, "password is not stored in clear")
    h = ctx.db.scalar("SELECT password_hash FROM users WHERE username='alice'")
    ok(h.startswith("scrypt$15$8$1$"), "password storage", h[:14] + " 16-byte salt, 32-byte key")
    b, _ = login(app)
    ok(b.cookies["airag_session"] != tok, "each login has a new token")
    c0 = TestClient(app, base_url="http://testserver"); c0.cookies.set("airag_session", "s_fixed-by-somebody-else")
    r = c0.post("/api/auth/login", json={"username": "alice", "password": PW})
    ok("s_fixed" not in r.headers["set-cookie"], "a planted cookie is not adopted (session fixation)")
    # both sessions end with a password change; wrong current password is refused; short one is refused
    ok(a.post("/api/auth/password", json={"current_password": "x" * 12, "new_password": PW + "x"}).status_code == 403, "password change needs the current one")
    ok(a.post("/api/auth/password", json={"current_password": PW, "new_password": "short-11cha"}).status_code == 400, "minimum length 12")
    ok(a.get("/api/auth/me").status_code == 200, "failed change leaves the session alone")
    ok(a.post("/api/auth/password", json={"current_password": PW, "new_password": PW + "x"}).status_code == 200, "password change")
    ok(a.get("/api/auth/me").status_code == 401 and b.get("/api/auth/me").status_code == 401, "password change ends all sessions")
    a, _ = login(app, pw=PW + "x")
    t0 = time.time()
    ctx.db.execute("UPDATE sessions SET last_seen_at = ?", (t0 - 25 * 3600,)); ok(a.get("/api/auth/me").status_code == 401, "idle expiry (24 h)")
    a, _ = login(app, pw=PW + "x")
    ctx.db.execute("UPDATE sessions SET expires_at = ?", (t0 - 1,)); ok(a.get("/api/auth/me").status_code == 401, "absolute expiry (168 h)")
    a, r = login(app, pw=PW + "x"); a.post("/api/auth/logout"); a.cookies.set("airag_session", r.cookies["airag_session"])
    ok(a.get("/api/auth/me").status_code == 401, "logout ends the session on the server")
    # Origin, Host
    for o, want in (("http://testserver", 200), ("https://evil.invalid", 403), ("null", 403), ("http://testserver:9999", 403), ("https://testserver", 403)):
        _, r = login(app, pw=PW + "x", client=("127.0.0.9", 1), Origin=o); ok(r.status_code == want, f"login with Origin {o}", r.status_code)
    for host, want in (("localhost:8080", 200), ("127.0.0.1", 200), ("[::1]:8080", 200), ("evil.invalid", 400), ("localhost.evil.invalid", 400), ("", 400), ("localhost@evil.invalid", 400)):
        r = TestClient(app, base_url="http://testserver").get("/healthz", headers={"Host": host}); ok(r.status_code == want, f"Host {host!r}", r.status_code)
    # headers on HTML, API, errors and files
    c = TestClient(app, base_url="http://testserver")
    for path in ("/", "/healthz", "/api/auth/me", "/static/app.js", "/none"):
        r = c.get(path)
        miss = [k for k in ("content-security-policy", "x-content-type-options", "x-frame-options", "referrer-policy", "cross-origin-opener-policy", "cross-origin-resource-policy", "permissions-policy") if k not in r.headers]
        ok(not miss, f"security headers on {path} ({r.status_code})", ",".join(miss))
    ok("script-src 'self';" in c.get("/").headers["content-security-policy"], "CSP: no inline script")
    for path in ("/docs", "/redoc", "/openapi.json"):
        ok(c.get(path).status_code == 404, f"{path} is not served")
    # throttling
    codes = [login(app, "bob", "wrong-wrong-1", client=("10.0.0.1", 1))[1].status_code for _ in range(7)]
    ok(codes == [401] * 5 + [429] * 2, "5 failures, then refused", codes)
    ok(login(app, "bob", client=("10.0.0.1", 1))[1].status_code == 429, "also with the right password while blocked")
    ok(login(app, "bob", client=("10.0.0.2", 1))[1].status_code == 200, "another address is not locked out")
    ok(login(app, "root", client=("10.0.0.1", 1))[1].status_code == 429, "same address cannot go on with another name")
    ok(login(app, "bob", client=("10.0.0.3", 1), **{"X-Forwarded-For": "1.2.3.4"})[1].status_code == 200 and
       ctx.db.scalar("SELECT client_ip FROM sessions ORDER BY created_at DESC LIMIT 1") == "10.0.0.3", "X-Forwarded-For of an untrusted peer is ignored")
    t = [None, None]
    for i, name in enumerate(("alice", "nobody")):
        t1 = time.perf_counter(); login(app, name, "wrong-wrong-1", client=(f"10.1.0.{i}", 1)); t[i] = time.perf_counter() - t1
    t1 = time.perf_counter(); login(app, "nobody2", "wrong-wrong-1", client=("10.1.0.9", 1)); t[1] = time.perf_counter() - t1
    ok(0.5 < t[0] / t[1] < 2, "same time for known and unknown names", f"{t[0]*1000:.0f} ms / {t[1]*1000:.0f} ms")
    row = ctx.db.query("SELECT target_id FROM audit_log WHERE action='login_failed' LIMIT 1")
    print("INFO   a failed login stores the text of the user name field in the audit log:", [dict(x) for x in row])
    ctx.db.close()

    # behind a proxy, with uvicorn's own handling of the headers as cmd_serve configures it
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    s, ctx, app = make(Path(tmp) / "b", AIRAG_TRUSTED_PROXIES="172.18.0.0/16", AIRAG_PUBLIC_BASE_URL="https://airag.example.invalid", AIRAG_SECURE_COOKIES="true")
    w = ProxyHeadersMiddleware(app, trusted_hosts=",".join(s.trusted_proxies))
    pub = {"Host": "airag.example.invalid", "Origin": "https://airag.example.invalid", "X-Forwarded-Proto": "https"}
    _, r = login(w, client=("172.18.0.1", 1), **pub, **{"X-Forwarded-For": "9.9.9.9, 203.0.113.7"})
    ok(r.status_code == 200 and "Secure" in r.headers["set-cookie"], "login through a trusted proxy, cookie Secure", r.status_code)
    ok(ctx.db.scalar("SELECT client_ip FROM sessions") == "203.0.113.7", "client address = last untrusted hop; a value sent by the client is ignored", ctx.db.scalar("SELECT client_ip FROM sessions"))
    codes = [login(w, "bob", "wrong-wrong-1", client=("172.18.0.1", 1), **pub, **{"X-Forwarded-For": f"9.9.9.{i}, 203.0.113.8"})[1].status_code for i in range(6)]
    ok(codes[-1] == 429, "throttling cannot be avoided with invented X-Forwarded-For values", codes)
    ok("strict-transport-security" in r.headers, "HSTS with secure cookies")
    ctx.db.close()

    # bodies are read before anybody is asked who they are
    s, ctx, app = make(Path(tmp) / "c")
    c = TestClient(app, base_url="http://testserver")
    big = b"x" * (3 * 1024 * 1024)
    order = []
    import starlette.formparsers as fp
    orig = fp.MultiPartParser.parse
    async def spy(self):
        order.append("parsed"); return await orig(self)
    fp.MultiPartParser.parse = spy
    r = c.post("/api/files", files={"file": ("a.bin", big)}); fp.MultiPartParser.parse = orig
    print(f"INFO   anonymous upload: status {r.status_code}, body parsed before the answer: {bool(order)} (limit {s.max_request_body_mb} MB per request)")
    ctx.db.close()
print(n)
