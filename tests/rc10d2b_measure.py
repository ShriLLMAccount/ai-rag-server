"""What recovery costs, compared with another version on the same data, in turn and each step in a process of its own.

    python tests/rc10d2b_measure.py <checkout of the other version> <empty directory> [rounds]        Linux; about ten minutes with five rounds

Two installations with invented content: "many small" has 6,000 files of a project and 2,000 uploads of about 4 KB, "large" has 40 uploads of 5 MB. Measured are
the time of the step alone, the highest memory of its process, and how much less was free on the disk at the worst moment."""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STEPS = ["backup", "verify", "restore", "rehearse an upgrade", "upgrade", "use a recovery point again"]
SQL = "CREATE TABLE invented_for_measuring (x);"


def make(data: Path, kind: str) -> None:
    from integration.test_rc7_data_safety import fill
    from rc10d2b_tools import db

    fill(data)
    rnd, user = random.Random(7), db(data, "SELECT id FROM users")[0][0]
    workspace = next((data / "workspaces").iterdir())
    small = kind == "many small"
    for i in range(6_000 if small else 0):
        f = workspace / f"d{i % 60}" / f"f{i}.txt"
        f.parent.mkdir(exist_ok=True)
        f.write_text(f"{i} {rnd.random()}\n" * rnd.randint(5, 60))
    rows = []
    for i in range(2_000 if small else 40):
        raw = (rnd.randbytes(2048) + b"text " * 400) if small else rnd.randbytes(5_000_000)
        name = f"f_{i:032x}"
        (data / "uploads" / f"{name}.bin").write_bytes(raw)
        rows.append((name, user, len(raw), hashlib.sha256(raw).hexdigest(), f"{name}.bin"))
    db(data, *(("INSERT INTO files(id, owner_id, filename, size, sha256, storage_name, created_at) VALUES (?,?,'n',?,?,?,1)", r) for r in rows))


def child(tree: Path, step: str, data: Path) -> None:
    """In a process of its own, with the code of ``tree``."""
    sys.path[:0] = [str(tree / "backend"), str(tree / "tests")]
    from airag.config import load_settings
    from airag.db import migrate
    from airag.ops import backup, upgrade

    s = load_settings(env={"AIRAG_DATA_DIR": str(data)})
    every = migrate.available_migrations()
    if "upgrade" in step or "recovery" in step:
        more = [*every, (every[-1][0] + 1, "9999_measure", SQL)]
        migrate.available_migrations = upgrade.available_migrations = lambda: more
    before = None
    if step in ("verify", "restore"):
        before = Path(backup.run_backup(s)["path"])
    if step == "use a recovery point again":
        good = upgrade.os.replace

        def broken(src: Any, dst: Any) -> None:
            if str(dst).endswith("airag.db"):
                raise OSError(5, "the attempt before")
            good(src, dst)

        upgrade.os.replace = broken
        try:
            upgrade.bring_up_to_date(s)
        except upgrade.UpgradeError:
            pass
        upgrade.os.replace = good
    os.sync()
    free, worst, done = [shutil.disk_usage(data).free], [0], threading.Event()

    def watch() -> None:
        while not done.wait(0.01):
            worst[0] = max(worst[0], free[0] - shutil.disk_usage(data).free)

    threading.Thread(target=watch, daemon=True).start()
    Path("/proc/self/clear_refs").write_text("5")  # the highest memory from here on. ru_maxrss would also have that of the process that started this one
    t = time.perf_counter()
    if step == "backup":
        backup.run_backup(s)
    elif step == "verify":
        backup.verify_backup(before, scratch=s.tmp_dir)  # type: ignore[arg-type]
    elif step == "restore":
        backup.restore_backup(before, data, force=True)  # type: ignore[arg-type]
    elif step.startswith("rehearse"):
        upgrade.rehearse(s)
    else:
        upgrade.bring_up_to_date(s)
    took = time.perf_counter() - t
    done.set()
    print(json.dumps([took, int(Path("/proc/self/status").read_text().split("VmHWM:")[1].split()[0]) / 1024, worst[0] / 1e6]))


def main(other: Path, base: Path, rounds: int) -> None:
    out = {}
    for kind in ("many small", "large"):
        template = base / kind.replace(" ", "-")
        make(template, kind)
        found: dict[tuple[str, str], list[list[float]]] = {}
        for n in range(rounds):
            for step in STEPS:
                for name, tree in (("before", other), ("now", ROOT))[:: 1 if n % 2 else -1]:
                    data = base / "trial"
                    subprocess.run(["cp", "-a", str(template), str(data)], check=True)
                    r = subprocess.run([sys.executable, __file__, "child", str(tree), step, str(data)], capture_output=True, text=True, check=False)
                    if r.returncode:
                        raise SystemExit(r.stderr[-2000:])
                    found.setdefault((step, name), []).append(json.loads(r.stdout.splitlines()[-1]))
                    shutil.rmtree(data)
        for step in STEPS:
            out[f"{kind}: {step}"] = {name: {"s": round(median(x[0] for x in rs), 2), "from-to": [round(min(x[0] for x in rs), 2), round(max(x[0] for x in rs), 2)],
                                             "peak MB": round(median(x[1] for x in rs)), "disk MB": round(median(x[2] for x in rs))}
                                      for name in ("before", "now") for rs in [found[step, name]]}
            print(json.dumps({f"{kind}: {step}": out[f"{kind}: {step}"]}), flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "child":
        child(Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
    else:
        sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests")]
        main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), int(sys.argv[3]) if len(sys.argv) > 3 else 5)
