"""What a backup says about itself: an archive can be undamaged and still lack, or hold damaged, what the database promises (RC10D.2B, CODEX-08).

Every test whose name begins with ``test_defect_`` fails on RC10D.2A."""

from __future__ import annotations

import errno
import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from airag.ops import backup, checks
from airag.ops.backup import BackupError, create_backup, restore_backup, verify_backup
from conftest import make_settings
from integration.test_rc7_data_safety import airag, fill, one
from rc10d2b_tools import damage_upload, db, repack, upload_of


def verified(data: Path, name: str) -> dict[str, Any]:
    r = airag(data, "backup", "verify", name)
    assert r.returncode == 0, r.stderr
    return dict(json.loads(r.stdout))


def newest(data: Path) -> str:
    return str(json.loads(airag(data, "backup", "list", "--json").stdout)[0]["name"])


def test_defect_an_upload_with_other_bytes_of_the_same_length_is_noticed(tmp_path: Path) -> None:
    """The one that CODEX-08 found: the archive holds exactly what was on the disk, its checksums are right, and the document is not the one that was uploaded."""
    data = tmp_path / "data"
    fid = fill(data)["file"]
    damage_upload(data)
    r = airag(data, "backup", "create")
    assert r.returncode == 0 and fid in r.stderr and "INCOMPLETE" in r.stderr, "the person who makes it is not told: " + r.stderr
    info = verified(data, newest(data))
    assert (info["ok"], info["state"], info["damaged"], info["missing"]) == (True, "degraded", 1, 0), "the archive is good, what it holds is not"
    assert any(fid in p and "differs from its record" in p for p in info["problems"]), info["problems"]
    assert info["properties"] == {"readable": True, "matches_manifest": True, "database": True, "records_match_files": False, "complete": True, "restorable_here": True}


def test_defect_every_place_that_names_backups_says_it(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    damage_upload(data)
    s = make_settings(tmp_path, data_dir=data)
    name = create_backup(s).name
    assert "incomplete" in next(x for x in airag(data, "backup", "list").stdout.splitlines() if name in x)
    said = [c["message"] for c in checks.preflight(s) if c["name"] == "backup" and c["status"] == "warn"]
    assert any("1 file(s) are damaged" in m for m in said), said
    r = airag(tmp_path / "other", "backup", "restore", str(s.backups_dir / name))
    assert r.returncode == 0 and "INCOMPLETE" in r.stdout and "differs from its record" in r.stdout, r.stdout + r.stderr


def test_defect_the_administration_shows_it(app_ctx: Any) -> None:
    """In the answer of the interface, from which the page is made."""
    client, ctx = app_ctx
    name = "f_" + "a" * 32
    (ctx.settings.uploads_dir / f"{name}.bin").write_bytes(b"four")
    ctx.db.execute("INSERT INTO files(id, owner_id, filename, size, sha256, storage_name, created_at) SELECT ?, id, 'x', 4, ?, ?, 1 FROM users", (name, "ab" * 32, f"{name}.bin"))
    backup.run_backup(ctx.settings)
    b = client.get("/api/admin/operations").json()["backups"]
    assert b["files"][0]["condition"] == "incomplete" and b["files"][0]["check"]["damaged"] == 1 and b["last"]["damaged"] == 1, b


@pytest.mark.parametrize(("how", "missing", "damaged"), [("gone", 1, 0), ("empty", 0, 1), ("shorter", 0, 1), ("longer", 0, 1), ("flipped", 0, 1), ("whole", 0, 0)])
def test_defect_each_kind_of_damage_to_an_upload(tmp_path: Path, how: str, missing: int, damaged: int) -> None:
    data = tmp_path / "data"
    fill(data)
    p = upload_of(data)
    raw = p.read_bytes()
    if how == "gone":
        p.unlink()
    elif how == "flipped":
        damage_upload(data)
    else:
        p.write_bytes({"empty": b"", "shorter": raw[:-1], "longer": raw + b"!", "whole": raw}[how])
    info = verify_backup(create_backup(make_settings(tmp_path, data_dir=data)))
    assert (info["missing"], info["damaged"], info["state"]) == (missing, damaged, "degraded" if missing + damaged else "healthy"), info


def test_defect_an_archive_of_an_older_version_is_compared_too(tmp_path: Path) -> None:
    """RC10D.2A and older wrote nothing about it into the manifest, and said that nothing is missing."""
    data = tmp_path / "data"
    fill(data)
    good = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "good.tar.gz")

    def older(m: dict[str, Any], members: dict[str, bytes]) -> None:
        for k in ("damaged", "lacking"):
            m.pop(k, None)
        m["minor"], m["problems"], m["missing"] = 1, [], 0
        name = next(n for n in members if n.startswith("data/uploads/"))
        members[name] = members[name].upper()

    info = verify_backup(repack(good, tmp_path / "old.tar.gz", older))
    assert (info["damaged"], info["missing"], info["state"]) == (1, 0, "degraded"), info


