"""Data that one version leaves behind in the middle of its work, opened by the other one.

    python tests/rc10d2c_versions.py OTHER_CHECKOUT EMPTY_DIRECTORY

Each version works with its own Python environment (``.venv``). Written is: a patch that was killed while it exchanged the second of three files, one that was applied,
an index whose update broke off, a question with its answer. The other version has to put the files back, undo the applied patch, update the index and show the answer."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "correct-horse-battery-staple"
FILES = {"a.py": "a = 1\n", "b.py": "b = 1\n", "c.py": "c = 1\n", "d.py": "d = 1\n"}


def client(data: Path) -> tuple[Any, Any]:
    from fastapi.testclient import TestClient

    from airag.api.app import create_app
    from airag.config import load_settings
    from airag.core.context import build_context

    ctx = build_context(load_settings(env={"AIRAG_DATA_DIR": str(data), "AIRAG_LOG_LEVEL": "CRITICAL", "AIRAG_ALLOWED_HOSTS": "testserver",
                                           "AIRAG_SEED_SIMULATED_PROVIDER": "true"}))
    if not ctx.db.scalar("SELECT COUNT(*) FROM users"):
        ctx.auth.create_user("alice", PASSWORD, is_admin=True)
    return TestClient(create_app(ctx, background=False), base_url="http://testserver"), ctx


def sign_in(c: Any) -> None:
    r = ok(c.post("/api/auth/login", json={"username": "alice", "password": PASSWORD}))
    c.headers["X-CSRF-Token"] = r.get("csrf_token") or r.get("csrf") or ""


def ok(r: Any) -> Any:
    assert r.status_code == 200, f"{r.request.method} {r.request.url.path}: {r.status_code} {r.text[:300]}"
    return r.json()


def write(data: Path) -> None:
    from airag.workspace import safefs

    http, ctx = client(data)
    with http as c:
        sign_in(c)
        p = ok(c.post("/api/projects", json={"name": "p"}))["id"]
        for name, text in FILES.items():
            ok(c.put(f"/api/projects/{p}/files/content", json={"path": name, "content": text}))
        cid = ok(c.post("/api/conversations", json={"title": "t", "project_id": p, "provider_id": "simulated"}))["id"]
        ok(c.post(f"/api/conversations/{cid}/messages", json={"content": "hello", "stream": False, "use_retrieval": False, "grounding": "general"}))
        ok(c.post(f"/api/projects/{p}/index"))
        done = ok(c.post(f"/api/projects/{p}/patches", json={"edits": {"d.py": "d = 2\n"}}))["id"]
        ok(c.post(f"/api/projects/{p}/patches/{done}/decision", json={"approve": True}))
        # what an update leaves that broke off: "interrupted" in this version, "indexing" in the one before
        ctx.db.execute("UPDATE index_state SET status=? WHERE project_id=?", ("interrupted" if hasattr(safefs, "put") else "indexing", p))
        half = ok(c.post(f"/api/projects/{p}/patches", json={"edits": {"a.py": "a = 2\n", "b.py": "b = 2\n", "c.py": None}}))["id"]
        (data / "ids.json").write_text(json.dumps({"p": p, "cid": cid, "done": done, "half": half}))
        name, n = ("put" if hasattr(safefs, "put") else "write_file"), []
        real = getattr(safefs, name)

        def then_gone(*a: Any, **k: Any) -> None:
            n.append(1)
            if len(n) == 2:
                os._exit(9)
            real(*a, **k)

        setattr(safefs, name, then_gone)
        c.post(f"/api/projects/{p}/patches/{half}/decision", json={"approve": True})
    raise SystemExit("it was not ended")


def read(data: Path) -> None:
    ids = json.loads((data / "ids.json").read_text())
    p, root = ids["p"], data / "workspaces" / ids["p"]
    out: dict[str, Any] = {"before": {n: (root / n).read_text() for n in FILES}}
    http, _ctx = client(data)
    with http as c:
        sign_in(c)
        out["patch"] = ok(c.get(f"/api/projects/{p}/patches/{ids['half']}"))["status"]
        out["taken back"] = all((root / n).read_text() == FILES[n] for n in ("a.py", "b.py", "c.py"))
        ok(c.post(f"/api/projects/{p}/patches/{ids['done']}/revert"))
        out["undone"] = (root / "d.py").read_text() == FILES["d.py"]
        ok(c.post(f"/api/projects/{p}/index"))
        out["index"] = ok(c.get(f"/api/projects/{p}/index"))["status"]
        out["messages"] = [m["status"] for m in ok(c.get(f"/api/conversations/{ids['cid']}"))["messages"]]
        out["new patch"] = c.post(f"/api/projects/{p}/patches", json={"edits": {"a.py": "a = 5\n"}}).status_code
    print(json.dumps(out))


def run(checkout: Path, what: str, data: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(checkout / ".venv/bin/python"), str(Path(__file__).resolve()), "--" + what, str(data)], capture_output=True, text=True, timeout=100, check=False,
                          env=os.environ | {"PYTHONPATH": str(checkout / "backend")}, cwd=checkout)


def main() -> int:
    if sys.argv[1] in ("--write", "--read"):
        (write if sys.argv[1] == "--write" else read)(Path(sys.argv[2]))
        return 0
    other, work, good = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), True
    for title, first, second in (("this version reads what the other one left", other, ROOT), ("the other one reads what this version left", ROOT, other)):
        data = work / title.split()[0]
        data.mkdir(parents=True)
        w = run(first, "write", data)
        r = run(second, "read", data) if w.returncode == 9 else w
        said = json.loads(r.stdout) if r.returncode == 0 and r.stdout else {}
        fine = bool(said) and said["before"]["a.py"] != FILES["a.py"] and said["patch"] == "failed" and said["taken back"] and said["undone"] \
            and said["index"] == "idle" and said["messages"] == ["complete", "complete"] and said["new patch"] == 200
        good &= fine
        print("ok  " if fine else "FAIL", title, said or (w.returncode, r.stderr[-900:]))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
