"""What somebody else does to the files of a project while a patch or an archive is applied, taken back, recovered or undone, and through which file
that gets lost. Somebody else: an editor, a command, another program. It knows nothing of the locks of this application.

Nothing here depends on time: the other one acts at a chosen step of the application, in the same thread. ``test_defect_…``: fails on 40b56b4, the
first submission of RC10D.2C (findings SR-1, SR-2 and SR-3, docs/rc10d2c/FINDINGS.md)."""

from __future__ import annotations

import errno
import io
import json
import os
import stat
import subprocess
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from airag.workspace import safefs

ROOT = Path(__file__).resolve().parents[2]
A, B, C = "a.py", "d/b.py", "z.py"
MOVES = ("put", "take", "delete")  # everything by which the application gives a file its place, or takes it away


def ok(r: Any) -> Any:
    assert r.status_code < 300, r.text
    return r.json()


def save(p: Path, text: str) -> None:
    """As most editors do it: a new file takes the place of the old one."""
    p.parent.mkdir(parents=True, exist_ok=True)
    beside = p.with_name(f"{p.name}~")
    beside.write_text(text)
    os.replace(beside, p)


def write_into(p: Path, text: str) -> None:
    """As some others do it: it stays the same file."""
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def read(p: Path) -> str | None:
    return p.read_text() if p.exists() else None


class Project:
    def __init__(self, client: Any, ctx: Any, files: dict[str, str]) -> None:
        self.client, self.ctx = client, ctx
        self.pid = ok(client.post("/api/projects", json={"name": "p"}))["id"]
        self.root, self.url = ctx.settings.workspaces_dir / self.pid, f"/api/projects/{self.pid}"
        for path, text in files.items():
            ok(client.put(f"{self.url}/files/content", json={"path": path, "content": text}))
        self.id = ""

    def propose(self, edits: dict[str, str | None]) -> Project:
        self.id = ok(self.client.post(f"{self.url}/patches", json={"edits": edits}))["id"]
        return self

    def apply(self) -> Any:
        return self.client.post(f"{self.url}/patches/{self.id}/decision", json={"approve": True})

    def revert(self) -> Any:
        return self.client.post(f"{self.url}/patches/{self.id}/revert")

    @property
    def patch(self) -> Any:
        return ok(self.client.get(f"{self.url}/patches/{self.id}"))

    @property
    def folder(self) -> Path:
        return Path(self.ctx.settings.patch_backups_dir / self.id)

    def __getitem__(self, path: str) -> str | None:
        return read(self.root / path)

    def kept(self) -> list[str]:
        """What the server has kept for somebody, wherever that lies."""
        return [p.read_text() for d in (self.folder, self.ctx.settings.workspaces_dir / f".airag-patch-{self.id}") for p in sorted(d.glob("*.kept-*"))]


FILES = {A: "a = 1\n", B: "b = 1\n", C: "c = 1\n"}


