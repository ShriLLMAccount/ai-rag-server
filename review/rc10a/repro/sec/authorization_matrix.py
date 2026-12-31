"""Authorization matrix of every route, enumerated from the running FastAPI app (not from documentation).

Purpose: (1) static: which guard (session / admin / worker bearer / none) each route depends on, and whether a guarded handler refers to the
caller's identity; (2) dynamic: call every route as anonymous, as another normal user, as an administrator who is not the owner, as a
disabled user, with a deleted session, without CSRF token, and with a foreign Origin; then as the owner (positive control: proves that the
request was valid and that the refusal was the ownership check, not a bad request); (3) nested ids of ANOTHER project of the SAME user.
Reusable check; does not demonstrate a defect by itself.

Run: AIRAG_SRC=<repo root> python authorization_matrix.py [--table out.json]
"""
import inspect, json, os, re, sys, tempfile
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in Path(__file__).resolve().parents if (p / "backend" / "airag").is_dir()), "."))
for p in ("backend", "tests", "tests/security"):
    sys.path.insert(0, str(SRC / p))
os.environ.setdefault("AIRAG_LOG_LEVEL", "ERROR")
from airag.api.app import create_app                      # noqa: E402
from airag.config import load_settings                    # noqa: E402
from airag.core.context import build_context              # noqa: E402
from airag.providers.base import ProviderConfig          # noqa: E402
from airag.ops.backup import run_backup                   # noqa: E402
from fastapi.routing import APIRoute                      # noqa: E402
from fastapi.testclient import TestClient                 # noqa: E402
import test_authorization_matrix as T                     # noqa: E402  only its request bodies and query strings are reused

PW = "synthetic-pass-phrase-1"
BODIES = {**T.BODIES}
BODIES.update({
    ("POST", "/api/auth/password"): {"current_password": "wrong-wrong-wrong", "new_password": "another-long-pass"},
    ("POST", "/api/projects"): {"name": "n"}, ("POST", "/api/conversations"): {"title": "n"},
    ("POST", "/api/workflows"): {"name": "n", "definition": BODIES[("PUT", "/api/workflows/{workflow_id}")]["definition"]},
    ("POST", "/api/workflow-runs"): {"text": "x", "definition": BODIES[("PUT", "/api/workflows/{workflow_id}")]["definition"]},
    ("POST", "/api/workflow-runs/check"): {"text": "x", "definition": BODIES[("PUT", "/api/workflows/{workflow_id}")]["definition"]},
    ("POST", "/api/tasks"): {"objective": "o"}, ("POST", "/api/agent/spec-preview"): {"text": "# x"},
    ("PUT", "/api/connections"): {"mode": "normal"},
    ("PUT", "/api/admin/reranking"): {"kind": "none"}, ("POST", "/api/admin/reranking/preview"): {"kind": "none"},
    ("PUT", "/api/admin/embedding"): {"kind": "hash"}, ("POST", "/api/admin/embedding/preview"): {"kind": "hash"},
    ("POST", "/api/evaluations/preview"): {"dataset": "basics-development", "provider_id": "simulated"},
    ("POST", "/api/evaluations"): {"dataset": "basics-development", "provider_id": "simulated", "token": "0" * 64},
    ("POST", "/api/evaluations/app"): {"only": ["none"]},
    ("POST", "/api/workers/enrollments"): {"pool_id": "none"},
    ("PUT", "/api/providers/{provider_id}"): {"id": "simulated", "kind": "simulated", "display_name": "x", "locality": "local", "approved_classifications": ["public", "private", "sensitive", "local_only"]},
    ("POST", "/api/projects/{project_id}/patches/from-message/{message_id}"): {},
    ("POST", "/api/projects/{project_id}/git/push"): {"branch": "feature", "confirm": True},
    ("POST", "/api/messages/{message_id}/edit"): {"content": "again", "stream": False},
    ("POST", "/api/conversations/{conversation_id}/preview"): {"content": "x"},
})
QUERY = {**T.QUERY, ("GET", "/api/evaluations/compare"): {"a": "x", "b": "y"}}
MULTI = {("POST", "/api/files"), *T.MULTIPART}
PUBLIC = {("GET", "/healthz"), ("GET", "/api/auth/status"), ("POST", "/api/auth/login"), ("GET", "/"), ("GET", "/worker-api/v1/health")}


