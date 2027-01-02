"""What a patch to several files costs: room on the disk, time and memory. Runs with the version before, too: copy this file to tests/ of that checkout.

    python tests/rc10d2c_patch_measure.py <empty directory> [rounds]

Invented contents; each operation of each round is a process of its own, so that its peak of memory can be told. Milliseconds are medians. Room is what the
files take that are not in the workspace (blocks; a file with several names counts once, and not at all if one of them is in the workspace).
Nothing else should run on the computer meanwhile."""

from __future__ import annotations

import errno
import json
import os
import resource
import shutil
import subprocess
import sys
import time
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests")]
SIZES = {"100 files of 8 kB": (100, 8_000), "20 files of 200 kB": (20, 200_000), "5 files of 4 MB": (5, 4_000_000)}


def room(data: Path) -> int:
    there = {p.stat().st_ino for p in (data / "workspaces").rglob("*") if p.is_file() and ".airag-patch-" not in str(p)}
    extra = {s.st_ino: s.st_blocks * 512 for d in ("patch-backups", "workspaces") for p in (data / d).rglob("*") if p.is_file() for s in [p.stat()]}
    return sum(n for ino, n in extra.items() if ino not in there)


def one(data: Path, what: str) -> None:
    """In a process of its own: prepares what has to be there before, and measures one operation."""
    from airag.workspace import patches, safefs
    from rc10d2c_crash import context

    ctx = context(data)
    service, out = patches.PatchService, {}
    pid, pt, u = ctx.db.one("SELECT project_id, id, 'u' FROM patches")
    prepare = service._prepare

    def timed(self: Any, *a: Any) -> None:
        t = time.perf_counter()
        prepare(self, *a)
        out["prepared"], out["room_prepared"] = (time.perf_counter() - t) * 1000, room(data)

    service._prepare = timed  # type: ignore[method-assign]
    sync = safefs.sync_dirs
    if what in ("rollback", "interrupt"):
        def fail(*_: Any) -> None:
            safefs.sync_dirs = sync
            out["from"] = time.perf_counter()
            raise OSError(errno.EIO, "synthetic")
        safefs.sync_dirs = fail
    if what == "interrupt":
        service._put_back = lambda self, root, b, files, *a: patches._Back(left=[f["path"] for f in files])  # type: ignore[method-assign]
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    start = time.perf_counter()
    try:
        {"undo": lambda: ctx.patches.revert(pid, pt, u), "recovery": ctx.patches.recover_on_startup}.get(what, lambda: ctx.patches.apply(pid, pt, u))()
    except patches.PatchError:
        assert what in ("rollback", "interrupt")
    out["ms"] = (time.perf_counter() - out.pop("from", start)) * 1000
    out["memory"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before
    out["room_after"] = room(data)
    status = ctx.db.scalar("SELECT status FROM patches")
    assert status in {"apply": ("applied",), "undo": ("reverted",), "interrupt": ("applying",)}.get(what, ("failed", "proposed")), status
    print(json.dumps(out))


def prepare(data: Path, n: int, size: int) -> None:
    from rc10d2c_crash import context

    ctx = context(data)
    u = ctx.auth.create_user("alice", "correct-horse-battery-staple", is_admin=True)
    pid = "p_" + "a" * 32
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, settings_json, created_at, updated_at) VALUES (?, ?, 'p', 'private', '{}', 1, 1)", (pid, u.id))
    line = "invented line of a file, as long as such lines often are\n"
    text = line * (size // len(line))
    for i in range(n):
        ctx.workspace.write(pid, f"d{i % 7}/f{i}.txt", f"{i}\n{text}")
    ctx.patches.propose(pid, {f"d{i % 7}/f{i}.txt": f"{i} new\n{text}" for i in range(n)}, title="t")


def main(base: Path, rounds: int) -> None:
    def run(data: Path, what: str) -> dict[str, float]:
        r = subprocess.run([sys.executable, __file__, str(data), what, "one"], capture_output=True, text=True, check=False)
        assert r.returncode == 0, r.stderr[-2000:]
        return dict(json.loads(r.stdout.splitlines()[-1]))

    for name, (n, size) in SIZES.items():
        template = base / "template"
        r = subprocess.run([sys.executable, __file__, str(template), f"{n},{size}", "prepare"], capture_output=True, text=True, check=False)
        assert r.returncode == 0, r.stderr[-2000:]
        found: dict[str, list[dict[str, float]]] = {}
        for _ in range(rounds):
            for first, then in (("apply", "undo"), ("rollback", ""), ("interrupt", "recovery")):
                data = base / "data"
                shutil.copytree(template, data)
                os.sync()
                for what in (first, then):
                    if what:
                        found.setdefault(what, []).append(run(data, what))
                shutil.rmtree(data)
        shutil.rmtree(template)
        del found["interrupt"]
        out = {"preparing ms": median(x["prepared"] for x in found["apply"]), "room when prepared MB": median(x["room_prepared"] for x in found["apply"]) / 1e6,
               "room after apply MB": median(x["room_after"] for x in found["apply"]) / 1e6, "room after undo MB": median(x["room_after"] for x in found["undo"]) / 1e6}
        out |= {f"{k} ms": median(x["ms"] for x in v) for k, v in found.items()} | {f"{k} memory MB": median(x["memory"] for x in v) / 1e3 for k, v in found.items()}
        print(name, json.dumps({k: round(v, 1) for k, v in out.items()}), flush=True)


if __name__ == "__main__":
    if sys.argv[-1] == "one":
        one(Path(sys.argv[1]), sys.argv[2])
    elif sys.argv[-1] == "prepare":
        prepare(Path(sys.argv[1]), *map(int, sys.argv[2].split(",")))
    else:
        main(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 7)
