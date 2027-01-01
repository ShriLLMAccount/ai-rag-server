"""Ends the application of a patch, its undoing, its taking back and its recovery at every single step, and looks at what the next start makes of it.
Started by test_rc10d2c_patches.py: python rc10d2c_crash.py <apply|undo|take back|recover> <empty directory> <one|two> [trials at once].
``two``: the workspace and the originals are on two file systems, as far as the program can tell (links and moves between them fail), so that
everything is copied. Prints one line of JSON. What a step is: see rc10d2a_crash.py. No power failure is simulated."""

from __future__ import annotations

import errno
import json
import os
import shutil
import sys
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "tests")]

from airag.config import load_settings  # noqa: E402
from airag.core.context import build_context  # noqa: E402
from airag.ops import datadir  # noqa: E402
from airag.workspace import patches, safefs  # noqa: E402
from airag.workspace.patches import PatchError  # noqa: E402
from rc10d2a_crash import KILLED, end_at  # noqa: E402
from rc10d2b_crash import child  # noqa: E402

BEFORE = {"run.sh": ("echo old\n", True), "a.py": ("a = 1\n", False), "gone/b.py": ("b = 1\n", False), "other.txt": ("not part of it\n", False)}
AFTER = {"run.sh": ("echo new\n", True), "a.py": ("a = 2\n", False), "n/m/new.py": ("n = 1\n", False), "other.txt": ("not part of it\n", False)}


def context(data: Path) -> Any:
    return build_context(load_settings(env={"AIRAG_DATA_DIR": str(data), "AIRAG_LOG_LEVEL": "CRITICAL", "AIRAG_ALLOWED_HOSTS": "testserver"}))


def files(data: Path) -> dict[str, tuple[str, bool]]:
    [root] = (data / "workspaces").iterdir()
    return {str(p.relative_to(root)): (p.read_text(), bool(p.stat().st_mode & 0o100)) for p in sorted(root.rglob("*")) if p.is_file()}


def two_file_systems() -> None:
    """Between the two halves there is no second name and no move; the kernel would say the same."""
    def far(a: Any, b: Any, kw: dict[str, Any]) -> bool:
        return ("patch-backups" in str(a)) != ("patch-backups" in str(b))

    for name in ("link", "rename"):
        def call(a: Any, b: Any, *, _real: Any = getattr(os, name), **kw: Any) -> Any:
            if far(a, b, kw):
                raise OSError(errno.EXDEV, "Invalid cross-device link")
            return _real(a, b, **kw)
        setattr(os, name, call)


def ids(ctx: Any) -> tuple[str, str, str]:
    r = ctx.db.one("SELECT id, project_id, status FROM patches")
    return r["project_id"], r["id"], r["status"]


def prepare(name: str, data: Path) -> None:
    ctx = context(data)
    u = ctx.auth.create_user("alice", "correct-horse-battery-staple", is_admin=True)
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, settings_json, created_at, updated_at) VALUES ('p_' || lower(hex(randomblob(16))), ?, 'p', 'private', '{}', 1, 1)", (u.id,))
    pid = ctx.db.scalar("SELECT id FROM projects")
    for path, (text, run) in BEFORE.items():
        ctx.workspace.write(pid, path, text)
        if run:
            (data / "workspaces" / pid / path).chmod(0o755)
    edits = {p: AFTER[p][0] if p in AFTER else None for p in {**BEFORE, **AFTER} if p != "other.txt"}
    pt = ctx.patches.propose(pid, edits, title="t")["id"]
    if name == "undo":
        ctx.patches.apply(pid, pt, u.id)
    if name == "recover":
        unable = patches.PatchService._put_back
        patches.PatchService._put_back = lambda self, root, bdir, f, p, r=None: patches._Back(left=[x["path"] for x in f])  # type: ignore[method-assign, assignment]
        fail_at_last(ctx)
        try:
            ctx.patches.apply(pid, pt, u.id)
        except PatchError:
            pass
        patches.PatchService._put_back = unable  # type: ignore[method-assign]
        assert ids(ctx)[2] == "applying" and files(data) == AFTER
    ctx.db.close()


def fail_at_last(ctx: Any) -> None:
    """After all files were written the database does not take it that they were."""
    real = safefs.sync_dirs
    def once(*a: Any) -> None:
        safefs.sync_dirs = real
        raise OSError(errno.EIO, "synthetic")
    safefs.sync_dirs = once


