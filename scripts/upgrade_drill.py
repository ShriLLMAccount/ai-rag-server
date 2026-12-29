#!/usr/bin/env python3
"""Upgrades that go wrong, with real containers: nothing may be lost, and the way back has to work.

    python scripts/upgrade_drill.py --old airag:rc5 --new airag:local --work /tmp/upgrade [--json out.json]

``--old`` is an older version, best one with another database schema. The new version is refused for its configuration and for lack of
space, is killed again and again in the middle of an upgrade, does not start, and is installed and removed again.
Needs Docker and root (it mounts a small file system in memory for the full disk).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import migration_drill as drill
from migration_drill import MEASURED, PASSWORDS, RESULTS, Host, check, good, sh, timed

LOOK = r'''
import hashlib, json, os, sqlite3
c = sqlite3.connect("/data/airag.db", timeout=30)
out = {"schema": c.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], "integrity": c.execute("PRAGMA integrity_check").fetchone()[0]}
for t, columns in {"users": "id, username, password_hash", "projects": "id, name", "messages": "id, role, content", "chunks": "id, text", "files": "id, filename, sha256"}.items():
    out[t] = hashlib.sha256(repr(c.execute(f"SELECT {columns} FROM {t} ORDER BY id").fetchall()).encode()).hexdigest()[:16]
out["files_on_disk"] = sorted((os.path.relpath(os.path.join(r, f), "/data"), os.path.getsize(os.path.join(r, f))) for top in ("uploads", "workspaces") for r, _, fs in os.walk("/data/" + top) for f in fs)
print(json.dumps(out))
'''


def look(h: Host) -> dict[str, Any]:
    """The data, seen by a container of its own: the application may not be running."""
    r = sh("docker", "run", "--rm", "-i", "--user", str(h.uid), "-v", f"{h.data}:/data", "--entrypoint", "python", "--network", "none", h.image, "-", stdin=LOOK)
    return dict(json.loads(r.stdout))


def content(seen: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in seen.items() if k != "schema"}


def version(h: Host) -> str:
    r = drill.httpx.get(f"http://127.0.0.1:{h.port}/healthz", trust_env=False, timeout=10)
    return str(r.json()["version"]) if r.status_code == 200 else ""


def started(h: Host) -> str:
    return h.compose("ps", "-q", "app").stdout.strip()


def fill(h: Host) -> None:
    h.airag("user", "create", "--admin", "alice", "--password-stdin", stdin=PASSWORDS["alice"] + "\n")
    c = h.login("alice")
    for n in range(3):
        pid = good(c.post("/api/projects", json={"name": f"project {n}"}))["id"]
        for m in range(4):
            text = f"# Note {m}\n\n" + "The harbor lantern is made of copper. " * 40
            good(c.put(f"/api/projects/{pid}/files/content", json={"path": f"docs/note-{m}.md", "content": text}))
        good(c.post("/api/files", data={"project_id": pid, "kind": "document"}, files={"file": (f"upload-{n}.md", text.encode(), "text/markdown")}))
        conv = good(c.post("/api/conversations", json={"title": "synthetic", "project_id": pid}))["id"]
        with c.stream("POST", f"/api/conversations/{conv}/messages", json={"content": "What is the lantern made of?", "provider_id": "simulated", "model": "sim-small"}) as r:
            r.read()


def processes() -> dict[int, tuple[str, int]]:
    """State and parent of every process."""
    found = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        with contextlib.suppress(OSError):
            state, parent = stat.read_text().rpartition(")")[2].split()[:2]
            found[int(stat.parent.name)] = state, int(parent)
    return found


def cut_off(p: subprocess.Popen[str]) -> str:
    """SIGKILL for the script and for everything that it started, also for what has a session of its own. All are stopped first:
    what is started while the others are being killed would live on, and hold the lock of airagctl until it has finished."""
    doomed: set[int] = set()
    more = {p.pid}
    while more:
        for pid in more:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGSTOP)
        doomed |= more
        more = {pid for pid, (_, parent) in processes().items() if parent in doomed} - doomed
    for pid in doomed:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)
    said = p.communicate()[0]
    until = time.monotonic() + 30
    while any(state not in "ZX" for pid, (state, _) in processes().items() if pid in doomed):
        if time.monotonic() > until:
            raise SystemExit("processes of the killed upgrade are still there after 30 seconds")
        time.sleep(0.01)
    return said


def hung_up(h: Host, after_s: float) -> tuple[int, bool]:
    """The upgrade, with the signal that a dropped connection sends to everything that was started from it. Its result, and whether
    it had begun: while the machine is still being looked at, the upgrade ends with the connection, and nothing has changed."""
    p = subprocess.Popen(["./airagctl", "--yes", "upgrade", "--no-build"], cwd=h.dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, text=True)
    time.sleep(after_s)
    os.killpg(p.pid, signal.SIGHUP)
    said = [x for x in p.communicate()[0].splitlines() if x.startswith(("==", "Upgraded", "error"))]
    print("\n".join("      | " + x for x in said))
    return p.returncode, bool(said)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--old", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("--work", type=Path, required=True, help="an empty or new directory")
    ap.add_argument("--kills", type=int, default=10)
    ap.add_argument("--port", type=int, default=18300)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    work: Path = args.work.resolve()
    if work.exists() and any(work.iterdir()):
        raise SystemExit(f"{work} is not empty")
    work.mkdir(parents=True, exist_ok=True)
    drill.RUN = work.name.lower()
    small, h = work / "small", None
    begin = time.monotonic()
    try:
        # A disk of its own, in memory: large enough for the installation, and later filled up.
        small.mkdir()
        sh("mount", "-t", "tmpfs", "-o", "size=1400m,mode=755", "tmpfs", small)
        h = Host(work, "U", args.old, port=args.port, uid=1000, data=small / "data", init=["--profile", "minimal", "--memory", "1g"])
        env, new = h.dir / ".env", f"airag-new:{h.project}"
        h.ctl("start")
        fill(h)
        before, old = look(h), version(h)
        print(f"      from {old}, schema {before['schema']}")

        def fresh() -> None:
            sh("docker", "tag", args.new, new)

        def untouched(name: str, was: str) -> None:
            check(f"{name}: the old version runs on in the same container", started(h) == was and version(h) == old, version(h))
            check(f"{name}: the data is as before", look(h) == before)

        # 1. configuration that the new version does not accept
        fresh()
        was, text = started(h), env.read_text()
        env.write_text(text + "AIRAG_RETRIEVAL__VECTOR_CACHE_MB=plenty\n")
        r = h.ctl("upgrade", "--no-build", ok=False)
        check("invalid setting: the upgrade is refused and says so", r.returncode == 1 and "vector_cache_mb" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr)
        env.write_text(text)
        untouched("invalid setting", was)

        # 2. too little space
        ballast = small / "ballast"
        free = shutil.disk_usage(small).free
        with ballast.open("wb") as fh:
            os.posix_fallocate(fh.fileno(), 0, free - 60 * 1024**2)
        r = h.ctl("upgrade", "--no-build", ok=False)
        check("full disk: the upgrade is refused and says so", r.returncode == 1 and "MB free" in r.stdout + r.stderr, r.stdout + r.stderr)
        untouched("full disk", was)
        ballast.unlink()

        # 3. a new version that does not start
        sh("docker", "build", "-q", "-t", f"{h.project}:broken", "-", stdin=f"FROM {args.new}\nENTRYPOINT [\"sh\", \"-c\", \"[ \\\"$1\\\" != serve ] || exit 3; exec airag \\\"$@\\\"\", \"sh\"]\n")
        sh("docker", "tag", f"{h.project}:broken", new)
        r = timed("a version that does not start: upgrade and return (s)", lambda: h.ctl("upgrade", "--no-build", ok=False))
        check("broken version: the upgrade says that it was undone", r.returncode == 1 and "was undone" in r.stdout + r.stderr, r.stdout + r.stderr)
        check("broken version: the old one runs again", version(h) == old, version(h))
        now = look(h)
        check("broken version: data and schema are as before", now == before, now)
        sh("docker", "image", "rm", "-f", f"{h.project}:broken", ok=False)

        # 4. killed at any moment. The state before is copied, so that every attempt begins at the same point.
        h.ctl("stop")
        copy = small / "copy"
        shutil.copytree(h.data, copy, symlinks=True)
        sh("chown", "-R", "--reference", h.data, copy)
        fresh()
        whole = timed("upgrade without an interruption (s)", lambda: h.ctl("upgrade", "--no-build"))
        after = look(h)
        check("upgrade: content is the same, schema is new", content(after) == content(before) and version(h) != old, whole.stdout)
        length, moments, continued = MEASURED["upgrade without an interruption (s)"], [], 0

        def old_again() -> None:
            h.compose("down", "--timeout", "2")
            shutil.rmtree(h.data)
            shutil.copytree(copy, h.data, symlinks=True)
            sh("chown", "-R", "--reference", copy, h.data)
            shutil.rmtree(h.dir / ".airagctl", ignore_errors=True)
            sh("docker", "tag", args.old, h.image)
            fresh()
            h.ctl("start")

        for n in range(args.kills):
            old_again()
            wait = length * (n + 0.5) / args.kills
            p = subprocess.Popen(["./airagctl", "--yes", "upgrade", "--no-build"], cwd=h.dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, text=True)
            time.sleep(wait)
            said = cut_off(p)
            for cid in sh("docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={h.project}").stdout.split():
                sh("docker", "kill", cid, ok=False)  # as if the machine had gone
            step = [line for line in said.splitlines() if line.startswith("==")][-1:] or ["== before the first step"]
            moments.append(f"{wait:.1f} s: {step[0][3:]}")
            if n % 2:  # half of the time the person just starts the application, half of the time they repeat the upgrade
                r = h.ctl("start", ok=False)
            else:
                r = h.ctl("upgrade", "--no-build", ok=False)
            continued += "interrupted" in r.stdout
            now = look(h)
            check(f"killed after {wait:.1f} s ({step[0][3:]}), then {'start' if n % 2 else 'upgrade'}: it runs, with all data", r.returncode == 0 and version(h) and content(now) == content(before), r.stdout + r.stderr)
            if version(h) != old:
                r = h.ctl("rollback", ok=False)
                now = look(h)
                check("      and the way back leads to the old version with all data", r.returncode == 0 and version(h) == old and now == before, f"{r.stdout}{r.stderr} {version(h)} {now['schema']}")
        for n in range(args.kills // 2):
            old_again()
            wait = length * (n + 0.5) / (args.kills // 2)
            r, begun = hung_up(h, wait)
            now = look(h)
            if begun:
                check(f"connection lost after {wait:.1f} s: the upgrade is finished all the same", r == 0 and version(h) not in ("", old) and content(now) == content(before), r)
            else:
                check(f"connection lost after {wait:.1f} s, before the first step: the old version runs, nothing has changed", r == -signal.SIGHUP and version(h) == old and now == before, r)
        MEASURED["killed at"] = moments
        MEASURED["interrupted upgrades that were continued"] = continued

        # 5. work after the upgrade, then back
        old_again()
        h.ctl("upgrade", "--no-build")
        c = h.login("alice")
        good(c.post("/api/projects", json={"name": "made after the upgrade"}))
        r = timed("rollback (s)", lambda: h.ctl("rollback"))
        now = look(h)
        same_schema = after["schema"] == before["schema"]
        names = {p["name"] for p in good(h.login("alice").get("/api/projects"))}
        check("rollback: the old version runs and the user can sign in", version(h) == old)
        check("rollback: " + ("later work stays, the schema did not change" if same_schema else "the data from before the upgrade"),
              ("made after the upgrade" in names) == same_schema and now["schema"] == before["schema"], names)
        if not same_schema:
            check("rollback: later work was moved aside, not deleted", any(p.name.startswith("pre-restore-") for p in h.data.iterdir()))
        r = h.ctl("rollback", ok=False)
        check("a second rollback is refused", r.returncode == 1 and "already" in r.stderr, r.stderr)

        # 6. what people do: build before the upgrade, upgrade twice, lose the connection, use the old version again
        h.ctl("backup")
        sh("docker", "tag", args.new, h.image)  # as ./airagctl build does; the container is still the old one
        fresh()
        r, _ = timed("upgrade while the connection drops (s)", lambda: hung_up(h, 3.0))
        check("connection lost during the upgrade: it is finished all the same", r == 0 and version(h) not in ("", old), r)
        fresh()
        r = h.ctl("upgrade", "--no-build")
        check("the same upgrade once more: nothing to do", "already" in r.stdout, r.stdout + r.stderr)
        p = subprocess.Popen(["./airagctl", "--yes", "rollback"], cwd=h.dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, text=True)
        while "Container" not in (line := p.stdout.readline()) or "Start" not in line:  # type: ignore[union-attr]
            if not line:
                break
        cut_off(p)
        r = h.ctl("rollback", ok=False)
        now = look(h)
        check("a rollback that was killed at the start of the old version is completed by a second one",
              r.returncode == 0 and version(h) == old and now["schema"] == before["schema"], r.stdout + r.stderr)
        h.ctl("backup")
        name = sorted(p.name for p in (h.data / "backups").iterdir() if p.name.startswith("airag-backup-"))[-1]
        good(h.login("alice").post("/api/projects", json={"name": "made after the backup"}))
        r = h.ctl("restore", name, ok=False)
        names = {p["name"] for p in good(h.login("alice").get("/api/projects"))}
        check("this airagctl backs up and restores the old version too", r.returncode == 0 and "made after the backup" not in names and version(h) == old, r.stdout + r.stderr)
        r = h.ctl("prune", "3", ok=False)
        check("and says what the old version cannot do", r.returncode == 1 and "older than this script" in r.stderr, r.stderr)
        check("nothing temporary is left", not [p.name for p in h.data.iterdir() if p.name.startswith((".upgrade-", ".restore-"))], list(h.data.iterdir()))
    finally:
        if h is not None:
            h.remove()
        sh("umount", small, ok=False)
    failed = [r for r in RESULTS if not r["ok"]]
    print(json.dumps(MEASURED, indent=2))
    print(f"{len(RESULTS) - len(failed)} of {len(RESULTS)} checks passed in {time.monotonic() - begin:.0f} s")
    if args.json:
        args.json.write_text(json.dumps({"checks": RESULTS, "measured": MEASURED, "old": args.old, "new": args.new}, indent=1))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
