"""Demonstrates two existing defects of RC9 (DEFECT lines are expected on the unmodified source):
  1. `airag backup undo-restore` brings back data of a NEWER schema without a word, although `backup restore` refuses the same data.
     (With ./airagctl this happens after `rollback`, whose output recommends undo-restore: the old version then restarts for ever.)
  2. a backup that is imported under another file name (allowed) is not listed, not counted as a backup and never pruned.

Run: AIRAG_SRC=/path/to/checkout python recovery_defects.py      (needs the packages of requirements.lock; temporary directory only)
"""
import json, os, shutil, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next(p for p in Path(__file__).resolve().parents if (p / "backend/airag").is_dir()))

def airag(data, *args, stdin=None):
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC / "backend"), "AIRAG_DATA_DIR": str(data), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, "-m", "airag.cli", *args], env=env, input=stdin, capture_output=True, text=True)

def say(ok, text):
    global bad
    bad += not ok
    print(("PASS   " if ok else "DEFECT ") + text)

bad = 0
with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp) / "data"
    assert airag(d, "user", "create", "--admin", "alice", "--password-stdin", stdin="synthetic-alice-password\n").returncode == 0
    assert airag(d, "backup", "create").returncode == 0
    old = airag(d, "backup", "list").stdout.split()[0]
    # The data goes on under a newer version: one more migration. (Stands for: data of RC9, seen by RC8.)
    c = sqlite3.connect(d / "airag.db")
    cols = [r[1] for r in c.execute("PRAGMA table_info(schema_migrations)")]
    row = dict(zip(cols, c.execute("SELECT * FROM schema_migrations ORDER BY version DESC").fetchone(), strict=True))
    newest = row["version"]; row["version"] = newest + 1; row["name"] = "9999_future.sql"
    row = {k: v for k, v in row.items() if k in cols}
    c.execute(f"INSERT INTO schema_migrations({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values())); c.commit(); c.close()
    r = airag(d, "backup", "restore", old, "--force"); assert r.returncode == 0, r.stderr      # what a rollback does
    assert airag(d, "status").returncode == 0
    dry = airag(d, "backup", "undo-restore", "--dry-run")
    r = airag(d, "backup", "undo-restore")
    st = airag(d, "status")
    say(r.returncode != 0 or st.returncode == 0,
        f"undo-restore: dry run rc={dry.returncode}, mentions the version: {'newer' in dry.stdout + dry.stderr}; done rc={r.returncode}; afterwards the application says: {st.stderr.strip()[:110]!r}")
    r = airag(d, "backup", "undo-restore"); say(airag(d, "status").returncode == 0, "a second undo-restore repairs it; nothing is lost")

    e = Path(tmp) / "new"
    airag(e, "user", "create", "--admin", "alice", "--password-stdin", stdin="synthetic-alice-password\n")
    with open(d / "backups" / old, "rb") as fh:
        env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC / "backend"), "AIRAG_DATA_DIR": str(e)}
        r = subprocess.run([sys.executable, "-m", "airag.cli", "backup", "import", "from-old-laptop.tar.gz"], env=env, stdin=fh, capture_output=True, text=True)
    listed = airag(e, "backup", "list").stdout.strip()
    warn = [x for x in airag(e, "preflight").stdout.splitlines() if " backup:" in x]
    pruned = airag(e, "backup", "prune", "--keep", "1").stdout
    say("from-old-laptop" in listed, f"imported: {r.stdout.strip()!r}; list: {'no backups' if 'no backups' in listed else listed!r}; preflight: {warn}; still on the disk: {[p.name for p in (e / 'backups').iterdir()]}")
sys.exit(bool(bad))
