"""Ends a restore, the undoing of one, and an upgrade at every single step, and looks at what the next start makes of it. Started by test_rc10d2b_crash.py:
python rc10d2b_crash.py <restore|undo|upgrade|fresh> <empty directory> [trials at once]. Prints one line of JSON. What a step is: see rc10d2a_crash.py.

After each: the data is completely that of before or completely that of after, what was decided and spent holds in both, the database is whole, the
operation can be repeated, and a second start changes nothing more. ``fresh`` is a restore on a machine that has nothing: there either no account exists, or each one waits, and
nothing leaves the own network (RC10D.3A). No power failure is simulated."""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SINCE = "scrypt$14$8$1$c2FsdHNhbHQ=$dGhlIHByZXNlbnQgcGFzc3dvcmQ="  # the password that alice has chosen since the backup
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests")]

from airag.config import load_settings  # noqa: E402
from airag.ops import backup, datadir, upgrade  # noqa: E402
from rc10d2a_crash import KILLED, end_at  # noqa: E402
from rc10d2b_tools import choose, cloud, counted, db, provider, put, setting, spent, used, world  # noqa: E402


def settings(data: Path) -> Any:
    return load_settings(env={"AIRAG_DATA_DIR": str(data), "AIRAG_ALLOWED_HOSTS": "testserver"})


def prepare(name: str, data: Path) -> None:
    if name == "upgrade":
        import sqlite3

        state = json.loads((ROOT / "tests" / "fixtures" / "rc5_data" / "state.json").read_text())
        for f, text in state["files"].items():
            (data / f).parent.mkdir(parents=True, exist_ok=True)
            (data / f).write_text(text)
        con = sqlite3.connect(data / "airag.db", isolation_level=None)
        con.executescript("\n".join(state["sql"]))
        con.close()
        return
    world(data)
    made = Path(backup.run_backup(settings(data))["path"])
    shutil.move(made, data.parent / "b.tar.gz")
    if name == "fresh":
        shutil.rmtree(data)
        data.mkdir()
        return
    db(data, "UPDATE projects SET name='worked on since'")
    for p in (data / "workspaces").rglob("main.py"):
        p.write_text("worked on since\n")
    if name == "undo":
        backup.restore_backup(data.parent / "b.tar.gz", data, force=True)
        datadir.finish_interrupted_restore(data)
    # decided since, in the data that is there now
    put(data, cloud(daily_budget_usd=1.0, approved_classifications=["public"]))
    choose(data, "this_computer")
    spent(data, 0.25, "late")
    used(data, 7)
    db(data, f"UPDATE users SET password_hash='{SINCE}', updated_at=5")  # and the clock was wrong  # noqa: S608


def operate(name: str, data: Path) -> None:
    if name in ("restore", "fresh"):
        backup.restore_backup(data.parent / "b.tar.gz", data, force=True)
    elif name == "undo":
        backup.undo_restore(data)
    else:
        upgrade.bring_up_to_date(settings(data))


def look(name: str, data: Path) -> tuple[str, ...]:
    """Each part that an operation exchanges: the database, and the files. They have to belong together."""
    if name == "upgrade":
        return (str(db(data, "SELECT MAX(version) FROM schema_migrations")[0][0]),)
    if name == "fresh" and not ((data / "airag.db").exists() and db(data, "SELECT 1 FROM sqlite_master WHERE name='projects'") and db(data, "SELECT 1 FROM projects")):
        return ("nothing", "nothing" if not list((data / "workspaces").rglob("main.py")) else "early")
    text = next((data / "workspaces").rglob("main.py")).read_text()
    return ("late" if db(data, "SELECT name FROM projects")[0][0] == "worked on since" else "early", "late" if text == "worked on since\n" else "early")


def safe_fresh(data: Path) -> list[str]:
    users = [r[0] for r in db(data, "SELECT password_hash FROM users")]
    return [x for x, wrong in (("an earlier password works", not all(h.startswith("held$") for h in users)), ("it may ask providers", bool(users) and setting(data, "recovery_hold") is None)) if wrong]


def safe(data: Path) -> list[str]:
    p, n = provider(data), counted(data)
    wrong = [f"{what}: {got}" for what, got, good in (
        ("offline mode", setting(data, "connections"), "this_computer"), ("may receive", p["approved"], ["public"]), ("budget", p["daily_budget_usd"], 1.0),
        ("spent", n["usd"], 0.75), ("records", n["records"], 2), ("requests", n["requests"], 7), ("searches", n["searches"], 7), ("held", setting(data, "recovery_hold"), None),
        ("password", db(data, "SELECT password_hash FROM users")[0][0], SINCE)) if got != good]
    return wrong


