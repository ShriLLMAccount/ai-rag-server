"""Do the tests of RC10D.2B notice when the code is wrong? Each entry puts one mistake into a copy of the repository and runs the tests that should fail.

    python tests/rc10d2b_mutations.py [--at-once 3] [--only 3,7] [--work DIR]

Not part of the test run: it takes some minutes. The result is in docs/rc10d2b/REMEDIATION_REPORT.md. The repository itself is not touched."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPS = "backend/airag/ops"
# what is wrong, file, what is replaced, by what, tests (of test_rc10d2b_*.py)
MUTATIONS: list[tuple[str, str, str, str, str]] = [
    ("only the size of an upload is compared", f"{OPS}/backup.py", 'or (re.fullmatch(r"[0-9a-f]{64}", str(digest)) and found[1] != digest)', "", "integrity"),
    ("the result of a check holds for another file with the same name", f"{OPS}/backup.py", "holds = check is not None and file == identity(st)", "holds = check is not None", "integrity"),
    ("a manifest that knows less is believed", f"{OPS}/backup.py", "missing = max(len(lost), known if isinstance(known, int) else 0)", "missing = known if isinstance(known, int) else len(lost)", "integrity"),
    ("backups with another name are not listed", f"{OPS}/backup.py", "not (m or (_IMPORTABLE.fullmatch(p.name) and _begins_like_one(p)))", "not m", "integrity"),
    ("prune counts a damaged archive as one that is kept", f"{OPS}/backup.py", "            out.damaged.append(name)\n            continue\n", "            out.names.add(name)\n            number += 1\n            continue\n", "integrity"),
    ("a recovery point is used again without a look", f"{OPS}/upgrade.py", "(found := _still_good(settings, last, version))", "(found := {\"missing\": 0, \"damaged\": 0, \"problems\": []})", "upgrade"),
    ("an incomplete recovery point permits an upgrade", f"{OPS}/upgrade.py", "if (kept[\"missing\"] or kept[\"damaged\"]) and not accept_incomplete:", "if False:", "upgrade"),
    ("the rehearsal does not look at the files", f"{OPS}/upgrade.py", "if lacking and not accept_incomplete:", "if False:", "upgrade"),
    ("a newer schema can come back", f"{OPS}/schema.py", '    if st["state"] == "newer":\n', '    if st["state"] == "never":\n', "upgrade"),
    ("a changed migration is not noticed", f"{OPS}/schema.py", "if other := [v for v, c in applied.items() if sums[v] != c]:", "if other := []:", "upgrade"),
    ("the coming permissions are taken as they are", f"{OPS}/policy.py", "            if p == c or (key in was and was[key] == p):", "            if True:", "policy"),
    ("what the backup had instead is forgotten", f"{OPS}/policy.py", "(key in was and was[key] == p)", "False", "policy"),
    ("use is added instead of compared", f"{OPS}/policy.py", '"{c} = max({c}, excluded.{c})"', '"{c} = {c} + excluded.{c}"', "policy"),
    ("use is not taken over", f"{OPS}/policy.py", "    for t, key in COUNTERS.items():\n        if t not in there:", "    for t, key in COUNTERS.items():\n        if t:", "policy"),
    ("what is not known is zero", f"{OPS}/restored.py", "        if unknown:\n            policy.hold(new, unknown)", "        if unknown:\n            pass", "policy"),
    ("a hold does not stop anything", "backend/airag/core/connections.py", '"own_network" if self.held() else "normal", key', '"normal", key', "policy"),
    ("a clock that was set back is not noticed", f"{OPS}/restored.py", "    if policy.clock_is_behind(new):", "    if False:", "policy"),
    ("reconciling can lower what is recorded", f"{OPS}/reconcile.py", "            if n < have:", "            if False:", "policy"),
    ("undoing a restore keeps the sessions", f"{OPS}/backup.py", "            restored.prepare(coming, archive=before.name, created=\"\", undone=True)\n", "", "policy"),
    ("undoing a restore takes nothing over", f"{OPS}/backup.py", 'out["carried_over"] = restored.carry_over(present, coming, aside=aside.name, back_from=before.name)', 'out["carried_over"] = []', "policy crash"),
    ("an exchange that was interrupted is not finished by the next start", f"{OPS}/datadir.py", "def finish_interrupted_restore(data_dir: Path) -> bool:\n",
     "def finish_interrupted_restore(data_dir: Path) -> bool:\n    return False\n\n\ndef _was(data_dir: Path) -> bool:\n", "crash"),
    ("a signal is not noticed", "backend/airag/cli.py", "    for n in there:\n        signal.signal(n, stop)\n", "", "confidentiality"),
    ("a directory with an unpacked copy is not locked", f"{OPS}/datadir.py", "                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n            yield Path(tmp)", "                pass\n            yield Path(tmp)", "confidentiality"),
    ("a part of an export stays", "airagctl", "    UNFINISHED=$to.part", "    : $to.part", "confidentiality"),
    ("a rollback does not ask whether a reconciliation is owed", "airagctl", "waits=$(airag reconcile --json 2>/dev/null) || waits=", "waits=", "airagctl"),
    ("the way back is looked for after the application was stopped", "airagctl", "    # Everything that can be found out before the application is stopped: a rollback that cannot be finished must not begin.\n",
     "    compose stop\n", "airagctl"),
    ("the backup in the record is taken without a check", "airagctl", '        way_back "$before" "$point"\n', "        POINT=$point\n", "airagctl"),
    # of the review
    ("incomplete ones together count as a complete one", f"{OPS}/backup.py", "        if number >= keep and complete and not wanted:", "        if number >= keep and not wanted:", "review"),
    ("one that this version cannot use counts as complete", f"{OPS}/backup.py", "not complete and seen.usable and seen.lacks == set()", "not complete and seen.lacks == set()", "review"),
    ("one without the files of projects counts as complete", f"{OPS}/backup.py", "    elif projects and lacks is not None:", "    elif False:", "review"),
    ("an older archive that cannot tell is believed", f"{OPS}/backup.py", '*info["lacking"], *info["unclear"]}', '*info["lacking"]}', "review"),
    ("on a full disk it is guessed", f"{OPS}/backup.py", "if isinstance(lacking, list) and isinstance(number, int) else None", "if isinstance(lacking, list) and isinstance(number, int) else set()", "review"),
    ("only size and time say which file was checked", f"{OPS}/backup.py", "return [st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino]", "return [st.st_size, st.st_mtime_ns, 0, 0]", "review"),
    ("a record that does not say of which file is believed", f"{OPS}/backup.py", "holds = check is not None and file == identity(st)", "holds = check is not None and (file or []) == identity(st)[:len(file or [])]", "review"),
    ("a check counts for the file that is there when it ends", f"{OPS}/backup.py", '            new["file"] = seen\n', "            pass\n", "review"),
    ("a changed backup counts as the last one", f"{OPS}/checks.py", "(*bad, *unseen, *changed)", "(*bad, *unseen)", "review"),
    ("one day to come is not noticed", f"{OPS}/policy.py", "    there, day = tables(conn), today()\n", "    there, day = tables(conn), today(1)\n", "review"),
    ("a limit begins anew when the clock is set back", "backend/airag/providers/registry.py", '" WHERE provider_id = ? AND day >= ?"', '" WHERE provider_id = ? AND day = ?"', "review"),
    ("the questions of a day begin anew", "backend/airag/research/service.py", "WHERE service_id = ? AND day >= ?", "WHERE service_id = ? AND day = ?", "review"),
    ("reconciling counts what lies ahead twice", f"{OPS}/reconcile.py", "(name, policy.today(), int(n) - have)", "(name, policy.today(), int(n))", "review"),
    ("an earlier password comes back", f"{OPS}/restored.py", "    if n := policy.sign_in(old, new, same=same, base=base, undone=bool(back_from)):", "    if n := 0:", "review"),
    ("a password is taken from an account with the same name", f"{OPS}/policy.py", "good = p is not None and passwords.readable(p[1]) and not", "good = p is not None and not", "review"),
    ("a damaged table of accounts is believed", f"{OPS}/policy.py", 'undamaged = str(old.execute("PRAGMA integrity_check(users)").fetchone()[0]) == "ok"', "undamaged = True", "review"),
    ("undoing takes the older password", f"{OPS}/policy.py", "p[1] if good and p[2] >= at else mine)", "p[1] if good else mine)", "review"),
    ("a damaged backup is exported", "airagctl", '>/dev/null || die "the backup cannot be used, so it is not copied"', '>/dev/null || true', "confidentiality"),
    ("a test leaves a connection open", "tests/integration/test_rc9_late_review.py", "contextlib.closing(sqlite3.connect(other)) as db, db:", "sqlite3.connect(other) as db:", "connections"),
]


def trial(n: int, work: Path) -> tuple[int, str, str, float]:
    what, file, old, new, tests = MUTATIONS[n]
    there, start = work / f"m{n}", time.monotonic()
    shutil.copytree(ROOT, there, symlinks=True, ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", "node_modules", ".pytest_cache"))
    try:
        p = there / file
        text = p.read_text(encoding="utf-8")
        if text.count(old) != 1:
            return n, "NOT APPLIED", f"found {text.count(old)} times", 0.0
        p.write_text(text.replace(old, new), encoding="utf-8")
        files = [f"tests/{'unit' if t == 'connections' else 'integration'}/test_rc10d2b_{t}.py" for t in tests.split()]
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--basetemp", str(work / f"t{n}"), *files], cwd=there, capture_output=True, text=True, check=False)
        failed = [x.split("::")[1].split(" ")[0] for x in r.stdout.splitlines() if x.startswith("FAILED")]
        return n, "noticed" if r.returncode == 1 and failed else "NOT NOTICED", ", ".join(failed) or r.stdout[-300:], time.monotonic() - start
    finally:
        shutil.rmtree(there, ignore_errors=True)
        shutil.rmtree(work / f"t{n}", ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--at-once", type=int, default=3)
    ap.add_argument("--only", default="")
    ap.add_argument("--work", type=Path)
    args = ap.parse_args()
    if args.work:
        args.work.mkdir(parents=True, exist_ok=True)
    which = [int(x) for x in args.only.split(",")] if args.only else list(range(len(MUTATIONS)))
    bad = 0
    with tempfile.TemporaryDirectory(dir=args.work) as tmp, ThreadPoolExecutor(args.at_once) as pool:
        for n, result, detail, seconds in pool.map(lambda n: trial(n, Path(tmp)), which):
            bad += result != "noticed"
            print(f"{n:2} {result}: {MUTATIONS[n][0]} ({seconds:.0f} s): {detail}", flush=True)
    print(f"{len(which) - bad} of {len(which)} noticed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