def routes(app):
    """FastAPI versions differ in how included routers are kept, so walk recursively."""
    seen, stack, out = set(), list(app.routes), []
    while stack:
        r = stack.pop()
        if isinstance(r, APIRoute):
            for m in r.methods:
                out.append((m, r.path, r))
        else:
            for attr in ("routes",):
                stack += list(getattr(r, attr, None) or [])
            inner = getattr(r, "original_router", None) or getattr(r, "router", None)
            if inner is not None and id(inner) not in seen:
                seen.add(id(inner)); stack += list(inner.routes)
    return sorted({(m, p): (m, p, r) for m, p, r in out}.values(), key=lambda x: (x[1], x[0]))


def guards(route):
    names, todo = set(), [route.dependant]
    while todo:
        d = todo.pop()
        for s in d.dependencies:
            names.add(getattr(s.call, "__name__", "?")); todo.append(s)
    return names


def client(app, name=None):
    c = TestClient(app, base_url="http://testserver", raise_server_exceptions=False)
    if name:
        r = c.post("/api/auth/login", json={"username": name, "password": PW})
        assert r.status_code == 200, r.text
        c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return c


def world(tmp):
    s = load_settings(env={"AIRAG_DATA_DIR": str(tmp), "AIRAG_WORKER_API_ON_MAIN": "true", "AIRAG_ALLOWED_HOSTS": "testserver",
                           "AIRAG_API_RATE_PER_MINUTE": "100000", "AIRAG_LOG_LEVEL": "ERROR"})
    ctx = build_context(s)
    ctx.auth.create_user("root", PW, is_admin=True)
    for u in ("alice", "bob", "carol"):
        ctx.auth.create_user(u, PW)
    return ctx, create_app(ctx, background=False)


def things(a, ctx, admin):
    """One object of every kind for the client ``a``."""
    pid = a.post("/api/projects", json={"name": "alpha"}).json()["id"]
    a.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "original\n"})
    f = a.post("/api/files", files={"file": ("doc.md", b"# Doc\n\nfalcon notes\n", "text/markdown")}, data={"project_id": pid, "kind": "document"}).json()
    a.post(f"/api/projects/{pid}/index")
    conv = a.post("/api/conversations", json={"title": "t", "project_id": pid, "provider_id": "simulated"}).json()
    msg = a.post(f"/api/conversations/{conv['id']}/messages", json={"content": "hello", "stream": False}).json()
    patch = a.post(f"/api/projects/{pid}/patches", json={"edits": {"a.txt": "changed\n"}}).json()
    builtin = next(w for w in a.get("/api/workflows").json() if w["builtin"])
    run = a.post("/api/workflow-runs", json={"workflow_id": builtin["id"], "project_id": pid, "text": "def f(): pass"}).json()
    task = a.post("/api/tasks", json={"objective": "ship", "project_id": pid}).json()
    agent = a.post(f"/api/projects/{pid}/agent/runs", json={"request": "change a.txt", "roles": {"default": {"provider_id": "simulated"}}}).json()
    mem = a.post(f"/api/projects/{pid}/memory", json={"kind": "decision", "text": "use sqlite"}).json()
    wf = a.post("/api/workflows", json={"name": "mine", "definition": builtin["definition"]}).json()
    spec = a.post(f"/api/projects/{pid}/specifications", json={"text": "# Plan\n\n## Phase 1\n\n- `a()` returns `1`.\n\n## Phase 2\n\n- `b()` returns `2`.\n"}).json()
    eid = "x_" + pid[2:]
    ctx.db.execute("INSERT INTO executions(id, project_id, command_json, status, origin, requested_by, limits_json, created_at) VALUES (?,?,?,?,?,?,?,1)",
                   (eid, pid, '{"argv":["true"],"display":"true"}', "completed", "user", "x", "{}"))
    fid, sid = "rf_" + pid[2:], "as_" + pid[2:]
    ctx.db.execute("INSERT INTO review_findings(id, run_id, ordinal, data_json) VALUES (?,?,900,?)", (fid, run["id"], '{"severity": "low", "title": "t"}'))
    ctx.db.execute("INSERT INTO agent_steps(id, run_id, seq, phase, kind, status, started_at) VALUES (?,?,900,'plan','request','completed',1)", (sid, agent["id"]))
    a.post(f"/api/projects/{pid}/git/init"); a.post(f"/api/projects/{pid}/git/commit", json={"message": "first"})
    sha = a.get(f"/api/projects/{pid}/git/log").json()[0]["sha"]
    c2 = a.post("/api/conversations", json={"title": "nb", "project_id": pid, "provider_id": "nb", "model": "m"}).json()
    b = a.post(f"/api/conversations/{c2['id']}/messages", json={"content": "for the notebook", "stream": False}).json()
    job = ctx.db.scalar("SELECT id FROM batch_jobs WHERE message_id = ?", (b.get("message_id"),))
    assert job, b
    exc = a.post(f"/api/conversations/{conv['id']}/research/excerpts", json={"title": "F", "url": "https://example.invalid/f", "text": "own notes"}).json()[0]
    assert "message_id" in msg, msg
    return {"project_id": pid, "conversation_id": conv["id"], "message_id": msg["message_id"], "file_id": f["id"],
            "document_id": ctx.db.scalar("SELECT id FROM documents WHERE project_id = ? LIMIT 1", (pid,)), "patch_id": patch["id"], "exec_id": eid,
            "run_id": run["id"], "task_id": task["id"], "agent_run_id": agent["id"], "step_id": sid, "key": "R1", "entry_id": mem["id"],
            "workflow_id": wf["id"], "finding_id": fid, "spec_id": spec["id"], "part_id": spec["parts"][0]["id"], "excerpt_id": exc["id"],
            "provider_id": "simulated", "enrollment_id": "we_x", "worker_id": "w_x", "job_id": job, "sha": sha, "service_id": "wiki",
            "evaluation_id": ctx.extras["eid"], "item_id": "1", "name": Path(run_backup(ctx.settings)["path"]).name}


