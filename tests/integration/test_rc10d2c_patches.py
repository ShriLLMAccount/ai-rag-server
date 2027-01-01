"""A change to several files is there completely, or not at all, or its state is said exactly (CLAUDE-038).

``test_defect_…``: fails on RC10D.2B."""

from __future__ import annotations

import errno
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from airag.workspace import patches, safefs
from rc10d2c_tools import Faults, caught_up, tree

ROOT = Path(__file__).resolve().parents[2]
PASSWORDLESS = {"a.py": "a = 1\n", "b.py": "b = 1\n", "run.sh": "echo 1\n", "d/gone.py": "g = 1\n"}
EDITS: dict[str, str | None] = {"a.py": "a = 2\n", "b.py": "b = 2\n", "run.sh": "echo 2\n", "d/gone.py": None, "x/y/new.py": "n = 1\n"}


def ok(r: Any) -> Any:
    assert r.status_code < 300, r.text
    return r.json()


class Place:
    """A project with four files, one of them executable, and a proposal that changes three, deletes one and makes one."""

    def __init__(self, client: Any, ctx: Any) -> None:
        self.client, self.ctx = client, ctx
        self.pid = ok(client.post("/api/projects", json={"name": "p"}))["id"]
        self.root = ctx.settings.workspaces_dir / self.pid
        self.url = f"/api/projects/{self.pid}/patches"
        for path, text in PASSWORDLESS.items():
            ok(client.put(f"/api/projects/{self.pid}/files/content", json={"path": path, "content": text}))
        (self.root / "run.sh").chmod(0o755)
        self.before = tree(self.root)
        self.id = ok(client.post(self.url, json={"edits": EDITS}))["id"]

    def decide(self, approve: bool = True) -> Any:
        return self.client.post(f"{self.url}/{self.id}/decision", json={"approve": approve})

    def revert(self) -> Any:
        return self.client.post(f"{self.url}/{self.id}/revert")

    def finish(self) -> Any:
        return self.client.post(f"{self.url}/{self.id}/finish")

    @property
    def patch(self) -> Any:
        return ok(self.client.get(f"{self.url}/{self.id}"))

    @property
    def kept(self) -> Path:
        return Path(self.ctx.settings.data_dir / "patch-backups" / self.id)


def only_files(place: Place, of: dict[str, Any] | None = None) -> dict[str, Any]:
    """An undo leaves the folders that the patch had made, as it always did."""
    return {k: v for k, v in (tree(place.root) if of is None else of).items() if v != "folder"}


@pytest.fixture
def place(app_ctx: Any) -> Place:
    return Place(*app_ctx)


@pytest.mark.parametrize("disks", ["one", "two"])
@pytest.mark.parametrize("operation", ["apply", "undo", "take back", "recover"])
def test_defect_ending_at_any_step_leaves_one_side_or_the_other(tmp_path: Path, operation: str, disks: str) -> None:
    """Also if somebody edits one of the files before the next start: that work stays, and the rest is in order."""
    r = subprocess.run([sys.executable, str(ROOT / "tests" / "rc10d2c_crash.py"), operation, str(tmp_path / "x"), disks, "2"], capture_output=True, text=True, timeout=300, check=False)
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.splitlines()[-1])
    assert out["wrong"] == {} and out["steps"] >= 10 and out["killed"] == 2 * out["steps"], out


