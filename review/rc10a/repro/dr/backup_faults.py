"""Damage and interruption of backups and restores, through the command line of the application (`python -m airag.cli`).

Reusable check, demonstrates no known defect: every line should say PASS.
  * an archive that is cut off or has a flipped bit is refused, or (harmless header byte) restores the same data
  * a backup that is killed (SIGKILL) at any file-system step leaves nothing that is listed as a backup
  * a restore / undo-restore over existing data that is killed at any step leaves, after the next command, exactly the old or exactly the new data

Run: AIRAG_SRC=/path/to/checkout python backup_faults.py [number of damaged archives, default 60]
Needs the Python packages of requirements.lock. Uses only a temporary directory.
"""
import hashlib, os, random, shutil, sqlite3, subprocess, sys, tempfile
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next(p for p in Path(__file__).resolve().parents if (p / "backend/airag").is_dir()))
# Kills the process at the N-th call of a function that changes the file system.
KILLER = r'''
import os, signal, sys, shutil
left = [int(sys.argv.pop(1))]
def wrap(mod, name):
    real = getattr(mod, name)
    def f(*a, **k):
        left[0] -= 1
        if left[0] == 0: os.kill(os.getpid(), signal.SIGKILL)
        return real(*a, **k)
    setattr(mod, name, f)
for n in ("replace", "mkdir", "unlink", "sync", "fsync", "symlink", "utime", "rmdir"): wrap(os, n)
wrap(shutil, "rmtree")
from airag.cli import main
sys.exit(main(sys.argv[1:]))
'''

def airag(data, *args, kill=0, stdin=None):
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC / "backend"), "AIRAG_DATA_DIR": str(data), "PYTHONDONTWRITEBYTECODE": "1"}
    cmd = [sys.executable, "-c", KILLER, str(kill), *args] if kill else [sys.executable, "-m", "airag.cli", *args]
    return subprocess.run(cmd, env=env, input=stdin, capture_output=True, text=True)

def content(data):
    c = sqlite3.connect(f"file:{data}/airag.db?mode=ro", uri=True)
    rows = [c.execute(f"SELECT {q} ORDER BY 1").fetchall() for q in ("username, password_hash FROM users", "id, name FROM projects", "id, sha256 FROM files")]
    ok = c.execute("PRAGMA integrity_check").fetchone()[0]
    c.close()
    files = sorted((str(p.relative_to(data)), hashlib.sha256(p.read_bytes()).hexdigest()) for t in ("uploads", "workspaces", "patch-backups")
                   for p in (data / t).rglob("*") if p.is_file())
    return repr((rows, ok, files))

def make(data, n, user):
    airag(data, "user", "create", "--admin", user, "--password-stdin", stdin=f"synthetic-{user}-password\n")
    c = sqlite3.connect(data / "airag.db")
    c.row_factory = sqlite3.Row
    owner = c.execute("SELECT id FROM users").fetchone()[0]
    sys.path.insert(0, str(SRC / "backend"))
    from airag.config import load_settings
    from airag.core.context import build_context
    c.close()
    ctx = build_context(load_settings({"AIRAG_DATA_DIR": str(data)}))
    from airag.db import now
    pid = "p_" + hashlib.md5(user.encode()).hexdigest()
    cols = {r[1]: r for r in ctx.db.conn.execute("PRAGMA table_info(projects)")}
    row = {"id": pid, "owner_id": owner, "name": f"project of {user}", "created_at": now(), "updated_at": now()}
    row |= {k: "private" for k in cols if k == "classification"}
    with ctx.db.tx() as t:
        t.execute(f"INSERT INTO projects({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    for i in range(n):
        ctx.workspace.write(pid, f"dir{i % 3}/file{i}.txt", f"{user} {i}\n" * 50)
    ctx.db.close()

bad = 0
def say(ok, text):
    global bad
    bad += not ok
    print(("PASS   " if ok else "DEFECT ") + text)

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    a, b = tmp / "a", tmp / "b"
    make(a, 9, "alice"); make(b, 5, "bob")
    r = airag(a, "backup", "create"); assert r.returncode == 0, r.stderr
    good = next((a / "backups").glob("*.tar.gz")); raw = good.read_bytes(); reference = content(a)
    rnd, n = random.Random(5), int(sys.argv[1]) if len(sys.argv) > 1 else 60
    refused = same = wrong = tb = 0
    for i in range(n):
        x = tmp / "bad.tar.gz"
        if i % 4 == 0: x.write_bytes(raw[:rnd.randrange(len(raw))])
        else:
            p = rnd.randrange(12 if i % 10 == 1 else len(raw)); x.write_bytes(raw[:p] + bytes([raw[p] ^ (1 << rnd.randrange(8))]) + raw[p + 1:])
        t = tmp / "target"; shutil.rmtree(t, ignore_errors=True)
        r = airag(t, "backup", "restore", str(x))
        tb += "Traceback" in r.stderr
        if r.returncode: refused += 1; wrong += t.exists() and any(t.iterdir())
        elif content(t) == reference: same += 1
        else: wrong += 1
    say(not wrong and not tb, f"damaged archives: {refused} of {n} refused leaving nothing behind, {same} restored the same data, {wrong} wrong, {tb} tracebacks")

    k = kills = wrong = 0
    while True:
        k += 1
        d = tmp / "k"; shutil.rmtree(d, ignore_errors=True); shutil.copytree(a, d, symlinks=True); shutil.rmtree(d / "backups")
        r = airag(d, "backup", "create", kill=k)
        if r.returncode == 0: break
        kills += 1
        names = airag(d, "backup", "list").stdout
        if "airag-backup-" in names and airag(d, "backup", "verify", names.split()[0]).returncode: wrong += 1
        r = airag(d, "backup", "create"); wrong += r.returncode != 0 or content(d) != reference
        airag(d, "cleanup"); wrong += any(d.glob("backups/*.partial"))
    say(not wrong, f"backup killed at each of {kills} steps: {wrong} left a damaged backup, blocked the next one, or left rests after a clean-up")

    old = content(b)
    for verb, args in (("restore", ("restore", str(good), "--force")), ("undo-restore", ("undo-restore",))):
        k = kills = wrong = olds = news = 0
        start = tmp / "start"; shutil.rmtree(start, ignore_errors=True); shutil.copytree(b, start, symlinks=True)
        if verb == "undo-restore": assert airag(start, "backup", "restore", str(good), "--force").returncode == 0
        before = content(start); after = reference if verb == "restore" else old
        while True:
            k += 1
            d = tmp / "k"; shutil.rmtree(d, ignore_errors=True); shutil.copytree(start, d, symlinks=True)
            r = airag(d, "backup", *args, kill=k)
            if r.returncode == 0: break
            kills += 1
            if airag(d, "status").returncode: wrong += 1; continue
            now_ = content(d)
            olds += now_ == before; news += now_ == after; wrong += now_ not in (before, after)
        say(not wrong and content(d) == after, f"{verb} killed at each of {kills} steps: {olds} times the old data, {news} times the new, {wrong} times neither")
sys.exit(bool(bad))