def operate(name: str, ctx: Any) -> None:
    pid, pt, _ = ids(ctx)
    if name == "recover":
        ctx.patches.recover_on_startup()
    elif name == "undo":
        ctx.patches.revert(pid, pt, "u")
    else:
        if name == "take back":
            fail_at_last(ctx)
        try:
            ctx.patches.apply(pid, pt, "u")
        except PatchError:
            assert name == "take back"


def check(name: str, data: Path, touched: bool) -> list[str]:
    wrong: list[str] = []
    mine = files(data)
    if touched and "a.py" in mine:  # somebody has worked on one file before the server was started again
        [root] = (data / "workspaces").iterdir()
        (root / "a.py").write_text("mine since\n")
    ctx = context(data)
    ctx.patches.recover_on_startup()
    datadir.remove_half_written(data, time.time() + 60)  # as at every start
    pid, pt, status = ids(ctx)
    now = files(data)
    if touched:
        if now.get("a.py") != ("mine since\n", False):
            wrong.append(f"the work of a user is gone: {now.get('a.py')}")
        now.pop("a.py", None)
    def same(x: dict[str, Any]) -> bool:
        return now == {k: v for k, v in x.items() if not (touched and k == "a.py")}

    good = {"proposed": BEFORE, "failed": BEFORE, "reverted": BEFORE, "applied": AFTER}
    if name == "undo" and status == "applied":
        if not touched:
            operate("undo", ctx)
            if files(data) != BEFORE:
                wrong.append(f"the undo cannot be finished: {files(data)}")
        elif not (same(AFTER) or same(BEFORE) or set(now.items()) <= set(AFTER.items()) | set(BEFORE.items())):
            wrong.append(f"files of no side: {now}")
    elif status not in good or not same(good[status]):
        wrong.append(f"{status}, and the files: {now}")
    kept = (data / "patch-backups" / pt).exists()
    if kept and status == "reverted" and pt in ctx.known_files()[1]:
        wrong.append("the clean-up will never remove the originals, which nobody needs any more")
    if not kept and status == "applied" and name != "undo":
        wrong.append("applied, and there is no way back")
    if ctx.patches.recover_on_startup() != 0 and ctx.patches.unfinished():
        wrong.append("a second start finds work again and again")
    if not touched and status in ("failed", "reverted"):  # the same can be asked for again
        again = ctx.patches.propose(pid, {p: AFTER[p][0] if p in AFTER else None for p in {**BEFORE, **AFTER} if p != "other.txt"}, title="again")["id"]
        ctx.patches.apply(pid, again, "u")
        if files(data) != AFTER:
            wrong.append("cannot be applied any more")
    if touched and status == "failed" and name != "undo" and (found := ctx.db.scalar("SELECT error FROM patches WHERE id=?", (pt,))) and "a.py" not in found \
            and mine.get("a.py") == AFTER["a.py"]:
        wrong.append(f"the file that was not put back is not named: {found}")
    ctx.db.close()
    return wrong


def main(name: str, base: Path, disks: str, at_once: int) -> None:
    template = base / "template"
    template.mkdir(parents=True)
    if disks == "two":
        two_file_systems()
    assert child(lambda: prepare(name, template / "data")) == 0

    def do(data: Path, step: int, report: Path) -> None:
        steps, counting = end_at(step)
        ctx = context(data)
        counting.append(True)
        operate(name, ctx)
        report.write_text(json.dumps([steps]))
        os._exit(0)

    def trial(step: int, touched: bool = False) -> tuple[int, Any]:
        there, report = base / f"t{step}{touched}", base / f"report{step}{touched}"
        shutil.copytree(template, there, symlinks=True)
        code = child(lambda: do(there / "data", step, report))
        if step:
            assert child(lambda: report.write_text(json.dumps(check(name, there / "data", touched)))) == 0, f"step {step}"
        out = json.loads(report.read_text())
        shutil.rmtree(there)
        return code, out

    _, [steps] = trial(0)

    def some(part: int) -> None:
        wrong, killed = {}, 0
        for step in range(1 + part, len(steps) + 1, at_once):
            for touched in (False, True):
                code, bad = trial(step, touched)
                assert code == KILLED, (step, code)
                killed += 1
                if bad:
                    wrong[f"{step}{' touched' if touched else ''}, before: {steps[step - 1]}"] = bad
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


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 1)
