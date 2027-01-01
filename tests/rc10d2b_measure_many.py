"""What many backups cost: to list them, to ask for the state of the installation, and to delete old ones. Compared with another version, in turn, each step in a process of its own.

    python tests/rc10d2b_measure_many.py <checkout of the other version> <empty directory> [rounds]        Linux; about a minute with three rounds

The data has ten uploads of 5 MB. Its one archive is there many times under the names of other days (hard links); prune runs dry, which reads the same."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
NUMBERS = (10, 100, 400)
STEPS = {"list": "the list", "preflight": "the state of the installation", "prune": "prune to 7, the newest is complete", "incomplete": "prune to 7, the 20 newest are incomplete"}


def child(tree: Path, step: str, data: Path) -> None:
    sys.path[:0] = [str(tree / "backend")]
    from airag.config import load_settings
    from airag.ops import backup, checks

    s = load_settings(env={"AIRAG_DATA_DIR": str(data)})
    begin = time.perf_counter()
    if step == "list":
        backup.list_backups(s.backups_dir)
    elif step == "preflight":
        checks.preflight(s)
    else:
        backup.prune_backups(s, 7, dry_run=True)
    print(json.dumps([time.perf_counter() - begin, int(re.search(r"VmHWM:\s+(\d+)", Path("/proc/self/status").read_text())[1]) / 1024]))


def stock(tree: Path, data: Path, complete: Path, lacking: Path, n: int, bad: int) -> None:
    """``n`` backups as the version in ``tree`` has made them: with its note of a check for each."""
    shutil.rmtree(data / "backups")
    (data / "backups").mkdir()
    for i in range(n):
        day = time.strftime("%Y%m%dT000000Z", time.gmtime(1_700_000_000 + i * 86400))
        os.link(lacking if i >= n - bad else complete, data / "backups" / f"airag-backup-{day}.tar.gz")
    code = ("import sys, json; sys.path.insert(0, sys.argv[1]); from pathlib import Path; from airag.config import load_settings; from airag.ops import backup\n"
            "s = load_settings(env={'AIRAG_DATA_DIR': sys.argv[2]})\n"
            "for p in sorted(s.backups_dir.iterdir()): backup.note_check(s, p.name, True, info={'state': 'complete', 'missing': 0, 'damaged': 0})")
    subprocess.run([sys.executable, "-c", code, str(tree / "backend"), str(data)], check=True)


def main() -> None:
    other, work, rounds = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), int(sys.argv[3]) if len(sys.argv) > 3 else 3
    sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests")]
    from airag.config import load_settings
    from airag.ops.backup import create_backup
    from rc10d2b_measure import make
    from rc10d2b_tools import db

    data = work / "data"
    make(data, "large")
    db(data, "DELETE FROM files WHERE id >= 'f_0000000000000000000000000000000a' AND id < 'f_00000000000000000000000000000030'")
    for p in (data / "uploads").glob("f_000000000000000000000000000000[12]?.bin"):
        p.unlink()
    s = load_settings(env={"AIRAG_DATA_DIR": str(data)})
    complete = create_backup(s, work / "complete.tar.gz")
    next((data / "uploads").glob("f_0*9.bin")).unlink()
    lacking = create_backup(s, work / "lacking.tar.gz")
    print(f"archive: {complete.stat().st_size / 1e6:.0f} MB. Median of {rounds} (fastest to slowest), highest memory of the process\n\n| | backups | other version | this one | memory |\n|---|---|---|---|---|")
    for step, name in STEPS.items():
        for n in NUMBERS:
            if step in ("prune", "incomplete") and n > 100:
                continue
            found: dict[Path, list[list[float]]] = {other: [], ROOT: []}
            for tree in found:
                stock(tree, data, complete, lacking, n, 0 if step != "incomplete" else min(20, n - 1))
                for _ in range(rounds):
                    out = subprocess.run([sys.executable, __file__, "child", str(tree), step, str(data)], check=True, capture_output=True, text=True, env=dict(os.environ))
                    found[tree].append(json.loads(out.stdout))
            cells = [f"{median(t):.3f} s ({min(t):.3f} to {max(t):.3f})" for t in ([r[0] for r in f] for f in found.values())]
            print(f"| {name} | {n} | {cells[0]} | {cells[1]} | {' / '.join(f'{max(r[1] for r in f):.0f}' for f in found.values())} MB |", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "child":
        child(Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
    else:
        main()
