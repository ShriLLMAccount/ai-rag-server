"""Permissions of everything written to the data directory under three umasks, and how untrusted files are taken in and given out again
(types, disposition, names), archives with traversal, links and extreme compression, limits of the process that reads documents.
Reusable check. Run: AIRAG_SRC=<repo root> python files_and_downloads.py
"""
import io, json, logging, os, stat, sys, tempfile, time, zipfile
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in Path(__file__).resolve().parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
from airag.api.app import create_app                      # noqa: E402
from airag.config import load_settings                    # noqa: E402
from airag.core.context import build_context              # noqa: E402
from airag.core.logging import setup_logging              # noqa: E402
from airag.ops.backup import run_backup                   # noqa: E402
from airag.retrieval import parsers                       # noqa: E402
from fastapi.testclient import TestClient                 # noqa: E402

PW = "synthetic-pass-phrase-1"
bad = 0


def ok(c, t, more=""):
    global bad
    bad += not c; print("PASS  " if c else "DEFECT", t, more)


def app_in(tmp, **kw):
    s = load_settings(env={"AIRAG_DATA_DIR": f"{tmp}/d", "AIRAG_ALLOWED_HOSTS": "testserver", "AIRAG_LOG_LEVEL": "CRITICAL", **kw})
    ctx = build_context(s); ctx.auth.create_user("root", PW, is_admin=True)
    a = TestClient(create_app(ctx, background=False), base_url="http://testserver", raise_server_exceptions=False)
    a.headers["X-CSRF-Token"] = a.post("/api/auth/login", json={"username": "root", "password": PW}).json()["csrf_token"]
    return s, ctx, a


for mask in (0o000, 0o022, 0o077):
    with tempfile.TemporaryDirectory() as tmp:
        os.chmod(tmp, 0o755); os.mkdir(f"{tmp}/d", 0o777); os.chmod(f"{tmp}/d", 0o777); old = os.umask(mask)
        try:
            s, ctx, a = app_in(tmp)
            pid = a.post("/api/projects", json={"name": "p"}).json()["id"]
            a.put(f"/api/projects/{pid}/files/content", json={"path": "a.txt", "content": "x"}); a.post("/api/files", files={"file": ("a.txt", b"x")}, data={"project_id": pid, "kind": "document"})
            a.post(f"/api/projects/{pid}/index"); run_backup(s); outside = Path(run_backup(s, Path(tmp) / "elsewhere" / "copy.tar.gz")["path"])
            lf = Path(tmp) / "app.log"; setup_logging("INFO", True, str(lf)); logging.getLogger("airag").info("x"); setup_logging("CRITICAL", True, "")
        finally:
            os.umask(old)
        top = stat.S_IMODE(os.stat(s.data_dir).st_mode); loose = {str(p.relative_to(s.data_dir)): oct(stat.S_IMODE(p.stat().st_mode)) for p in s.data_dir.rglob("*") if p.is_file() and stat.S_IMODE(p.stat().st_mode) & 0o077}
        ok(top == 0o700, f"umask {mask:03o}: data directory is private, although it was 777 before", oct(top))
        ok(stat.S_IMODE(outside.stat().st_mode) == 0o600, f"umask {mask:03o}: a backup written elsewhere is private", oct(stat.S_IMODE(outside.stat().st_mode)))
        print("INFO   wider files inside (protected only by the directory):", {k.replace(pid, "<project>"): v for k, v in loose.items()}, "| log file outside:", oct(stat.S_IMODE(lf.stat().st_mode)))
        ctx.db.close()