def call(c, m, template, ids, **kw):
    url = template
    for n in re.findall(r"{(\w+)}", template):
        url = url.replace("{" + n + "}", str(ids["agent_run_id" if n == "run_id" and "/agent/" in template else n]))
    k = (m, template)
    if k in MULTI:
        kw["files"] = {"file": ("x.txt", b"x", "text/plain")}
    elif m in ("POST", "PUT", "PATCH"):
        kw["json"] = BODIES.get(k) or {}
    if k in QUERY:
        kw["params"] = QUERY[k]
    return c.request(m, url, **kw)


def main():
    bad, rows = [], {}
    with tempfile.TemporaryDirectory() as tmp:
        ctx, app = world(Path(tmp) / "d")
        rs = routes(app)
        for m, p, r in rs:
            g = guards(r)
            kind = "admin" if "admin_user" in g else "session" if "current_session" in g else "worker" if "_worker(" in inspect.getsource(r.endpoint) or p.endswith("/register") else "none"
            src = inspect.getsource(r.endpoint)
            rows[(m, p)] = {"guard": kind, "uses_identity": bool(re.search(r"user\.id|owned_project|_proj\(|session\.|_conversation\(|, user\)", src))}
        print(f"routes: {len(rs)} method/path pairs; by guard:", {k: sum(v['guard'] == k for v in rows.values()) for k in ("none", "session", "admin", "worker")})
        for k, v in rows.items():
            if v["guard"] == "none" and k not in PUBLIC and k != ("POST", "/api/auth/login"):
                bad.append(f"no guard: {k}")
            if v["guard"] == "session" and not v["uses_identity"]:
                print("  session route that does not use the caller's identity (must return nothing owned):", *k)
        admin, alice, bob = client(app, "root"), client(app, "alice"), client(app, "bob")
        admin.put("/api/research/services/wiki", json=T.BODIES[("PUT", "/api/research/services/{service_id}")])
        carol = client(app, "carol"); ctx.auth.set_disabled("carol", True)
        gone = client(app, "bob"); ctx.auth.delete_session(ctx.auth.get_session(gone.cookies["airag_session"]).token_hash)
        nocsrf = client(app, "alice"); del nocsrf.headers["X-CSRF-Token"]
        ctx.providers.upsert(ProviderConfig(id="nb", kind="batch_export", display_name="nb", locality="worker_pool", approved_classifications=["public", "private"],
                                            config={"default_model": "m", "models": [{"id": "m", "context": 32768}]}))
        q = {"dataset": "basics-development", "provider_id": "simulated"}
        ctx.extras["eid"] = admin.post("/api/evaluations", json={**q, "token": admin.post("/api/evaluations/preview", json=q).json()["token"]}).json()["id"]
        QUERY[("GET", "/api/evaluations/compare")] = {"a": ctx.extras["eid"], "b": ctx.extras["eid"]}
        ids = things(alice, ctx, admin)
        anon = client(app)
        def snapshot():
            return {t: ctx.db.query(f"SELECT * FROM {t} ORDER BY rowid") and [tuple(r) for r in ctx.db.query(f"SELECT * FROM {t} ORDER BY rowid")]
                    for t in ("projects", "conversations", "messages", "files", "patches", "task_records", "project_memory", "specifications", "workflows")
                    if ctx.db.one("SELECT 1 FROM sqlite_master WHERE name=?", (t,))}
        before = snapshot()
        order = [(m, p) for m, p, _ in rs if (m, p) not in PUBLIC]
        for k in order:
            m, p = k; row = rows[k]; owned = "{" in p and row["guard"] == "session"
            res = {"anonymous": call(anon, m, p, ids), "disabled": call(carol, m, p, ids), "deleted_session": call(gone, m, p, ids)}
            if row["guard"] == "worker":
                res = {"anonymous": res["anonymous"]}
            for who, r in res.items():
                row[who] = r.status_code
                if r.status_code not in (401, 422) or (r.status_code == 422):
                    bad.append(f"{who}: {m} {p} -> {r.status_code}")
            if row["guard"] == "worker":
                continue
            if m != "GET":
                row["no_csrf"] = call(nocsrf, m, p, ids).status_code
                row["foreign_origin"] = call(alice, m, p, ids, headers={"Origin": "https://evil.invalid"}).status_code
                for w in ("no_csrf", "foreign_origin"):
                    if row[w] != 403:
                        bad.append(f"{w}: {m} {p} -> {row[w]}")
            if owned or (row["guard"] == "admin"):
                r = call(bob, m, p, ids); row["other_user"] = r.status_code
                if r.status_code != (403 if row["guard"] == "admin" else 404):
                    bad.append(f"other user: {m} {p} -> {r.status_code} {r.text[:100]}")
            if owned:
                r = call(admin, m, p, ids); row["admin_not_owner"] = r.status_code
                if r.status_code != 404:
                    bad.append(f"admin, not owner: {m} {p} -> {r.status_code} {r.text[:100]}")
        if snapshot() != before:
            bad.append("something of the owner changed")
        # Nested: ids of ANOTHER project of the same user under this project, and of the other user's own.
        other = things(alice, ctx, admin)
        nested = [k for k in order if len(re.findall(r"{", k[1])) > 1 and rows[k]["guard"] == "session"]
        for m, p in nested:
            names = re.findall(r"{(\w+)}", p)
            if names[-1] in ("key", "sha"):
                continue  # not a global id: names a row inside the parent
            mixed = {**ids, names[-1]: other[names[-1]]}
            r = call(alice, m, p, mixed); rows[(m, p)]["nested_other_project"] = r.status_code
            ok = r.status_code in (404,) or (r.status_code == 409 and "execut" in p)
            if not ok:
                bad.append(f"nested id of another project: {m} {p} -> {r.status_code} {r.text[:120]}")
        # Positive control, reading first, deleting last
        rank = {"GET": 0, "PATCH": 1, "PUT": 1, "POST": 2, "DELETE": 3}
        ran = missing = 0
        for m, p in sorted(order, key=lambda k: (rank[k[0]], "cancel" in k[1], k[1] == "/api/providers/{provider_id}", k[1] == "/api/projects/{project_id}", k[1])):
            if (m, p) in (("POST", "/api/auth/logout"), ("POST", "/api/auth/password")) or rows[(m, p)]["guard"] == "worker":
                continue
            fresh = ids if rank[m] < 2 else things(alice, ctx, admin) if rows[(m, p)]["guard"] == "session" and "{" in p else ids
            r = call(admin if rows[(m, p)]["guard"] == "admin" else alice, m, p, fresh)
            rows[(m, p)]["owner"] = r.status_code; ran += 1
            if "code execution is disabled" in r.text:
                continue
            if r.status_code in (401, 403, 422) or r.status_code >= 500:
                bad.append(f"positive control invalid: {m} {p} -> {r.status_code} {r.text[:120]}")
            elif r.status_code == 404:
                missing += 1; print("  control 404 (object of the fixture does not exist, refusal not proven dynamically):", m, p, r.text[:70])
        print(f"positive controls: {ran}, of which 404: {missing}")
        n = sum("other_user" in v and v["guard"] == "session" for v in rows.values())
        print(f"identifier routes tried as another user and as a foreign administrator: {n}; admin routes tried as a normal user: {sum(v['guard']=='admin' for v in rows.values())}; nested pairs: {sum('nested_other_project' in v for v in rows.values())}")
        print("anonymous:", sum("anonymous" in v for v in rows.values()), "routes tried")
        ctx.db.close()
    if "--table" in sys.argv:
        Path(sys.argv[sys.argv.index("--table") + 1]).write_text(json.dumps([{"method": m, "path": p, **v} for (m, p), v in rows.items()], indent=1))
    for b in bad:
        print("DEFECT?", b)
    print("PASS" if not bad else f"{len(bad)} deviation(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