@pytest.fixture(params=["as it is", "no exchange", "no exchange and no second names"])
def project(app_ctx: Any, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Project:
    """Also on a file system that cannot do all that is needed in one step. Simulated, with the errors of the kernel."""
    if request.param != "as it is":
        def not_here(*_: Any) -> None:
            raise OSError(errno.EINVAL, "Invalid argument")
        monkeypatch.setattr(safefs, "_renameat2", not_here, raising=False)
    if "names" in request.param:
        def no_link(*_: Any, **__: Any) -> None:
            raise OSError(errno.EPERM, "Operation not permitted")
        monkeypatch.setattr(os, "link", no_link)
    return Project(*app_ctx, files=FILES)


def act(mp: pytest.MonkeyPatch, path: str, do: Callable[[], Any], *, after: bool = False, nth: int = 1) -> list[str]:
    """``do`` right before the application moves the file at ``path`` for the nth time, or right after that: later than any look at it before."""
    seen: list[str] = []

    def wrap(real: Callable[..., Any]) -> Callable[..., Any]:
        def call(root: str, rel: str, *a: Any, **kw: Any) -> Any:
            hit = rel == path and len(seen) == nth - 1
            if rel == path:
                seen.append(rel)
            if hit and not after:
                do()
            out = real(root, rel, *a, **kw)
            if hit and after:
                do()
            return out
        return call

    for name in MOVES:
        if hasattr(safefs, name):
            mp.setattr(safefs, name, wrap(getattr(safefs, name)))
    return seen


def fail_at_the_end(mp: pytest.MonkeyPatch, do: Callable[[], Any] = lambda: None) -> None:
    """All files have their place, and then it goes wrong."""
    real = safefs.sync_dirs

    def once(*a: Any) -> None:
        mp.setattr(safefs, "sync_dirs", real)
        do()
        raise OSError(errno.EIO, "Input/output error")
    mp.setattr(safefs, "sync_dirs", once)


# -- SR-1: an undo and the work of somebody else --------------------------------------------------------------------
HOW = {"saved": save, "written into": write_into}


@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize("at", [A, B, C])
@pytest.mark.parametrize("op", ["modified", "created", "deleted"])
def test_defect_an_undo_does_not_replace_what_is_saved_meanwhile(project: Project, monkeypatch: pytest.MonkeyPatch, op: str, at: str, how: str) -> None:
    """The first, the middle and the last file; changed, made and deleted by the patch."""
    after = {A: "a = 2\n", B: "b = 2\n", C: "c = 2\n"}
    edits: dict[str, str | None] = dict(after)
    if op == "created":
        (project.root / at).unlink()
    if op == "deleted":
        edits[at] = None
    project.propose(edits)
    ok(project.apply())
    with monkeypatch.context() as mp:
        seen = act(mp, at, lambda: HOW[how](project.root / at, "my own work\n"))
        r = project.revert()
    assert seen and project[at] == "my own work\n"
    others = [p for p in (A, B, C) if p != at]
    assert r.status_code == 409 and at in r.json()["detail"] and project.patch["status"] == "applied", r.text
    if at == A:
        assert r.json()["outcome"] == "rejected" and "Nothing was changed" in r.json()["detail"]
    else:
        assert r.json()["outcome"] == "partial" and r.json()["files"] == {"as_before": others[:[A, B, C].index(at)], "still_changed": others[[A, B, C].index(at):], "edited_since": [at]}
        assert at in project.patch["error"] and A in project.patch["error"]
    for p in others:
        assert project[p] == (FILES[p] if at != A and p in r.json()["files"]["as_before"] else after[p])
    for _ in range(2):  # asked again, and after a start: it still does not touch it
        assert project.revert().status_code == 409 and project[at] == "my own work\n"
        project.ctx.patches.recover_on_startup()
        assert project[at] == "my own work\n"
    if op == "deleted":
        (project.root / at).unlink()
    else:
        save(project.root / at, after[at])
    ok(project.revert())  # as the patch left it, and now it can be undone: the originals were still there
    assert {p: project[p] for p in FILES} == {**FILES, **({at: None} if op == "created" else {})} and not project.folder.exists()


@pytest.mark.parametrize("op", ["modified", "created"])
def test_defect_an_undo_does_not_bring_back_what_somebody_deletes_meanwhile(project: Project, monkeypatch: pytest.MonkeyPatch, op: str) -> None:
    if op == "created":
        (project.root / B).unlink()
    project.propose({A: "a = 2\n", B: "b = 2\n"})
    ok(project.apply())
    with monkeypatch.context() as mp:
        act(mp, B, (project.root / B).unlink)
        r = project.revert()
    assert project[B] is None and r.status_code == 409 and r.json()["files"] == {"as_before": [A], "still_changed": [], "edited_since": [B]}
    if op == "created":
        ok(project.revert())  # it is gone, as it was before the patch
        assert project.patch["status"] == "reverted"


def test_defect_what_is_written_into_a_file_of_the_patch_while_it_is_undone_stays(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody has it open, and writes after it was taken away: that is newer than the original."""
    project.propose({A: "a = 2\n", B: "b = 2\n"})
    ok(project.apply())
    with (project.root / A).open("a") as fh, monkeypatch.context() as mp:
        act(mp, B, lambda: (fh.write("and more\n"), fh.flush()))
        r = project.revert()
    assert r.status_code == 409 and r.json()["files"]["edited_since"] == [A] and project[A] == "a = 2\nand more\n" and project[B] == FILES[B]


# -- SR-2: whose file is it? ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("at", [A, B, C])
@pytest.mark.parametrize("how", HOW)
def test_defect_a_file_that_somebody_makes_with_the_same_content_stays(project: Project, monkeypatch: pytest.MonkeyPatch, at: str, how: str) -> None:
    """The first, the middle and the last file of a patch. The patch had not made it, so taking the patch back does not remove it."""
    (project.root / at).unlink()
    project.propose({A: "a = 2\n", B: "b = 2\n", C: "c = 2\n"})
    with monkeypatch.context() as mp:
        act(mp, at, lambda: HOW[how](project.root / at, f"{at.split('/')[-1][0]} = 2\n"))
        r = project.apply()
    assert r.status_code == 409 and "nothing was written" in r.json()["detail"] and project.patch["status"] == "stale"
    assert {p: project[p] for p in FILES} == {**FILES, at: f"{at.split('/')[-1][0]} = 2\n"} and not project.folder.exists()


@pytest.mark.parametrize("at", [A, B, C])
@pytest.mark.parametrize("how", HOW)
def test_defect_an_edit_that_happens_to_be_the_same_stays(project: Project, monkeypatch: pytest.MonkeyPatch, at: str, how: str) -> None:
    same = f"{at.split('/')[-1][0]} = 2\n"
    project.propose({A: "a = 2\n", B: "b = 2\n", C: "c = 2\n"})
    with monkeypatch.context() as mp:
        act(mp, at, lambda: HOW[how](project.root / at, same))
        r = project.apply()
    assert r.status_code == 409 and project.patch["status"] == "stale" and {p: project[p] for p in FILES} == {**FILES, at: same}


@pytest.mark.parametrize("at", [A, B, C])
def test_defect_work_saved_at_the_last_moment_is_not_replaced(project: Project, monkeypatch: pytest.MonkeyPatch, at: str) -> None:
    project.propose({A: "a = 2\n", B: "b = 2\n", C: "c = 2\n"})
    with monkeypatch.context() as mp:
        act(mp, at, lambda: save(project.root / at, "my own work\n"))
        r = project.apply()
    assert r.status_code == 409 and project.patch["status"] == "stale" and {p: project[p] for p in FILES} == {**FILES, at: "my own work\n"}


@pytest.mark.parametrize("at", [A, B, C])
@pytest.mark.parametrize("op", ["modified", "deleted"])
def test_defect_what_somebody_deletes_stays_deleted(project: Project, monkeypatch: pytest.MonkeyPatch, at: str, op: str) -> None:
    """Before the patch comes to it, and after its failure."""
    edits: dict[str, str | None] = {A: "a = 2\n", B: "b = 2\n", C: "c = 2\n"}
    if op == "deleted":
        edits[at] = None
    project.propose(edits)
    with monkeypatch.context() as mp:
        act(mp, at, (project.root / at).unlink)
        r = project.apply()
    assert r.status_code == 409 and {p: project[p] for p in FILES} == {**FILES, at: None}
    save(project.root / at, FILES[at])
    project.propose({**edits, at: "x = 2\n"})
    with monkeypatch.context() as mp:
        fail_at_the_end(mp, (project.root / at).unlink)
        r = project.apply()
    assert r.status_code == 500 and r.json()["files"]["edited_since"] == [at] and {p: project[p] for p in FILES} == {**FILES, at: None}
    assert at in project.patch["error"] and project.patch["status"] == "failed"


@pytest.mark.parametrize("at", [A, B, C])
@pytest.mark.parametrize("op", ["modified", "created"])
def test_defect_a_file_of_the_patch_that_somebody_has_replaced_is_not_taken_back(app_ctx: Any, monkeypatch: pytest.MonkeyPatch, at: str, op: str) -> None:
    """The same content, but another file: somebody has saved it. (Without second names a new file can get the number of the old one; see the limits.)"""
    project = Project(*app_ctx, files=FILES)
    if op == "created":
        (project.root / at).unlink()
    after = {A: "a = 2\n", B: "b = 2\n", C: "c = 2\n"}
    project.propose(after)
    with monkeypatch.context() as mp:
        fail_at_the_end(mp, lambda: save(project.root / at, after[at]))
        r = project.apply()
    assert r.status_code == 500 and r.json()["outcome"] == "partial" and r.json()["files"]["edited_since"] == [at], r.text
    assert {p: project[p] for p in FILES} == {**FILES, at: after[at]} and project.patch["status"] == "failed"
    if op == "modified":
        assert FILES[at] in [p.read_text() for p in project.folder.iterdir()], "the original is kept"


@pytest.mark.parametrize("op", ["modified", "created"])
def test_defect_taking_back_does_not_replace_what_is_saved_meanwhile(project: Project, monkeypatch: pytest.MonkeyPatch, op: str) -> None:
    """After every look at it, and right before it is moved."""
    if op == "created":
        (project.root / B).unlink()
    project.propose({A: "a = 2\n", B: "b = 2\n"})
    with monkeypatch.context() as mp:
        seen = act(mp, B, lambda: save(project.root / B, "my own work\n"), nth=2)
        fail_at_the_end(mp)
        r = project.apply()
    assert len(seen) >= 2 and project[B] == "my own work\n" and project[A] == FILES[A]
    assert r.json()["outcome"] == "partial" and r.json()["files"]["edited_since"] == [B] and project.patch["status"] == "failed"
    project.ctx.patches.recover_on_startup()
    assert project[B] == "my own work\n"


def test_a_failed_patch_can_be_proposed_and_applied_again(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    edits: dict[str, str | None] = {A: "a = 2\n", B: None, "new/n.py": "n\n"}
    project.propose(edits)
    with monkeypatch.context() as mp:
        fail_at_the_end(mp)
        assert project.apply().status_code == 503
    assert project.patch["status"] == "proposed" and {p: project[p] for p in FILES} == FILES and not (project.root / "new").exists() and not project.folder.exists()
    project.propose(edits)
    ok(project.apply())
    assert (project[A], project[B], project["new/n.py"]) == ("a = 2\n", None, "n\n")
    ok(project.revert())
    assert {p: project[p] for p in FILES} == FILES


@pytest.mark.parametrize("disks", ["one", "two"])
@pytest.mark.parametrize("operation", ["apply", "undo", "take back", "recover"])
def test_defect_after_an_end_at_any_step_the_files_of_somebody_else_are_told_apart(tmp_path: Path, operation: str, disks: str) -> None:
    """The process is ended for real, at every step. Before the next start, somebody has made by hand what the patch had not done yet, or saved its files
    again, or deleted them. All of these are still there afterwards, and are still the same files."""
    r = subprocess.run([sys.executable, str(ROOT / "tests" / "rc10d2c_crash.py"), operation, str(tmp_path / "x"), disks, "2", "independent"],
                       capture_output=True, text=True, timeout=300, check=False)
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.splitlines()[-1])
    assert out["wrong"] == {} and out["steps"] >= 10 and out["killed"] == 3 * out["steps"], out


class Ended(BaseException):
    """The process is ended here: nothing of the application catches this. (What it does in ``finally`` is not done by a real end; it touches no file.)"""


def end_at(mp: pytest.MonkeyPatch, step: int) -> list[str]:
    """Right after this change of a name, counted from the first one."""
    seen: list[str] = []

    def wrap(name: str, real: Callable[..., Any]) -> Callable[..., Any]:
        def call(*a: Any, **kw: Any) -> Any:
            out = real(*a, **kw)
            seen.append(name)
            if len(seen) == step:
                raise Ended
            return out
        return call

    for name in ("rename", "replace", "link", "unlink"):
        mp.setattr(os, name, wrap(name, getattr(os, name)))
    if hasattr(safefs, "_renameat2"):
        mp.setattr(safefs, "_renameat2", wrap("_renameat2", safefs._renameat2))
    return seen


@pytest.mark.parametrize("op", ["modified", "created", "deleted"])
@pytest.mark.parametrize("during", ["applying", "taking back", "undoing"])
def test_defect_an_end_between_moving_and_looking_loses_nothing(project: Project, monkeypatch: pytest.MonkeyPatch, during: str, op: str) -> None:
    """Somebody saves right before a file is moved, and the process ends before it has looked at what it has moved: at every step from there on."""
    step = 0
    while True:
        step += 1
        for p in (A, B):
            save(project.root / p, FILES[p])
        if op == "created":
            (project.root / B).unlink()
        project.propose({A: "a = 2\n", B: None if op == "deleted" else "b = 2\n"})
        if during == "undoing":
            project.ctx.patches.apply(project.pid, project.id, "u")
        work = f"my own work {step}\n"
        ended, steps = False, []
        with monkeypatch.context() as mp:
            def then(mp: pytest.MonkeyPatch = mp, work: str = work, step: int = step, steps: list[Any] = steps) -> None:
                save(project.root / B, work)
                steps.append(end_at(mp, step))

            act(mp, B, then, nth=2 if during == "taking back" else 1)
            if during == "taking back":
                fail_at_the_end(mp)
            try:
                (project.ctx.patches.revert if during == "undoing" else project.ctx.patches.apply)(project.pid, project.id, "u")
            except Ended:
                ended = True
            except Exception:
                pass
        for _ in range(2):
            project.ctx.patches.recover_on_startup()
        assert steps and project[B] == work, (step, steps, project[B], project.kept(), project.patch)
        assert project[A] in (FILES[A], "a = 2\n") and project.patch["status"] != "applying"
        if during != "undoing":
            assert project[A] == FILES[A]
        if not ended:
            break
    assert step > 1


@pytest.mark.parametrize("how", ["a new file with the number of the original", "into the file that is there"])
@pytest.mark.parametrize("op", ["modified", "created", "deleted"])
@pytest.mark.parametrize("during", ["applying", "taking back", "undoing"])
def test_what_is_saved_after_the_end_is_the_newest(project: Project, monkeypatch: pytest.MonkeyPatch, during: str, op: str, how: str) -> None:
    """As before, and then somebody saves once more before the next start. File systems give the number of a file that is gone to a new one, so the newest
    version can have the number that the original had: GitHub met that by chance, here it is arranged."""
    step, met = 0, 0
    while True:
        step += 1
        for p in (A, B):
            save(project.root / p, FILES[p])
        if op == "created":
            (project.root / B).unlink()
        project.propose({A: "a = 2\n", B: None if op == "deleted" else "b = 2\n"})
        if during == "undoing":
            project.ctx.patches.apply(project.pid, project.id, "u")
        first, second, ended = f"first version {step}\n", f"second version {step}\n", False
        with monkeypatch.context() as mp:
            act(mp, B, lambda mp=mp, first=first, step=step: (save(project.root / B, first), end_at(mp, step)), nth=2 if during == "taking back" else 1)  # type: ignore[misc]
            if during == "taking back":
                fail_at_the_end(mp)
            try:
                (project.ctx.patches.revert if during == "undoing" else project.ctx.patches.apply)(project.pid, project.id, "u")
            except Ended:
                ended = True
            except Exception:
                pass
        if not ended:
            break
        taken = project[B] != first
        (save if how.startswith("a new") else write_into)(project.root / B, second)
        for name in ("manifest.json", "undoing.json"):
            if how.startswith("a new") and (listed := project.folder / name).exists():
                entries = json.loads(listed.read_text())
                for e in entries:
                    if e["path"] == B and "was" in e:
                        e["was"] = (project.root / B).stat().st_ino
                listed.write_text(json.dumps(entries))
        for _ in range(3):
            project.ctx.patches.recover_on_startup()
        assert project[B] == second, (step, project.kept(), project.patch)
        assert project.patch["status"] != "applying"
        if taken:  # the application had it in its hands when it ended
            met += 1
            assert first in project.kept() and project.id in (project.patch["error"] or ""), (step, project.kept(), project.patch)
    # A file that gets a free place, and only then, never takes somebody else's out.
    assert met or (during, op) in {("applying", "created"), ("taking back", "deleted"), ("undoing", "deleted")}


# -- SR-3: originals that change ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("through", ["a file that was open", "a second name"])
def test_defect_an_original_does_not_change_after_the_patch(project: Project, tmp_path: Path, through: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody has the old file open, or knows it under another name, and writes into it after the patch has replaced it."""
    monkeypatch.undo() if through == "a second name" else None
    (project.root / A).chmod(0o755)
    project.propose({A: "a = 2\n"})
    other = project.root / "other name.py"
    if through == "a second name":
        os.link(project.root / A, other)
    with (project.root / A).open("r+") as fh:
        ok(project.apply())
        if through == "a second name":
            other.write_text("LATER\n")
        else:
            fh.write("LATER\n")
            fh.flush()
        assert (project.folder / "0.orig").read_text() == FILES[A]
        ok(project.revert())
    assert project[A] == FILES[A] and (project.root / A).stat().st_mode & 0o777 == 0o755 and project.patch["status"] == "reverted"
    assert project.kept() == ["LATER\n"] and project.id in project.patch["error"], "what was written there is not lost, and the patch says where it is"
    project.ctx.patches.recover_on_startup()
    assert project.id in project.ctx.known_files()[1] and project.kept() == ["LATER\n"]
    if through == "a second name":
        assert other.read_text() == "LATER\n"


def test_defect_what_is_written_into_the_old_file_while_the_patch_is_applied_is_not_lost(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    """It was looked at when it was replaced, and is looked at again before the patch counts as applied."""
    project.propose({A: "a = 2\n", B: "b = 2\n"})
    with (project.root / A).open("r+") as fh, monkeypatch.context() as mp:
        act(mp, B, lambda: (fh.write("LATER\n"), fh.flush()))
        r = project.apply()
    assert r.status_code == 409 and project.patch["status"] == "stale" and project[A] == "LATER\n" and project[B] == FILES[B]


def test_defect_what_is_written_into_the_old_file_after_an_interruption_is_not_called_the_original(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    """Recovery, and not an undo: here the newest state of the file is what belongs in its place, and the patch says so."""
    project.propose({A: "a = 2\n", B: "b = 2\n"})
    with (project.root / A).open("r+") as fh, monkeypatch.context() as mp:
        from airag.workspace import patches
        fail_at_the_end(mp)
        mp.setattr(patches.PatchService, "_put_back", lambda self, *a: patches._Back(left=[A, B]))
        assert project.apply().status_code == 500
        fh.write("LATER\n")
        fh.flush()
    assert project.patch["status"] == "applying" and project[A] == "a = 2\n"
    project.ctx.patches.recover_on_startup()
    p = project.patch
    assert project[A] == "LATER\n" and project[B] == FILES[B] and p["status"] == "failed" and f"In {A} somebody wrote something" in p["error"]


def test_writing_before_the_patch_makes_it_stale(project: Project) -> None:
    for write in HOW.values():
        project.propose({A: "a = 2\n"})
        write(project.root / A, "earlier\n")
        assert project.apply().status_code == 409 and project[A] == "earlier\n" and project.patch["status"] == "stale"
        save(project.root / A, FILES[A])


def test_defect_without_one_good_original_nothing_is_called_restored(project: Project) -> None:
    """Both are damaged: the copy on the disk, the file itself by somebody. Then nothing is touched, and nothing is thrown away."""
    project.propose({A: "a = 2\n", B: "b = 2\n"})
    with (project.root / A).open("r+") as fh:
        ok(project.apply())
        fh.write("LATER\n")
    (project.folder / "0.orig").write_text("damaged")
    for _ in range(2):
        r = project.revert()
        assert r.status_code == 409 and A in r.json()["detail"] and "nothing was changed" in r.json()["detail"]
        assert (project[A], project[B]) == ("a = 2\n", "b = 2\n") and project.patch["status"] == "applied"
        assert {"LATER\n", "damaged"} <= {p.read_text() for p in project.folder.iterdir()}


def test_originals_that_do_not_fit_are_refused_before_the_first_file(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    """Independent originals need room. It is asked for before anything is touched: here all fits, except the original of 3 MB."""
    from airag.workspace import patches

    save(project.root / A, "x" * 3_000_000)
    project.propose({A: "a = 2\n", B: "b = 2\n"})
    record = project.ctx.db.scalar("SELECT length(files_json) + length(diff_text) FROM patches WHERE id=?", (project.id,))
    with monkeypatch.context() as mp:
        mp.setattr(safefs, "room", lambda p: (patches.ROOM_TO_RECORD + 2 * record + 2_500_000, 1 << 30))
        for name in MOVES:
            mp.setattr(safefs, name, lambda *a, **k: pytest.fail("a file was touched"), raising=False)
        r = project.apply()
    assert r.status_code == 507 and project.patch["status"] == "proposed" and not project.folder.exists()
    ok(project.apply())


# -- patches that 40b56b4 has left ---------------------------------------------------------------------------------------------
def as_40b56b4(project: Project, *, placed: str, status: str) -> None:
    """Its folder: second names as originals, the new files as ``i.new`` until they have their place, and a list without numbers of files."""
    import hashlib

    files = json.loads(project.ctx.db.scalar("SELECT files_json FROM patches WHERE id=?", (project.id,)))
    project.folder.mkdir(parents=True)
    listed = []
    for i, f in enumerate(files):
        there = project.root / f["path"]
        if f["op"] != "create":
            os.link(there, project.folder / f"{i}.orig")
            assert hashlib.sha256(there.read_bytes()).hexdigest() == f["base_sha256"]
        ready = project.folder / f"{i}.new"
        ready.write_text(f["new_content"])
        if f["path"] in placed.split():
            os.replace(ready, there)
        listed.append({"i": i, "path": f["path"], "op": f["op"], "mode": 0o644 if f["op"] != "create" else None, "new_dirs": [], "same_file": f["op"] != "create"})
    (project.folder / "manifest.json").write_text(json.dumps(listed))
    project.ctx.db.execute("UPDATE patches SET status=? WHERE id=?", (status, project.id))


def test_a_patch_of_the_version_before_is_undone_without_room(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    project = Project(*app_ctx, files=FILES).propose({A: "a = 2\n", B: "b = 2\n"})
    inode = (project.root / A).stat().st_ino
    as_40b56b4(project, placed=f"{A} {B}", status="applied")
    monkeypatch.setattr(safefs, "room", lambda p: (0, 1 << 30))
    ok(project.revert())
    assert {p: project[p] for p in FILES} == FILES and (project.root / A).stat().st_ino == inode


@pytest.mark.parametrize("moment", ["not reached", "its own second name", "a copy", "somebody's"])
def test_defect_what_the_version_before_has_left_is_told_apart_as_far_as_it_can_be(app_ctx: Any, moment: str) -> None:
    (app := Project(*app_ctx, files=FILES)).root.joinpath(B).unlink()
    project = app.propose({A: "a = 2\n", B: "b = 2\n"})
    as_40b56b4(project, placed=A, status="applying")
    if moment == "its own second name":  # ended after giving the file its place, and before removing the other name
        os.link(project.folder / "1.new", project.root / B)
    elif moment != "not reached":  # on two file systems it was written there; nothing tells that from the work of somebody
        save(project.root / B, "b = 2\n")
    project.ctx.patches.recover_on_startup()
    p, unclear = project.patch, moment in ("a copy", "somebody's")
    assert project[A] == FILES[A] and project[B] == ("b = 2\n" if unclear else None) and p["status"] == "failed"
    assert (f"{B}: nothing shows whether this patch or somebody else" in p["error"]) is unclear
    if unclear:
        assert project.folder.exists()


def test_defect_an_original_of_the_version_before_that_has_changed_is_not_restored(app_ctx: Any) -> None:
    project = Project(*app_ctx, files=FILES).propose({A: "a = 2\n", B: "b = 2\n"})
    with (project.root / A).open("r+") as fh:
        as_40b56b4(project, placed=f"{A} {B}", status="applied")
        fh.write("LATER\n")
    r = project.revert()
    assert r.status_code == 409 and A in r.json()["detail"] and (project[A], project[B]) == ("a = 2\n", "b = 2\n")
    project.ctx.db.execute("UPDATE patches SET status='applying' WHERE id=?", (project.id,))
    project.ctx.patches.recover_on_startup()
    assert project[A] == "a = 2\n" and project[B] == FILES[B] and f"{A}: there is no complete original" in project.patch["error"]
    assert (project.folder / "0.orig").read_text() == "LATER\n"


# -- archives -----------------------------------------------------------------------------------------------------------------
def archive(**files: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n, text in files.items():
            z.writestr(n.replace("_", "."), text)
    return out.getvalue()


def bring_in(project: Project, **files: str) -> Any:
    return project.client.post(f"{project.url}/archive/import", files={"file": ("x.zip", archive(**files))}, data={"overwrite": "true"})


@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize("there", [True, False])
def test_defect_an_import_that_fails_takes_back_only_its_own_files(project: Project, monkeypatch: pytest.MonkeyPatch, there: bool, how: str) -> None:
    if not there:
        (project.root / A).unlink()
    with monkeypatch.context() as mp:
        fail_at_the_end(mp, lambda: HOW[how](project.root / A, "my own work\n"))
        r = bring_in(project, a_py="a = 3\n", n_py="n = 3\n")
    assert project[A] == "my own work\n" and project["n.py"] is None, r.text
    assert r.json()["outcome"] == "partial" and r.json()["files"] == [A] and "changed by somebody" in r.json()["detail"]
    assert project["a.py.before-import"] == (FILES[A] if there else None)


@pytest.mark.parametrize("there", [True, False])
def test_defect_an_import_does_not_replace_what_is_saved_meanwhile(project: Project, monkeypatch: pytest.MonkeyPatch, there: bool) -> None:
    """What was there when it began may be replaced, as asked. What comes later, nobody has agreed to lose."""
    if not there:
        (project.root / C).unlink()
    with monkeypatch.context() as mp:
        act(mp, C, lambda: save(project.root / C, "my own work\n"))
        r = bring_in(project, a_py="a = 3\n", z_py="c = 3\n")
    assert r.status_code == 409 and project[C] == "my own work\n" and project[A] == FILES[A], r.text
    ok(bring_in(project, a_py="a = 3\n", z_py="c = 3\n"))
    assert (project[A], project[C]) == ("a = 3\n", "c = 3\n") and not list(project.ctx.settings.workspaces_dir.glob(".airag*"))


def test_the_number_of_an_imported_file_is_not_given_away(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody replaces an imported file by one of the same content, again and again. None of them may get the number of the imported one, or a failed
    import would take the file of somebody else for its own. (No difference on file systems that never give a number twice.)"""
    project = Project(*app_ctx, files=FILES)
    numbers: list[int] = []

    def again() -> None:
        placed = project.root / "new" / "1.py"
        numbers.append(placed.stat().st_ino)
        for _ in range(50):
            save(placed, "one\n")
            numbers.append(placed.stat().st_ino)
            if numbers[-1] == numbers[0]:
                break

    with monkeypatch.context() as mp:
        act(mp, "new/2.py", again)
        mp.setattr(safefs, "sync_dirs", lambda *a: (_ for _ in ()).throw(OSError(errno.EIO, "Input/output error")))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("new/1.py", "one\n")
            z.writestr("new/2.py", "two\n")
        r = project.client.post(f"{project.url}/archive/import", files={"file": ("a.zip", buf.getvalue())})
    assert r.status_code >= 400 and len(numbers) > 1 and numbers[0] not in numbers[1:], numbers
    assert project["new/1.py"] == "one\n" and project["new/2.py"] is None


@pytest.mark.parametrize("how", ["saved", "deleted"])
def test_a_change_while_the_originals_are_copied_makes_the_patch_stale(app_ctx: Any, monkeypatch: pytest.MonkeyPatch, how: str) -> None:
    """Right after the copy was made. Nothing was touched, and it is not called a fault of the storage."""
    project = Project(*app_ctx, files=FILES).propose({A: "a = 2\n", B: "b = 2\n"})
    real = safefs.keep

    def then(root: str, rel: str, *a: Any) -> Any:
        st = real(root, rel, *a)
        if rel == B:
            save(project.root / B, "mine\n") if how == "saved" else (project.root / B).unlink()
        return st

    monkeypatch.setattr(safefs, "keep", then)
    assert project.apply().status_code == 409 and project.patch["status"] == "stale"
    assert project[A] == FILES[A] and project[B] == ("mine\n" if how == "saved" else None) and not project.folder.exists()


def test_second_names_do_not_stay(app_ctx: Any) -> None:
    """A backup would hold each of them as a file of its own."""
    project = Project(*app_ctx, files=FILES).propose({A: "a = 2\n", B: None})
    ok(project.apply())
    assert sorted(p.name for p in project.folder.iterdir()) == ["0.orig", "0.swap", "1.orig", "1.swap", "manifest.json"]
    save(project.root / B, "mine\n")
    assert project.revert().status_code == 409 and not list(project.folder.glob("*.was"))


# -- what lies beside the workspaces, with the originals on another file system ------------------------------------------------
def far_away(mp: pytest.MonkeyPatch) -> None:
    mp.setattr(safefs, "can_move", lambda folder, root: "patch-backups" not in str(folder))


def test_an_unresolved_patch_keeps_the_part_beside_the_workspaces(app_ctx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody saves right before the exchange, the process ends, and somebody saves again: the first version exists only there."""
    project = Project(*app_ctx, files=FILES).propose({A: "a = 2\n", B: "b = 2\n"})
    far_away(monkeypatch)
    with monkeypatch.context() as mp:
        act(mp, B, lambda: (save(project.root / B, "first version\n"), end_at(mp, 1)))
        with pytest.raises(Ended):
            project.ctx.patches.apply(project.pid, project.id, "u")
    save(project.root / B, "second version\n")
    for _ in range(3):
        project.ctx.patches.recover_on_startup()
    far = project.ctx.settings.workspaces_dir / f".airag-patch-{project.id}"
    assert project[A] == FILES[A] and project[B] == "second version\n" and project.patch["status"] == "failed"
    assert "first version\n" in [p.read_text() for p in far.iterdir()]
    ok(project.client.delete(f"{project.url}"))
    assert not far.exists() and not project.folder.exists(), "deleted with its project"


def test_what_is_left_beside_the_workspaces_of_a_deleted_project_is_cleaned_up(app_ctx: Any) -> None:
    import time

    from airag.ops import datadir

    project = Project(*app_ctx, files=FILES).propose({A: "a = 2\n"})
    mine, nobodys = (project.ctx.settings.workspaces_dir / f".airag-patch-{pt}" for pt in (project.id, "pt_" + "a" * 32))
    for far in (mine, nobodys):
        far.mkdir()
        (far / "0.kept-1").write_text("x")
        os.utime(far, (time.time() - 7200,) * 2)
    datadir.remove_leftovers(project.ctx.settings.data_dir, *project.ctx.known_files())
    assert mine.exists() and not nobodys.exists()


# -- a backup of a patch that is not in order --------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["applying", "applying, two file systems", "half undone"])
def test_a_backup_keeps_a_patch_that_is_not_in_order(app_ctx: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    """In a restored installation no file is the very file of before. What the patch had done can still be told, and is taken back; but what is taken
    away is kept, because it cannot be told from a file that somebody has saved with the same content."""
    from airag.config import load_settings
    from airag.core.context import build_context
    from airag.ops import backup
    from airag.workspace import patches

    (app_ctx[1].settings.workspaces_dir).mkdir(exist_ok=True)
    project = Project(*app_ctx, files={**FILES, "run.sh": "echo\n"})
    (project.root / "run.sh").chmod(0o755)
    project.propose({A: "a = 2\n", B: None, "n/new.py": "n\n", "run.sh": "echo 2\n"})
    with monkeypatch.context() as mp:
        if "two" in kind:  # then a part of it lies beside the workspaces
            mp.setattr(safefs, "can_move", lambda folder, root: "patch-backups" not in str(folder))
        if "applying" in kind:
            fail_at_the_end(mp)
            mp.setattr(patches.PatchService, "_put_back", lambda self, *a: patches._Back(left=[A]))
            assert project.apply().status_code == 500
        else:
            ok(project.apply())
            act(mp, "n/new.py", lambda: save(project.root / "n/new.py", "my own work\n"))
            assert project.revert().status_code == 409
    archive_ = backup.create_backup(project.ctx.settings, tmp_path / "b.tar.gz")
    data = tmp_path / "again"
    backup.restore_backup(Path(getattr(archive_, "path", archive_)), data, force=True)
    again = build_context(load_settings(env={"AIRAG_DATA_DIR": str(data), "AIRAG_LOG_LEVEL": "CRITICAL"}))
    again.patches.recover_on_startup()
    root, status = again.settings.workspaces_dir / project.pid, again.db.scalar("SELECT status FROM patches WHERE id=?", (project.id,))
    if kind == "half undone":
        assert status == "applied" and read(root / "n/new.py") == "my own work\n"
        save(root / "n/new.py", "n\n")
        again.patches.revert(project.pid, project.id, "u")
        status = again.db.scalar("SELECT status FROM patches WHERE id=?", (project.id,))
    assert status == ("reverted" if kind == "half undone" else "failed"), again.db.scalar("SELECT error FROM patches WHERE id=?", (project.id,))
    assert {p: read(root / p) for p in (*FILES, "run.sh", "n/new.py")} == {**FILES, "run.sh": "echo\n", "n/new.py": None}
    if "applying" in kind:
        assert sorted(p.read_text() for p in again.settings.data_dir.rglob("*.kept-*")) == ["a = 2\n", "echo 2\n", "n\n"]
        assert "Kept on the server" in again.db.scalar("SELECT error FROM patches WHERE id=?", (project.id,))
    assert stat.S_IMODE((root / "run.sh").stat().st_mode) & 0o100
    again.db.close()


def test_defect_a_program_that_goes_on_saving_loses_nothing(tmp_path: Path) -> None:
    """Two processes, and chance: on 40b56b4 some of 150 rounds lose what was saved last."""
    r = subprocess.run([sys.executable, str(ROOT / "tests" / "rc10d2c_rivals.py"), str(tmp_path / "x")], capture_output=True, text=True, timeout=300, check=False)
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.splitlines()[-1])
    assert out["lost"] == [] and out["applied"] and out["refused"], out