with tempfile.TemporaryDirectory() as tmp:
    s, ctx, a = app_in(tmp)
    pid = a.post("/api/projects", json={"name": "p"}).json()["id"]
    H = b"<html><script>alert(1)</script></html>"
    for name, data in {"a.html": H, "a.svg": b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>', "a.xml": b"<?xml version='1.0'?><x/>", "gif-and-html.html": b"GIF89a" + H, "x.pdf": b"%PDF-1.4\n",
                       'na"me\r\nX-Injected: 1.txt': b"x", "../../etc/passwd": b"x"}.items():
        r = a.post("/api/files", files={"file": (name, data)}); f = r.json(); d = a.get(f"/api/files/{f['id']}/content")
        inline = d.headers["content-disposition"].startswith("inline")
        ok(d.headers["x-content-type-options"] == "nosniff" and (not inline and d.headers["content-type"] == "application/octet-stream" or inline and d.headers["content-type"].startswith("image/") and "svg" not in d.headers["content-type"])
           and "x-injected" not in d.headers, f"download of {name!r}", f"{d.headers['content-type']}; {d.headers['content-disposition'][:70]}")
    def z(entries, comp=zipfile.ZIP_DEFLATED):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w", comp) as zf:
            for n, data, mode in entries:
                i = zipfile.ZipInfo(n); i.external_attr = mode << 16; i.compress_type = comp; zf.writestr(i, data)
        return b.getvalue()
    F, L = stat.S_IFREG | 0o644, stat.S_IFLNK | 0o777
    for what, blob in {"../ in a name": z([("../../out.txt", b"x", F)]), "absolute name": z([("/tmp/airag-out.txt", b"x", F)]), "link": z([("l", b"/etc/passwd", L)]), "file through a link": z([("l", b"/tmp", L), ("l/out.txt", b"x", F)]),
                       "ratio 1000:1": z([("big", b"\0" * 60_000_000, F)]), "setuid": z([("s", b"x", stat.S_IFREG | 0o6755)]), ".git/config": z([(".git/config", b"[core]\n fsmonitor=x", F)])}.items():
        r = a.post(f"/api/projects/{pid}/archive/import", files={"file": ("x.zip", blob)}); root = s.workspaces_dir / pid
        esc = [p for p in root.rglob("*") if p.is_symlink() or p.is_file() and p.stat().st_mode & 0o6000] + [p for p in (Path("/tmp/airag-out.txt"), Path("/tmp/out.txt"), s.data_dir / "out.txt", s.workspaces_dir / "out.txt", root / "big", root / ".git" / "config") if p.exists()]
        ok(not esc, f"archive: {what}", f"{r.status_code} {r.text[:110]}")
    ok(a.post("/api/files", files={"file": ("big.bin", b"x" * (51 << 20))}).status_code == 413, "upload over 50 MB: 413")
    ok(a.post("/api/files", files={"file": ("big.bin", b"x" * (61 << 20))}).status_code == 413, "body over 60 MB: 413")
    ok(not list(s.tmp_dir.iterdir()) and len(list(s.uploads_dir.iterdir())) == 7, "nothing left in tmp/ and uploads/", (len(list(s.tmp_dir.iterdir())), len(list(s.uploads_dir.iterdir()))))
    # reader process
    import textwrap
    fake = Path(tmp) / "root"; (fake / "airag" / "retrieval").mkdir(parents=True)
    for p in ("airag/__init__.py", "airag/retrieval/__init__.py"): (fake / p).write_text("")
    def reader(code, **over):
        (fake / "airag/retrieval/parsers.py").write_text("def answer(a):\n" + textwrap.indent(code, "    "))
        import subprocess
        args = {"path": "x", "max_bytes": 1, "max_pdf_pages": 1, "time": 2, "memory": parsers.MEMORY, "root": str(fake), **over}
        t = time.time(); r = subprocess.run([sys.executable, "-I", "-c", parsers._CHILD, json.dumps(args)], input=b"", capture_output=True, timeout=20, check=False); return r, time.time() - t
    r, t = reader("while True: pass"); ok(r.returncode != 0 and t < 5, "reader: processor time is limited", f"{t:.1f} s, status {r.returncode}")
    r, t = reader("b = bytearray(2_000_000_000)"); ok(r.returncode != 0 and b"MemoryError" in r.stderr, "reader: memory is limited (1 GiB)")
    r, t = reader(f"open({str(Path(tmp) / 'written')!r}, 'w').write('x' * 10)"); w = Path(tmp) / "written"; ok(not w.exists() or not w.stat().st_size, "reader: cannot write into a file")
    r, t = reader("import os; print(sorted(os.listdir('/')) != [])"); print("INFO   reader can read files of the application's user (documented):", r.stdout.decode().strip())
    ctx.db.close()
print(bad, "deviation(s)")