def test_defect_a_disk_that_fills_up_half_way_changes_no_file(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every step at which room can run out. Afterwards the proposal is as good as before: nobody has to ask a model for it again."""
    faults = Faults(place.ctx, monkeypatch)
    for step in range(2, 100):  # 1: the claim of the patch itself
        with faults.armed(step):
            r = place.decide()
        if not faults.hit:
            break
        assert tree(place.root) == place.before, f"step {step}: {faults.steps[step - 1]}"
        assert r.status_code == 507 and r.json()["outcome"] == "rejected" and "Nothing was changed" in r.json()["detail"] or "All files are as they were before" in r.json()["detail"]
        caught_up(place.ctx)
        assert place.patch["status"] == "proposed" and not place.kept.exists()
    assert step > 15 and r.status_code == 200 and place.patch["status"] == "applied"
    assert place.revert().status_code == 200 and only_files(place) == only_files(place, place.before)


def test_defect_a_patch_that_does_not_fit_is_refused_before_the_first_file(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safefs, "room", lambda p: (2000, 1 << 40), raising=False)
    monkeypatch.setattr(safefs, "put", lambda *a, **k: pytest.fail("a file was touched"), raising=False)
    r = place.decide()
    assert r.status_code == 507 and place.patch["status"] == "proposed" and tree(place.root) == place.before


def test_defect_files_that_cannot_be_put_back_are_named_and_follow_later(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    """The device fails in the middle, and again while the files are put back."""
    put, deny = safefs.put, {"on": False, "n": 0}

    def failing(root: str, rel: str, src: Path, **kw: Any) -> None:
        if rel == "x/y/new.py":
            deny["on"] = True
        if deny["on"] and rel in ("x/y/new.py", "a.py"):
            raise OSError(errno.EIO, "Input/output error")
        put(root, rel, src, **kw)

    monkeypatch.setattr(safefs, "put", failing)
    r = place.decide()
    assert r.status_code == 500 and r.json()["outcome"] == "partial", r.text
    assert r.json()["files"]["still_changed"] == ["a.py"] and sorted(r.json()["files"]["as_before"]) == ["b.py", "d/gone.py", "run.sh", "x/y/new.py"]
    assert "a.py" in r.json()["detail"] and (place.root / "a.py").read_text() == "a = 2\n" and (place.root / "b.py").read_text() == "b = 1\n"
    p = place.patch
    assert p["status"] == "applying" and "a.py" in p["error"]
    for refused in (place.decide(), place.decide(approve=False), place.revert(), place.finish()):
        assert refused.status_code in (409, 507), refused.text
    assert list(place.kept.glob("*.orig")), "the original is kept as long as it is needed"
    place.ctx.catch_up()
    assert place.patch["status"] == "applying"
    deny["on"] = False
    monkeypatch.setattr(safefs, "put", put)
    done = place.finish()
    assert done.status_code == 200 and done.json()["status"] == "failed" and tree(place.root) == place.before and not place.kept.exists()
    assert place.finish().status_code == 409, "there is nothing left to do"


def test_the_server_finishes_it_by_itself(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(patches.PatchService, "_put_back", lambda self, root, bdir, files, pid, reached=None: patches._Back(left=[f["path"] for f in files]))
    monkeypatch.setattr(safefs, "sync_dirs", lambda *a: (_ for _ in ()).throw(OSError(errno.EIO, "x")))
    assert place.decide().status_code == 500 and place.ctx.patches.unfinished() == 1
    monkeypatch.undo()
    place.ctx.catch_up()
    assert place.ctx.patches.unfinished() == 0 and tree(place.root) == place.before


def test_defect_work_of_a_user_is_never_replaced_while_files_are_put_back(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    """Somebody saves a file, by other means than AIRAG, after the patch has changed it and before it fails."""
    put = safefs.put

    def and_then(root: str, rel: str, src: Path, **kw: Any) -> None:
        if rel == "x/y/new.py":
            (place.root / "b.py").write_text("my own\n")
            raise OSError(errno.ENOSPC, "No space left on device")
        put(root, rel, src, **kw)

    monkeypatch.setattr(safefs, "put", and_then)
    r = place.decide()
    assert r.status_code == 507 and r.json()["files"]["edited_since"] == ["b.py"] and "b.py" in r.json()["detail"]
    assert (place.root / "b.py").read_text() == "my own\n" and (place.root / "a.py").read_text() == "a = 1\n"
    assert place.patch["status"] == "failed" and (place.kept / "1.orig").read_text() == "b = 1\n", "its original can still be looked at"


def test_a_patch_that_is_being_applied_is_not_taken_back_at_the_same_time(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    there, go, place_ = threading.Event(), threading.Event(), patches.PatchService._place

    def slowly(self: Any, root: str, bdir: Path, i: int, f: Any) -> None:
        if i == 2:
            there.set()
            assert go.wait(20)
        place_(self, root, bdir, i, f)

    monkeypatch.setattr(patches.PatchService, "_place", slowly)
    got: list[Any] = []
    t = threading.Thread(target=lambda: got.append(place.decide()))
    t.start()
    assert there.wait(20)
    assert place.ctx.patches.unfinished() == 0 and place.ctx.patches.recover() == 0
    assert place.finish().status_code == 409
    go.set()
    t.join()
    assert got[0].status_code == 200 and (place.root / "a.py").read_text() == "a = 2\n" and place.patch["status"] == "applied"


def test_defect_an_undo_that_stops_half_way_says_where_and_goes_on(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    ok(place.decide())
    after = tree(place.root)
    restore, n = patches.PatchService._restore, []

    def failing(*a: Any, **kw: Any) -> None:
        n.append(1)
        if len(n) == 2:
            raise OSError(errno.ENOSPC, "No space left on device")
        restore(*a, **kw)

    monkeypatch.setattr(patches.PatchService, "_restore", staticmethod(failing))
    r = place.revert()
    assert r.status_code == 507 and r.json()["outcome"] == "partial" and r.json()["files"]["as_before"] and r.json()["files"]["still_changed"]
    now = tree(place.root)
    assert all(now.get(p) == place.before.get(p) for p in r.json()["files"]["as_before"])
    assert all(now.get(p) == after.get(p) for p in r.json()["files"]["still_changed"])
    assert place.patch["status"] == "applied"
    monkeypatch.undo()
    assert place.revert().status_code == 200 and only_files(place) == only_files(place, place.before) and place.patch["status"] == "reverted"


def test_defect_an_undo_without_originals_touches_nothing(place: Place) -> None:
    ok(place.decide())
    after = tree(place.root)
    for n in ("1.orig", "1.swap"):  # the copy, and the file itself that had been replaced
        (place.kept / n).unlink()
    r = place.revert()
    assert r.status_code >= 400 and "b.py" in r.json()["detail"] and tree(place.root) == after and place.patch["status"] == "applied"
    (place.kept / "1.orig").write_text("half of i")  # a copy that is not complete
    listed = json.loads((place.kept / "manifest.json").read_text())
    (place.kept / "manifest.json").write_text(json.dumps([{**e, "same_file": False} for e in listed]))
    assert place.revert().status_code >= 400 and tree(place.root) == after


def test_files_keep_their_rights_and_an_untouched_one_its_time(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    (place.root / "a.py").chmod(0o600)
    os.utime(place.root / "a.py", (1_000_000, 1_000_000))
    before = {p: (place.root / p).stat() for p in ("a.py", "run.sh")}
    monkeypatch.setattr(safefs, "sync_dirs", lambda *a: (_ for _ in ()).throw(OSError(errno.ENOSPC, "x")))
    assert place.decide().status_code == 507
    for p, st in before.items():
        now = (place.root / p).stat()
        assert (now.st_mode, now.st_mtime, now.st_ino) == (st.st_mode, st.st_mtime, st.st_ino), "it is the same file, not a copy"
    monkeypatch.undo()
    ok(place.decide())
    assert (place.root / "run.sh").stat().st_mode & 0o777 == 0o755 and (place.root / "x/y/new.py").stat().st_mode & 0o111 == 0
    ok(place.revert())
    assert (place.root / "run.sh").stat().st_mode & 0o777 == 0o755 and time.time() - (place.root / "a.py").stat().st_mtime < 60, "a build sees that it changed"


def test_defect_a_link_in_the_place_of_a_file_is_not_followed(place: Place, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("a = 1\n")
    (place.root / "a.py").unlink()
    (place.root / "a.py").symlink_to(outside)
    assert place.decide().status_code >= 400
    assert outside.read_text() == "a = 1\n" and not list(place.ctx.settings.data_dir.glob("patch-backups/*/*.orig"))
    with pytest.raises((safefs.PathError, OSError)):
        safefs.keep(str(place.root), "a.py", tmp_path / "kept", 1000)
    with pytest.raises((safefs.PathError, OSError)):
        safefs.put(str(place.root), "a.py", outside)


@pytest.mark.parametrize("state", ["applying", "applied"])
def test_originals_of_an_earlier_version_are_understood(place: Place, state: str) -> None:
    """RC10D.2B kept copies, and a list of them without ``same_file`` and ``new_dirs``."""
    ok(place.decide())
    after = tree(place.root)
    shutil.rmtree(place.kept)
    place.kept.mkdir()
    listed = []
    for i, f in enumerate(place.patch["files"]):
        if f["op"] != "create":
            (place.kept / f"{i}.orig").write_text(PASSWORDLESS[f["path"]])
        listed.append({"i": i, "path": f["path"], "op": f["op"], "mode": {"create": None}.get(f["op"], 0o755 if f["path"] == "run.sh" else 0o644)})
    (place.kept / "manifest.json").write_text(json.dumps(listed))
    place.ctx.db.execute("UPDATE patches SET status=? WHERE id=?", (state, place.id))
    if state == "applied":
        ok(place.revert())
    else:
        assert tree(place.root) == after and place.ctx.patches.recover_on_startup() == 1 and place.patch["status"] == "failed"
    assert only_files(place) == only_files(place, place.before)


def test_an_archive_takes_back_everything_by_moving(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import zipfile

    put = safefs.put
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n in ("a.py", "k/l.py", "z.py"):
            z.writestr(n, "from the archive\n")

    def failing(root: str, rel: str, src: Path, **kw: Any) -> None:
        if rel == "z.py":
            raise OSError(errno.ENOSPC, "No space left on device")
        put(root, rel, src, **kw)

    inode = (place.root / "a.py").stat().st_ino
    monkeypatch.setattr(safefs, "put", failing)
    r = place.client.post(f"/api/projects/{place.pid}/archive/import", files={"file": ("x.zip", out.getvalue())}, data={"overwrite": "true"})
    assert r.status_code == 507 and r.json()["outcome"] == "rejected" and tree(place.root) == place.before
    assert (place.root / "a.py").stat().st_ino == inode and not [p for p in (place.ctx.settings.data_dir / "tmp").iterdir() if p.name.startswith("import-")]


def test_defect_an_empty_folder_of_a_project_that_never_came_into_being_is_removed(app_ctx: Any) -> None:
    """The server was killed between the folder and the record. A folder that holds something is never removed, and neither is the one of a project."""
    import os
    import time

    from airag.ops import datadir

    c, ctx = app_ctx
    there = str(c.post("/api/projects", json={"name": "empty"}).json()["id"])
    ids = {n: f"p_{n * 32}" for n in "abc"}
    for n, pid in ids.items():
        (ctx.settings.workspaces_dir / pid).mkdir()
        if n == "b":
            (ctx.settings.workspaces_dir / pid / "x.txt").write_text("whose is this?")
    for pid in (there, ids["a"], ids["b"]):
        os.utime(ctx.settings.workspaces_dir / pid, (time.time() - 7200,) * 2)
    assert [p.name for p in ctx.unclear_files()["workspaces"]] == [ids["b"], ids["c"]]
    datadir.remove_leftovers(ctx.settings.data_dir, *ctx.known_files())
    assert sorted(p.name for p in ctx.settings.workspaces_dir.iterdir()) == sorted([there, ids["b"], ids["c"]]), "c is young: it may be on its way"