def test_defect_a_manifest_that_says_nothing_is_missing_is_not_believed(tmp_path: Path) -> None:
    data = tmp_path / "data"
    pid = fill(data)["project"]
    good = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "good.tar.gz")

    def without(m: dict[str, Any], members: dict[str, bytes]) -> None:
        for n in [n for n in members if n.startswith(("data/uploads/", f"data/workspaces/{pid}"))]:
            del members[n]
        m["files"] = [f for f in m["files"] if f["path"] in members]
        m["dirs"] = [d for d in m["dirs"] if pid not in d]

    info = verify_backup(repack(good, tmp_path / "bad.tar.gz", without))
    assert info["missing"] == 2 and info["state"] == "degraded", "one upload and one workspace"


def test_a_manifest_that_admits_more_is_believed(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    good = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "good.tar.gz")
    info = verify_backup(repack(good, tmp_path / "x.tar.gz", lambda m, _: m.update(missing=3)))
    assert info["missing"] == 3


def test_a_healthy_backup_is_called_healthy(tmp_path: Path) -> None:
    """The negative control: an empty workspace, a project without documents, and a second upload."""
    data = tmp_path / "data"
    ids = fill(data)
    db(data, ("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,'empty',1,1)", ("p_" + "e" * 32, ids["user"])))
    (data / "workspaces" / ("p_" + "e" * 32)).mkdir()
    s = make_settings(tmp_path, data_dir=data)
    made = backup.run_backup(s)
    assert (made["missing"], made["damaged"], made["problems"]) == (0, 0, [])
    info = verified(data, Path(made["path"]).name)
    assert info["state"] == "healthy" and all(info["properties"].values())
    line = airag(data, "backup", "list").stdout
    assert "good" in line and "incomplete" not in line, line


def test_defect_the_copies_that_undo_a_patch_are_missed(tmp_path: Path) -> None:
    data = tmp_path / "data"
    pid, patch = fill(data)["project"], "pt_" + "1" * 32
    db(data, ("INSERT INTO patches(id, project_id, status, files_json, diff_text, created_at, backup_ref) VALUES (?,?,'applied','[]','',1,?)", (patch, pid, patch)))
    s = make_settings(tmp_path, data_dir=data)
    info = verify_backup(create_backup(s))
    assert any(patch in p and "cannot be undone" in p for p in info["problems"]), info["problems"]
    assert info["state"] == "healthy", "no work is lost, so nothing is refused because of it"
    (data / "patch-backups" / patch).mkdir(parents=True)
    (data / "patch-backups" / patch / "manifest.json").write_text("[]")
    assert verify_backup(create_backup(s))["problems"] == []