def start(data: Path) -> None:
    """What the server does before it opens the database."""
    datadir.finish_interrupted_restore(data)
    upgrade.bring_up_to_date(settings(data))


def check(name: str, data: Path, whole: set[tuple[str, ...]]) -> list[str]:
    wrong = []
    safe = safe_fresh if name == "fresh" else globals()["safe"]
    start(data)
    if (state := look(name, data)) not in whole:
        wrong.append(f"half done: {state}")
    if name != "upgrade":
        wrong += safe(data)
    elif not list((data / "backups").glob("airag-before-upgrade-*.tar.gz")):
        wrong.append("there is no way back")
    start(data)
    if look(name, data) != state:
        wrong.append("a second start changed it")
    if name != "upgrade":  # done or not, it can be done (again)
        operate("restore", data)
        start(data)
        if look(name, data) != ("early", "early"):
            wrong.append(f"cannot be repeated: {look(name, data)}")
        wrong += [f"after it was repeated: {x}" for x in safe(data)]
    else:
        backup.restore_backup(max((data / "backups").glob("airag-before-upgrade-*.tar.gz")), data.parent / "back")
        if look(name, data.parent / "back") != ("6",):
            wrong.append("the way back does not lead back")
    for sql, good in (("PRAGMA integrity_check", [("ok",)]), ("PRAGMA foreign_key_check", [])):
        if (found := db(data, sql)) != good:
            wrong.append(f"{sql}: {found}")
    # Long afterwards nothing of it lies about.
    old = time.time() - 7200
    for p in (*data.glob(".*"), *(data / "tmp").glob("*"), *(data / "backups").glob(".*")):
        if not p.is_symlink():
            os.utime(p, (old, old))
    datadir.remove_leftovers(data)
    if left := [p.name for p in (*data.glob(".restore-*"), *data.glob(".upgrade-*"), *(data / "tmp").glob(".airag-*"), *(data / "backups").glob(".airag-*"))]:
        wrong.append(f"left behind: {left}")
    return wrong


def child(work: Callable[[], Any]) -> int:
    if (pid := os.fork()) == 0:
        try:
            work()
        except BaseException:
            traceback.print_exc()
            os._exit(1)
        os._exit(0)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


def main(name: str, base: Path, at_once: int) -> None:
    template = base / "template"
    template.mkdir(parents=True)
    assert child(lambda: prepare(name, template / "data")) == 0

    def do(data: Path, step: int, report: Path) -> None:
        steps, counting = end_at(step)
        counting.append(True)
        operate(name, data)
        report.write_text(json.dumps([steps, look(name, data)]))
        os._exit(0)

    def trial(step: int) -> tuple[int, Any]:
        there, report = base / f"t{step}", base / f"report{step}"
        shutil.copytree(template, there, symlinks=True)
        code = child(lambda: do(there / "data", step, report))
        if step:
            assert child(lambda: report.write_text(json.dumps(check(name, there / "data", whole)))) == 0, f"step {step}"
        out = json.loads(report.read_text())
        shutil.rmtree(there)
        return code, out

    before = tuple(json.loads(_ask(lambda f: f.write_text(json.dumps(look(name, template / "data"))), base)))
    whole: set[tuple[str, ...]] = {before}
    code, (steps, after) = trial(0)
    assert code == 0 and steps and tuple(after) != before, "the operation itself works"
    whole.add(tuple(after))

    def some(part: int) -> None:
        wrong, killed = {}, 0
        for step in range(1 + part, len(steps) + 1, at_once):
            code, bad = trial(step)
            assert code in (KILLED, 0), (step, code)
            killed += code == KILLED
            if bad:
                wrong[f"{step} before: {steps[step - 1]}"] = bad
        (base / f"part{part}").write_text(json.dumps([killed, wrong]))

    pids = []
    for part in range(at_once):
        if (pid := os.fork()) == 0:
            try:
                some(part)
            except BaseException:
                traceback.print_exc()
                os._exit(1)
            os._exit(0)
        pids.append(pid)
    assert [os.waitstatus_to_exitcode(os.waitpid(p, 0)[1]) for p in pids] == [0] * at_once
    parts = [json.loads((base / f"part{p}").read_text()) for p in range(at_once)]
    print(json.dumps({"steps": len(steps), "killed": sum(p[0] for p in parts), "wrong": {k: v for p in parts for k, v in p[1].items()}}))


def _ask(work: Callable[[Path], Any], base: Path) -> str:
    out = base / "asked"
    assert child(lambda: work(out)) == 0
    return out.read_text()


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 1)
