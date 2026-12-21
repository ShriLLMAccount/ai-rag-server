"""Workspace file-handling attacks: traversal, symlinks, archive bombs, special files."""

from __future__ import annotations

import io
import os
import stat
import tarfile
import zipfile
from pathlib import Path

import pytest

from airag.workspace import safefs
from airag.workspace.archives import ArchiveError, ArchiveLimits, import_archive


@pytest.fixture
def root(tmp_path: Path) -> str:
    r = tmp_path / "ws"
    r.mkdir()
    return str(r)


@pytest.mark.parametrize("bad", ["../x", "a/../../x", "/etc/passwd", "a\x00b", "a/\x1bb", ".git/config",
                                 ".git", "..", "a/./../../b"])
def test_normalize_rejects_dangerous_paths(bad: str) -> None:
    with pytest.raises(safefs.PathError):
        safefs.normalize_rel(bad)


def test_normalize_accepts_ordinary_paths() -> None:
    assert safefs.normalize_rel("src//pkg/./mod.py") == "src/pkg/mod.py"
    assert safefs.normalize_rel(".github/workflows/ci.yml") == ".github/workflows/ci.yml"


def test_symlinked_directory_is_not_followed(root: str, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("top secret")
    os.symlink(outside, os.path.join(root, "link"))
    with pytest.raises((safefs.PathError, OSError)):
        safefs.read_file(root, "link/secret.txt", 1000)
    with pytest.raises((safefs.PathError, OSError)):
        safefs.write_file(root, "link/new.txt", b"pwned")
    assert not (outside / "new.txt").exists()


def test_symlinked_file_is_not_followed(root: str, tmp_path: Path) -> None:
    target = tmp_path / "target.txt"
    target.write_text("original")
    os.symlink(target, os.path.join(root, "f.txt"))
    with pytest.raises((safefs.PathError, OSError)):
        safefs.read_file(root, "f.txt", 1000)
    # Writing replaces the link atomically, never writes through it.
    try:
        safefs.write_file(root, "f.txt", b"changed")
    except (safefs.PathError, OSError):
        pass
    assert target.read_text() == "original"


def test_delete_does_not_follow_symlinked_dir(root: str, tmp_path: Path) -> None:
    outside = tmp_path / "keep"
    outside.mkdir()
    (outside / "important").write_text("x")
    os.symlink(outside, os.path.join(root, "d"))
    try:
        safefs.delete(root, "d")
    except (safefs.PathError, OSError):
        pass
    assert (outside / "important").exists()


def test_read_refuses_fifo(root: str) -> None:
    os.mkfifo(os.path.join(root, "pipe"))
    with pytest.raises((safefs.PathError, OSError)):
        safefs.read_file(root, "pipe", 100)


def test_written_files_are_not_world_writable(root: str) -> None:
    safefs.write_file(root, "a/b.txt", b"hi")
    mode = os.stat(os.path.join(root, "a", "b.txt")).st_mode
    assert not mode & stat.S_IWOTH


# -- archives --------------------------------------------------------------------------------
def _zip(tmp_path: Path, entries: dict[str, bytes], name: str = "a.zip") -> Path:
    p = tmp_path / name
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in entries.items():
            z.writestr(n, d)
    return p


@pytest.mark.parametrize("evil", ["../escape.txt", "/abs.txt", "a/../../escape.txt", ".git/hooks/pre-commit"])
def test_zip_slip_rejected_or_skipped(root: str, tmp_path: Path, evil: str) -> None:
    p = _zip(tmp_path, {"ok.txt": b"fine", evil: b"bad"})
    try:
        report = import_archive(root, p)
    except ArchiveError:
        report = None
    assert not (tmp_path / "escape.txt").exists()
    assert not Path("/abs.txt").exists()
    assert not os.path.exists(os.path.join(root, ".git", "hooks", "pre-commit"))
    if report is not None:
        assert all(not f.startswith(".git") for f in report.files)


def test_zip_bomb_ratio_rejected(root: str, tmp_path: Path) -> None:
    p = _zip(tmp_path, {"bomb.txt": b"0" * (20 * 1024 * 1024)})
    with pytest.raises(ArchiveError):
        import_archive(root, p, limits=ArchiveLimits(max_ratio=50))
    assert os.listdir(root) == []


def test_zip_total_size_limit(root: str, tmp_path: Path) -> None:
    p = _zip(tmp_path, {f"f{i}.bin": os.urandom(4096) for i in range(10)})
    with pytest.raises(ArchiveError):
        import_archive(root, p, limits=ArchiveLimits(max_total_bytes=10_000))


def test_zip_file_count_limit(root: str, tmp_path: Path) -> None:
    p = _zip(tmp_path, {f"f{i}.txt": b"x" for i in range(30)})
    with pytest.raises(ArchiveError):
        import_archive(root, p, limits=ArchiveLimits(max_files=10))


def test_zip_symlink_entry_not_materialised(root: str, tmp_path: Path) -> None:
    p = tmp_path / "link.zip"
    with zipfile.ZipFile(p, "w") as z:
        info = zipfile.ZipInfo("evil-link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, "/etc/passwd")
        z.writestr("ok.txt", "ok")
    try:
        import_archive(root, p)
    except ArchiveError:
        pass
    assert not os.path.islink(os.path.join(root, "evil-link"))


def _tar(tmp_path: Path, add) -> Path:
    p = tmp_path / "a.tar.gz"
    with tarfile.open(p, "w:gz") as t:
        add(t)
    return p


def test_tar_symlink_and_device_entries_rejected(root: str, tmp_path: Path) -> None:
    def add(t: tarfile.TarFile) -> None:
        ln = tarfile.TarInfo("link")
        ln.type = tarfile.SYMTYPE
        ln.linkname = "/etc"
        t.addfile(ln)
        hard = tarfile.TarInfo("hard")
        hard.type = tarfile.LNKTYPE
        hard.linkname = "/etc/passwd"
        t.addfile(hard)
        dev = tarfile.TarInfo("dev")
        dev.type = tarfile.CHRTYPE
        t.addfile(dev)
        ok = tarfile.TarInfo("ok.txt")
        data = b"fine"
        ok.size = len(data)
        t.addfile(ok, io.BytesIO(data))

    p = _tar(tmp_path, add)
    try:
        import_archive(root, p)
    except ArchiveError:
        pass
    for name in ("link", "hard", "dev"):
        assert not os.path.lexists(os.path.join(root, name))


def test_tar_traversal_rejected(root: str, tmp_path: Path) -> None:
    def add(t: tarfile.TarFile) -> None:
        bad = tarfile.TarInfo("../../escape.txt")
        bad.size = 3
        t.addfile(bad, io.BytesIO(b"bad"))

    p = _tar(tmp_path, add)
    with pytest.raises(ArchiveError):
        import_archive(root, p)
    assert not (tmp_path / "escape.txt").exists()


def test_import_failure_rolls_back(root: str, tmp_path: Path) -> None:
    p = _zip(tmp_path, {"a.txt": b"1", "b.txt": b"2", "../c.txt": b"3"})
    with pytest.raises(ArchiveError):
        import_archive(root, p)
    assert os.listdir(root) == []


def test_not_an_archive(root: str, tmp_path: Path) -> None:
    p = tmp_path / "x.zip"
    p.write_bytes(b"definitely not a zip")
    with pytest.raises(ArchiveError):
        import_archive(root, p)


# -- API level ------------------------------------------------------------------------------
def _project(client) -> str:
    return client.post("/api/projects", json={"name": "p"}).json()["id"]


def test_api_refuses_git_dir_writes(client) -> None:
    pid = _project(client)
    r = client.put(f"/api/projects/{pid}/files/content", json={"path": ".git/config", "content": "x"})
    assert r.status_code == 400
    r = client.post(f"/api/projects/{pid}/files/rename", json={"src": "a", "dst": ".git/hooks/x"})
    assert r.status_code in (400, 404)


def test_api_other_users_project_is_404(app_ctx) -> None:
    client, ctx = app_ctx
    other = ctx.auth.create_user("bob", "another-long-password")
    from airag.db import new_id, now

    pid = new_id("p_")
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, description, classification, created_at, updated_at)"
                   " VALUES (?,?,?,?,?,?,?)", (pid, other.id, "bob's", "", "private", now(), now()))
    for method, url in [("get", f"/api/projects/{pid}/files/tree"), ("get", f"/api/projects/{pid}/git/status"),
                        ("get", f"/api/projects/{pid}/patches"), ("get", f"/api/projects/{pid}/archive/export")]:
        assert getattr(client, method)(url).status_code == 404, url


def test_api_invalid_project_id_shapes(client) -> None:
    for pid in ["..", "p_../../etc", "p_%2e%2e"]:
        r = client.get(f"/api/projects/{pid}/files/tree")
        assert r.status_code >= 400  # ".." is normalised away by the client; never a 2xx