def test_defect_a_result_is_not_believed_when_the_file_has_changed_since(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    a = create_backup(s)
    assert backup.list_backups(s.backups_dir)[0]["condition"] == "good"
    a.write_bytes(a.read_bytes()[:-40])
    b = backup.list_backups(s.backups_dir)[0]
    assert b["condition"] == "not checked", "the result belongs to a file that was another one"
    assert airag(data, "backup", "verify", a.name).returncode == 1
    assert backup.list_backups(s.backups_dir)[0]["condition"] == "damaged"


def test_defect_an_upload_that_cannot_be_read_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A bad sector: the operator has to learn which file it is, and that the disk cannot be read, not written."""
    data = tmp_path / "data"
    fid = fill(data)["file"]
    real = backup._HashingReader.read

    def read(self: Any, n: int = -1) -> bytes:
        if fid in str(getattr(self.fh, "name", "")) or os.readlink(f"/proc/self/fd/{self.fh.fileno()}").endswith(f"{fid}.bin"):
            raise OSError(errno.EIO, "Input/output error")
        return real(self, n)

    monkeypatch.setattr(backup._HashingReader, "read", read)
    with pytest.raises(BackupError, match=f"cannot read data/uploads/{fid}"):
        create_backup(make_settings(tmp_path, data_dir=data))
    assert not list((data / "backups").iterdir()), "nothing half-made stays"


# -- a restore that was really tried ------------------------------------------------------------------------------------------------
def test_defect_a_trial_restore_proves_that_an_installation_comes_out(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    name, before = create_backup(s).name, {p.name for p in data.iterdir() if not p.name.startswith("airag.db")}
    r = airag(data, "backup", "verify", "--trial-restore", name)
    assert r.returncode == 0, r.stderr
    info = json.loads(r.stdout)
    assert info["trial_restore"]["usable"] is True and info["trial_restore"]["schema"] == int(one(data, "SELECT MAX(version) FROM schema_migrations"))
    assert {p.name for p in data.iterdir() if not p.name.startswith("airag.db")} == before and not list((data / "tmp").iterdir()), "it leaves nothing"
    assert backup.list_backups(s.backups_dir)[0]["check"]["tried"], "and it is remembered"


def test_restored_data_is_what_was_backed_up_also_when_it_is_degraded(tmp_path: Path) -> None:
    """Damaged user data is neither thrown away nor repaired by guessing: what was there comes back, and is named."""
    data = tmp_path / "data"
    fill(data)
    wrong = damage_upload(data).read_bytes()
    a = create_backup(make_settings(tmp_path, data_dir=data), tmp_path / "b.tar.gz")
    info = restore_backup(a, tmp_path / "new")
    assert upload_of(tmp_path / "new").read_bytes() == wrong and info["damaged"] == 1


# -- keeping order ------------------------------------------------------------------------------------------------------------------
def made(tmp_path: Path, *steps: str) -> tuple[Path, Any, list[str]]:
    """Backups, oldest first: ``good`` has everything, ``bad`` a damaged upload, ``gone`` lacks it, ``cut`` is a damaged archive."""
    data = tmp_path / "data"
    fill(data)
    s, p = make_settings(tmp_path, data_dir=data), upload_of(data)
    raw, names = p.read_bytes(), []
    for i, step in enumerate(steps):
        p.write_bytes(raw)
        if step == "bad":
            damage_upload(data)
        if step == "gone":
            p.unlink()
        a = create_backup(s)
        if step == "cut":
            a.write_bytes(a.read_bytes()[:-60])
        final = a.with_name(f"airag-backup-2026010{i + 1}T000000Z.tar.gz")
        a.rename(final)
        names.append(final.name)
    p.write_bytes(raw)
    return data, s, names


def test_defect_prune_keeps_the_last_good_one_when_newer_ones_hold_a_damaged_upload(tmp_path: Path) -> None:
    _, s, names = made(tmp_path, "good", "good", "bad", "bad")
    out = backup.prune_backups(s, 1)
    assert sorted(out["deleted"]) == [names[0], names[2]], "the newest, and the newest with the undamaged file, stay"
    assert sorted(p.name for p in s.backups_dir.iterdir()) == [names[1], names[3]]


def test_prune_refuses_when_the_newest_is_a_damaged_archive(tmp_path: Path) -> None:
    _, s, names = made(tmp_path, "good", "good", "cut")
    with pytest.raises(BackupError, match="Nothing was deleted"):
        backup.prune_backups(s, 1)
    assert len(list(s.backups_dir.iterdir())) == 3


def test_defect_the_kept_one_is_not_the_damaged_one(tmp_path: Path) -> None:
    """Two are kept: the newest is good, and the second is a damaged archive. It does not count as one of the two."""
    _, s, names = made(tmp_path, "good", "good", "cut", "good")
    out = backup.prune_backups(s, 2)
    assert names[2] not in out["deleted"] and out["damaged"] == [names[2]], "a damaged archive is named, not deleted without a word"
    assert out["deleted"] == [names[0]] and (s.backups_dir / names[1]).is_file()


def test_defect_prune_checks_those_without_workspaces_as_well(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    for i in (1, 2):
        a = create_backup(s, include_workspaces=False)
        a.rename(a.with_name(f"airag-backup-without-workspaces-2026010{i}T000000Z.tar.gz"))
    last = s.backups_dir / "airag-backup-without-workspaces-20260102T000000Z.tar.gz"
    last.write_bytes(last.read_bytes()[:-60])
    with pytest.raises(BackupError, match="Nothing was deleted"):
        backup.prune_backups(s, 1)


def test_a_dry_run_of_prune_deletes_nothing(tmp_path: Path) -> None:
    _, s, names = made(tmp_path, "good", "good", "good")
    assert sorted(backup.prune_backups(s, 1, dry_run=True)["would_delete"]) == names[:2] and len(list(s.backups_dir.iterdir())) == 3


# -- archives with other names (CLAUDE-078) ------------------------------------------------------------------------------------------
@pytest.fixture
def carried(tmp_path: Path) -> tuple[Path, Any, str]:
    """An installation with one backup, which came from another computer under a name that somebody gave it."""
    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    a = create_backup(s, tmp_path / "a.tar.gz")
    with open(a, "rb") as fh:
        assert backup.import_backup(s, fh, "from-old-laptop.tar.gz")["name"] == "from-old-laptop.tar.gz"
    return data, s, "from-old-laptop.tar.gz"


def test_defect_an_imported_backup_is_listed_and_counts(carried: tuple[Path, Any, str]) -> None:
    data, s, name = carried
    found = json.loads(airag(data, "backup", "list", "--json").stdout)
    assert [(b["name"], b["kind"], b["condition"]) for b in found] == [(name, "imported", "good")]
    assert abs(found[0]["created_at"] - (data / "airag.db").stat().st_mtime) < 300, "its age is that of the backup"
    assert [c for c in checks.preflight(s) if c["name"] == "backup"][0]["status"] == "ok"


def test_defect_a_backup_that_was_renamed_is_still_one(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    a = create_backup(s)
    a.rename(a.with_name("before my holidays.tar.gz".replace(" ", "-")))
    found = backup.list_backups(s.backups_dir)
    assert [(b["name"], b["kind"], b["condition"], b["created_known"]) for b in found] == [("before-my-holidays.tar.gz", "imported", "not checked", False)]
    assert any("not been checked" in c["message"] for c in checks.preflight(s) if c["name"] == "backup"), "it is not called usable before somebody has looked"
    assert airag(data, "backup", "verify", "before-my-holidays.tar.gz").returncode == 0
    b = backup.list_backups(s.backups_dir)[0]
    assert b["condition"] == "good" and b["created_known"]


def test_defect_imported_ones_are_deleted_only_when_they_are_asked_for(carried: tuple[Path, Any, str], tmp_path: Path) -> None:
    data, s, name = carried
    own = [create_backup(s).name for _ in range(2)]
    out = json.loads(airag(data, "backup", "prune", "--keep", "1").stdout)
    assert out["deleted"] == [own[0]] and (s.backups_dir / name).is_file()
    shutil.copy(s.backups_dir / name, s.backups_dir / "another.tar.gz")
    assert airag(data, "backup", "verify", "another.tar.gz").returncode == 0
    out = json.loads(airag(data, "backup", "prune", "--imported", "--keep", "1", "--dry-run").stdout)
    assert len(out["would_delete"]) == 1 and len(list(s.backups_dir.iterdir())) == 3
    out = json.loads(airag(data, "backup", "prune", "--imported", "--keep", "1").stdout)
    assert len(out["deleted"]) == 1 and (s.backups_dir / own[1]).is_file() and len(list(s.backups_dir.iterdir())) == 2


def test_what_is_no_backup_is_not_called_one_and_stays(tmp_path: Path) -> None:
    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)
    create_backup(s)
    (s.backups_dir / "photos.tar.gz").write_bytes(b"\x1f\x8b\x08\x00 something else")
    (s.backups_dir / "notes.txt").write_text("mine")
    os.symlink("/etc/hostname", s.backups_dir / "link.tar.gz")
    assert len(backup.list_backups(s.backups_dir)) == 1
    r = airag(data, "backup", "list")
    assert "photos.tar.gz" in r.stderr and "not recognised" in r.stderr, "but it is not passed over in silence"
    for flag in ((), ("--imported",), ("--before-upgrade",)):
        assert airag(data, "backup", "prune", "--keep", "1", *flag).returncode == 0
    assert {"photos.tar.gz", "notes.txt", "link.tar.gz"} <= {p.name for p in s.backups_dir.iterdir()}


def test_archives_that_cannot_tell_are_not_deleted_on_a_full_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Archives of RC7 to RC10D.2A say how many files are missing, not which, and not that one is damaged. To find out, the database has to be unpacked. On a full disk
    nothing is deleted then: until the review of RC10D.2B "none is missing" was taken for "complete"."""
    data = tmp_path / "data"
    fill(data)
    s = make_settings(tmp_path, data_dir=data)

    def as_before(manifest: dict[str, Any], members: dict[str, bytes]) -> None:
        manifest.pop("lacking")
        manifest["minor"] = 1

    def made(day: int) -> str:
        archive = repack(create_backup(s, tmp_path / f"x{day}.tar.gz"), tmp_path / f"y{day}.tar.gz", as_before)
        name = f"airag-backup-2026010{day}T000000Z.tar.gz"
        shutil.move(archive, data / "backups" / name)
        return name

    (data / "backups").mkdir(exist_ok=True)
    oldest, whole = made(1), made(2)
    upload_of(data).unlink()
    lacks, newest = made(3), made(4)

    def full(*a: Any, **kw: Any) -> None:
        raise backup.NotEnoughSpace("not enough free space")

    with monkeypatch.context() as m:
        m.setattr(backup, "verify_backup", full)
        with pytest.raises(backup.NotEnoughSpace, match="Nothing was deleted"):
            backup.prune_backups(s, 1)
    assert len(list((data / "backups").glob("*.tar.gz"))) == 4
    found = backup.prune_backups(s, 1)
    assert sorted(found["deleted"]) == [oldest, lacks] and sorted(p.name for p in (data / "backups").glob("*.tar.gz")) == [whole, newest]
