"""What an independent review of RC10D.2B found in it: pruning could delete the only complete backup, a clock that is one day behind was not noticed, and the
result of a check held for a file that had been changed. And the decision of the owner about passwords.

Every test whose name begins with ``test_defect_`` fails on 5eb0230, the version that was reviewed. Real processes, files and databases on this machine;
invented data; the clock is moved only inside the process of the test."""

from __future__ import annotations

import builtins
import gzip
import hashlib
import itertools
import json
import os
import random
import shutil
import sqlite3
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from airag.core.context import build_context
from airag.ops import backup, checks, datadir, policy
from airag.ops.backup import BackupError, create_backup
from conftest import TEST_PASSWORD, make_settings
from integration.test_rc7_data_safety import airag, fill
from rc10d2b_tools import (
    cloud,
    counted,
    damaged_in_the_middle,
    db,
    newer,
    put,
    repack,
    service,
    setting,
    spent,
    used,
    world,
)

DAY = 86400.0


# -- 1. pruning ------------------------------------------------------------------------------------------------------------------------
def upload(data: Path, c: str, state: str = "ok") -> None:
    """An uploaded file as the database knows it, and on the disk ``ok``, ``gone`` or ``bad`` (other bytes of the same length)."""
    raw, name = f"what was uploaded as {c}\n".encode() * 20, f"f_{c * 32}"
    p = data / "uploads" / f"{name}.bin"
    p.unlink(missing_ok=True)
    if state != "gone":
        p.write_bytes(raw if state == "ok" else raw.swapcase())
    db(data, ("INSERT OR IGNORE INTO files(id, owner_id, filename, size, sha256, storage_name, created_at) VALUES (?, (SELECT id FROM users LIMIT 1), 'n', ?, ?, ?, 1)",
              (name, len(raw), hashlib.sha256(raw).hexdigest(), f"{name}.bin")))


def holds(**how: str) -> Callable[[Path], None]:
    """The files a, b and c, all as they should be apart from those that are named."""
    def change(data: Path) -> None:
        for c in "abc":
            upload(data, c, how.get(c, "ok"))
    return change


def without_projects(data: Path) -> None:
    shutil.rmtree(data / "workspaces")


NAMES = {"backup": "airag-backup-{}", "before-upgrade": "airag-before-upgrade-{}", "without-workspaces": "airag-backup-without-workspaces-{}", "imported": "from-laptop-{}"}


def history(tmp_path: Path, *days: Callable[[Path], None], kind: str = "backup", change: Callable[[dict[str, Any], dict[str, bytes]], None] | None = None) -> tuple[Path, list[str]]:
    """One backup a day with the real command, oldest first. ``kind`` is what their names say."""
    data, names = tmp_path / "data", []
    if not data.exists():
        fill(data)
    for n, day in enumerate(days, 1):
        day(data)
        r = airag(data, "backup", "create", "--json", *(["--no-workspaces"] if kind == "without-workspaces" else []))
        assert r.returncode == 0, r.stderr
        stamp = f"202601{n:02}T000000Z"
        made, name = Path(json.loads(r.stdout)["path"]), NAMES[kind].format(stamp) + ".tar.gz"
        there = made.with_name(name)
        if change is None:
            made.rename(there)
        else:
            repack(made, there, change)
            made.unlink()
        if kind == "imported":  # only a check can know when it was made
            repack(there, there.with_suffix(".new"), lambda m, _, stamp=stamp: m.update(created_at_utc=stamp))  # type: ignore[misc]
            there.with_suffix(".new").rename(there)
        assert airag(data, "backup", "verify", name).returncode == 0
        names.append(name)
    return data, names


def prune(data: Path, *args: str) -> dict[str, Any]:
    """What a dry run says and what is then done have to be the same."""
    before = {p.name for p in (data / "backups").iterdir()}
    r = airag(data, "backup", "prune", *args, "--dry-run")
    assert r.returncode == 0, r.stderr
    assert {p.name for p in (data / "backups").iterdir()} == before, "a dry run deletes nothing"
    would = json.loads(r.stdout)
    r = airag(data, "backup", "prune", *args)
    assert r.returncode == 0, r.stderr
    done = json.loads(r.stdout)
    assert done.pop("deleted") == would.pop("would_delete") and done == would
    return {**done, "deleted": sorted(before - {p.name for p in (data / "backups").iterdir()})}


@pytest.mark.parametrize("keep", ["1", "2"])
def test_defect_two_incomplete_ones_do_not_replace_a_complete_one(tmp_path: Path, keep: str) -> None:
    """The finding: the newest lacks a, the one before lacks b. Together they hold both, and neither brings back the installation."""
    data, names = history(tmp_path, holds(), holds(b="gone"), holds(a="gone"))
    found = prune(data, "--keep", keep)
    assert found["deleted"] == [] and found["kept_as_last_complete"] == [names[0]]
    new = tmp_path / "new"
    r = airag(new, "backup", "restore", str(data / "backups" / names[0]))
    assert r.returncode == 0 and "INCOMPLETE" not in r.stdout, r.stdout + r.stderr
    assert {p.name[2] for p in (new / "uploads").iterdir()} >= {"a", "b", "c"}


@pytest.mark.parametrize("days, kept", [
    # what was wrong in each, oldest first; and which ones stay with "keep 1"
    (({}, {"a": "gone"}, {"b": "gone"}, {"a": "gone"}), [0, 2, 3]),                      # the complete one, the newest with a, the newest
    (({}, {"a": "bad"}, {"b": "bad"}, {"a": "bad", "b": "bad"}), [0, 1, 2, 3]),          # damaged is as bad as missing
    (({}, {"a": "gone"}, {"a": "bad"}, {"a": "gone"}), [0, 3]),                          # the same file, in both ways
    (({}, {}, {"a": "gone", "b": "gone"}, {"b": "gone", "c": "gone"}, {"c": "gone", "a": "gone"}), [1, 2, 3, 4]),  # overlapping
    (({"a": "gone"}, {}, {"b": "gone"}, {}), [3]),                                       # a newer complete one ends it
    (({"a": "gone"}, {"b": "gone"}, {"c": "gone"}), [1, 2]),                             # none is complete: single files as before
])
def test_what_stays_when_newer_ones_lack_different_files(tmp_path: Path, days: tuple[dict[str, str], ...], kept: list[int]) -> None:
    data, names = history(tmp_path, *(holds(**d) for d in days))
    assert prune(data, "--keep", "1")["deleted"] == [n for i, n in enumerate(names) if i not in kept]


def test_defect_the_rule_holds_for_every_history(tmp_path: Path) -> None:
    """Invented histories, compared with the rule in other words. Sixty of them, always the same ones."""
    data = tmp_path / "data"
    fill(data)
    s, made, rnd = make_settings(tmp_path, data_dir=data), {}, random.Random(4)
    kinds = [dict(zip("abc", x, strict=True)) for x in itertools.product(("ok", "ok", "gone", "bad"), repeat=3)]
    for n in range(60):
        days = [rnd.choice(kinds) if rnd.random() < 0.8 else dict.fromkeys("abc", "ok") for _ in range(rnd.randint(2, 7))]
        cut = {i for i in range(len(days) - 1) if rnd.random() < 0.15}  # archives that are damaged themselves; never the newest
        keep = rnd.randint(1, 3)
        shutil.rmtree(s.backups_dir, ignore_errors=True)
        s.backups_dir.mkdir()
        for i, d in enumerate(days):
            key = tuple(d.values())
            if key not in made:
                holds(**d)(data)
                made[key] = create_backup(s, tmp_path / f"{len(made)}.tar.gz").read_bytes()
            (s.backups_dir / f"airag-backup-202601{i + 1:02}T000000Z.tar.gz").write_bytes(made[key][:-70] if i in cut else made[key])
        names = sorted(p.name for p in s.backups_dir.iterdir())
        backup.prune_backups(s, keep)
        stays = {names.index(p.name) for p in s.backups_dir.iterdir()}
        good = [i for i in range(len(days)) if i not in cut]
        whole = [i for i in good if set(days[i].values()) == {"ok"}]
        must = {*good[-keep:], *whole[-1:]}
        for c, state in days[-1].items():
            if state != "ok" and not any(days[i][c] == "ok" for i in good[-keep:]):
                must |= set([i for i in good if days[i][c] == "ok"][-1:])
        if len(days) <= keep:
            must = set(range(len(days)))
        case = (n, keep, days, cut)
        assert must <= stays, case
        assert stays - must <= cut, f"more than the rule asks for: {case}"  # a damaged one is named, never deleted


def test_defect_a_damaged_one_in_between_is_not_the_recovery_point(tmp_path: Path) -> None:
    data, names = history(tmp_path, holds(), holds(), holds(b="gone"), holds(a="gone"))
    p = data / "backups" / names[1]
    p.write_bytes(p.read_bytes()[:-60])
    found = prune(data, "--keep", "1")
    assert found["deleted"] == [] and found["damaged"] == [names[1]] and found["kept_as_last_complete"] == [names[0]]


@pytest.mark.parametrize("kind, flag", [("imported", "--imported"), ("before-upgrade", "--before-upgrade"), ("without-workspaces", "")])
def test_defect_every_kind_keeps_its_own_complete_one(tmp_path: Path, kind: str, flag: str) -> None:
    data, names = history(tmp_path, holds(), holds(b="gone"), holds(a="gone"), kind=kind)
    found = prune(data, "--keep", "1", *filter(None, [flag]))
    assert found["deleted"] == [] and found["kept_as_last_complete"] == [names[0]]


def test_defect_renamed_ones_are_treated_alike(tmp_path: Path) -> None:
    data, names = history(tmp_path, holds(), holds(b="gone"), holds(a="gone"))
    for n, new in zip(names, ("first.tar.gz", "second.tar.gz", "third.tar.gz"), strict=True):
        (data / "backups" / n).rename(data / "backups" / new)
        assert airag(data, "backup", "verify", new).returncode == 0
        time.sleep(1.1)  # all three are from the same second, and then the time of the file decides
        os.utime(data / "backups" / new)
    assert prune(data, "--keep", "1", "--imported")["deleted"] == []


def test_defect_one_without_the_files_of_projects_does_not_replace_one_with_them(tmp_path: Path) -> None:
    """Under a name that somebody gave them, both kinds lie side by side."""
    data, (whole,) = history(tmp_path, holds())
    (data / "backups" / whole).rename(data / "backups" / "whole.tar.gz")
    made = Path(json.loads(airag(data, "backup", "create", "--no-workspaces", "--json").stdout)["path"])
    made.rename(made.with_name("later.tar.gz"))
    os.utime(made.with_name("whole.tar.gz"), (1, 1))
    assert prune(data, "--keep", "1", "--imported")["deleted"] == []


def test_defect_one_that_this_version_cannot_use_is_no_recovery_point(tmp_path: Path) -> None:
    """After a return to an older version the newest backups are those of the newer one."""
    def of_newer(m: dict[str, Any], members: dict[str, bytes]) -> None:
        f = tmp_path / "x.db"
        f.write_bytes(members["data/airag.db"])
        newer(f)
        members["data/airag.db"] = f.read_bytes()

    data, names = history(tmp_path, holds(), holds())
    p = data / "backups" / names[1]
    repack(p, tmp_path / "x.tar.gz", of_newer).replace(p)
    found = prune(data, "--keep", "1")
    assert found["deleted"] == [] and found["kept_as_last_complete"] == [names[0]]


def test_a_complete_one_is_kept_once_and_not_for_ever(tmp_path: Path) -> None:
    """The control: what a user has deleted long ago, and everything before the newest complete one, goes as it always did."""
    data, names = history(tmp_path, holds(), holds(a="gone"), holds(b="gone"), holds())
    db(data, "DELETE FROM files WHERE id LIKE 'f_aaa%'")
    (data / "uploads" / f"f_{'a' * 32}.bin").unlink()
    last = Path(json.loads(airag(data, "backup", "create", "--json").stdout)["path"]).name
    assert prune(data, "--keep", "1")["deleted"] == names and [p.name for p in (data / "backups").iterdir()] == [last]


def _older(m: dict[str, Any], _: dict[str, bytes]) -> None:
    """As RC7 to RC10D.2A wrote them: how many files are missing, not which, and nothing about damaged ones."""
    m.pop("lacking")
    m.pop("damaged")
    m["minor"] = 1


@pytest.mark.parametrize("change", [None, _older])
def test_defect_a_full_disk_is_no_reason_to_guess(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: Any) -> None:
    """Without room to unpack a database, an archive of this version still tells what it lacks. An older one does not, and then nothing is deleted."""
    data, names = history(tmp_path, holds(), holds(b="bad"), holds(a="bad"), change=change)
    s = make_settings(tmp_path, data_dir=data)

    def full(*_: Any, **__: Any) -> None:
        raise backup.NotEnoughSpace("not enough free space")

    monkeypatch.setattr(backup, "_Unpacker", full)
    for dry in (True, False):
        if change is None:
            found = backup.prune_backups(s, 1, dry_run=dry)
            assert found["would_delete" if dry else "deleted"] == [] and found["kept_as_last_complete"] == [names[0]]
        else:
            with pytest.raises(BackupError, match="Nothing was deleted"):
                backup.prune_backups(s, 1, dry_run=dry)
    assert sorted(p.name for p in s.backups_dir.iterdir()) == names
    assert all(b["condition"] != "damaged" for b in backup.list_backups(s.backups_dir)), "a full disk says nothing about a backup"


def test_a_full_disk_does_not_keep_archives_of_this_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data, names = history(tmp_path, holds(), holds(a="gone"), holds())
    monkeypatch.setattr(backup, "_Unpacker", lambda *_: (_ for _ in ()).throw(backup.NotEnoughSpace("full")))
    assert backup.prune_backups(make_settings(tmp_path, data_dir=data), 1)["deleted"] == names[1::-1]


def test_defect_the_daily_timer_follows_the_same_rule(tmp_path: Path) -> None:
    """deploy/systemd/airag-backup.service: first ``prune 6``, then a backup. For two weeks one of two files is always missing."""
    data, names = history(tmp_path, holds())
    for day in range(2, 11):
        holds(**{"a" if day % 2 else "b": "gone"})(data)
        airag(data, "backup", "prune", "--keep", "2")
        made = Path(json.loads(airag(data, "backup", "create", "--json").stdout)["path"])
        made.rename(made.with_name(f"airag-backup-202601{day:02}T000000Z.tar.gz"))
        left = sorted(p.name for p in (data / "backups").iterdir())
        assert names[0] in left and len(left) <= 4, (day, left)


def test_defect_an_old_archive_that_cannot_tell_is_not_called_complete(tmp_path: Path) -> None:
    """Before RC7 an archive did not say that a directory was empty, so a project without files may be empty or lost."""
    def rc6(m: dict[str, Any], members: dict[str, bytes]) -> None:
        for k in ("lacking", "damaged", "missing", "dirs", "links"):
            m.pop(k)
        gone = [a for a in members if a.startswith("data/workspaces/")]
        m["files"] = [f for f in m["files"] if f["path"] not in gone]
        for a in gone:
            members.pop(a)

    data, names = history(tmp_path, holds(), holds())
    p = data / "backups" / names[1]
    repack(p, tmp_path / "x.tar.gz", rc6).replace(p)
    assert prune(data, "--keep", "1")["deleted"] == []


# -- 2. the clock ------------------------------------------------------------------------------------------------------------------------
def day(ahead: int) -> str:
    return datetime.fromtimestamp(time.time() + ahead * DAY, UTC).strftime("%Y-%m-%d")


@pytest.fixture
def quiet(tmp_path: Path) -> Path:
    """An installation in which nothing was counted yet."""
    d = tmp_path / "data"
    world(d)
    db(d, "DELETE FROM provider_usage", "DELETE FROM research_usage", "DELETE FROM provider_requests")
    return d


def made_by(data: Path) -> str:
    return Path(json.loads(airag(data, "backup", "create", "--json").stdout)["path"]).name


def ok(data: Path, *args: str) -> str:
    r = airag(data, *args)
    assert r.returncode == 0, r.stderr
    return r.stdout


@pytest.fixture
def at(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str], None]]:
    """Sets the clock of this process: "2027-01-31 23:59:59"."""
    real = time.time
    shift = [0.0]
    monkeypatch.setattr(time, "time", lambda: real() + shift[0])

    def to(text: str) -> None:
        shift[0] = datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp() - real()

    yield to


def only(data: Path, table: str, ahead: int, n: int = 50) -> None:
    used(data, n, day=day(ahead))
    db(data, "DELETE FROM research_usage" if table == "provider_usage" else "DELETE FROM provider_usage")


@pytest.mark.parametrize("table", ["provider_usage", "research_usage"])
@pytest.mark.parametrize("ahead", [1, 2, 40])
def test_defect_a_count_on_a_day_to_come_is_noticed(quiet: Path, table: str, ahead: int) -> None:
    only(quiet, table, ahead)
    said = ok(quiet, "backup", "restore", made_by(quiet), "--force")
    assert setting(quiet, "recovery_hold") and "clock" in said, said


@pytest.mark.parametrize("table", ["provider_usage", "research_usage"])
@pytest.mark.parametrize("ahead", [0, -1, -40])
def test_a_count_of_today_or_before_holds_nothing(quiet: Path, table: str, ahead: int) -> None:
    only(quiet, table, ahead)
    ok(quiet, "backup", "restore", made_by(quiet), "--force")
    assert setting(quiet, "recovery_hold") is None


def test_defect_a_cost_on_a_day_to_come_is_noticed(quiet: Path) -> None:
    """The ledger knows it as well, for a provider that has been deleted since for example."""
    spent(quiet, 0.5, at=time.time() + DAY)
    said = ok(quiet, "backup", "restore", made_by(quiet), "--force")
    assert setting(quiet, "recovery_hold") and "clock" in said


@pytest.mark.parametrize("counted_at, now_, behind", [
    ("2027-01-31 23:59:59", "2027-01-31 23:59:59", False), ("2027-01-31 23:59:59", "2027-02-01 00:00:00", False),
    ("2027-02-01 00:00:00", "2027-01-31 23:59:59", True), ("2027-02-01 00:00:00", "2027-02-01 00:00:00", False),
    ("2028-01-01 00:00:01", "2027-12-31 23:59:59", True), ("2028-02-29 12:00:00", "2028-02-28 12:00:00", True), ("2028-02-29 12:00:00", "2028-03-01 00:00:00", False)])
def test_defect_the_day_ends_at_midnight_in_utc(quiet: Path, at: Callable[[str], None], counted_at: str, now_: str, behind: bool) -> None:
    at(counted_at)
    only(quiet, "provider_usage", 0)
    at(now_)
    conn = sqlite3.connect(quiet / "airag.db")
    try:
        assert policy.clock_is_behind(conn) is behind
    finally:
        conn.close()


def allowance(data: Path, tmp_path: Path) -> tuple[int, int, float, float]:
    """What the application itself counts as used: requests, questions, dollars today, dollars this month."""
    ctx = build_context(make_settings(tmp_path, data_dir=data))
    try:
        money = ctx.providers.costs.spent(ctx.providers.get_config("far"))
        return ctx.providers.usage_today("far")["requests"], ctx.research.used_today("sx"), money["daily"], money["monthly"]
    finally:
        ctx.db.close()


def test_defect_what_was_used_on_a_day_to_come_is_used_up_today(quiet: Path, tmp_path: Path, at: Callable[[str], None]) -> None:
    """The clock is set back over midnight and over the end of a month, and set right again. Without any restore."""
    at("2027-02-01 00:10:00")
    used(quiet, 50)
    spent(quiet, 4.0)
    at("2027-01-31 23:50:00")
    used(quiet, 3)
    assert allowance(quiet, tmp_path) == (53, 53, 4.0, 4.0), "the allowance of 50 is used up, whatever day it is"
    at("2027-02-01 00:20:00")
    assert allowance(quiet, tmp_path) == (50, 50, 4.0, 4.0), "the three are of the day before"
    at("2027-02-02 00:00:00")
    assert allowance(quiet, tmp_path) == (0, 0, 0.0, 4.0), "a new day begins at nothing, and the month goes on"
    at("2027-03-01 00:00:00")
    assert allowance(quiet, tmp_path) == (0, 0, 0.0, 0.0)


def test_defect_the_limits_themselves_refuse(quiet: Path, tmp_path: Path) -> None:
    """Not only what is shown: the place where a request is counted before it leaves."""
    from airag.providers.base import ProviderError

    put(quiet, cloud(daily_request_limit=50))
    service(quiet, limit=50)
    used(quiet, 50, day=day(1))
    ctx = build_context(make_settings(tmp_path, data_dir=quiet))
    try:
        with pytest.raises(ProviderError, match="limit of 50 requests a day"):
            ctx.providers._count(ctx.providers.get_config("far"))
        assert "limit of 50 questions a day" in ctx.research.unusable(ctx.research.service("sx"))
    finally:
        ctx.db.close()


def test_defect_undoing_and_repeating_do_not_open_it(quiet: Path, tmp_path: Path) -> None:
    only(quiet, "provider_usage", 1)
    name = made_by(quiet)
    for _ in range(2):
        ok(quiet, "backup", "restore", name, "--force")
        assert setting(quiet, "recovery_hold")
    ok(quiet, "backup", "undo-restore")
    assert setting(quiet, "recovery_hold")
    assert allowance(quiet, tmp_path)[0] == 50, "not 150"


def test_defect_reconciling_ends_the_hold_and_opens_nothing(quiet: Path, tmp_path: Path) -> None:
    """The hold has an end, and what is counted on a day to come still counts after it."""
    only(quiet, "provider_usage", 1, n=30)
    ok(quiet, "backup", "restore", made_by(quiet), "--force")
    shown = ok(quiet, "reconcile")
    assert "30 request(s)" in shown and "still to come" in shown, shown
    assert airag(quiet, "reconcile", "--requests-today", "far=20", "--confirm").returncode == 1, "fewer than are recorded"
    ok(quiet, "reconcile", "--requests-today", "far=40", "--confirm")
    assert setting(quiet, "recovery_hold") is None and allowance(quiet, tmp_path)[0] == 40, "all in all, not 70"


def test_the_money_was_counted_already(quiet: Path, tmp_path: Path) -> None:
    """The control: a budget asks for everything since midnight, and so for what is dated later."""
    spent(quiet, 2.0, at=time.time() + DAY)
    assert allowance(quiet, tmp_path)[2] == 2.0 and allowance(quiet, tmp_path)[3] == 2.0


def test_defect_a_clock_that_runs_ahead_forgets_no_costs(quiet: Path, at: Callable[[str], None], tmp_path: Path) -> None:
    """A restore takes over the costs of two months. With a clock that is a year ahead, those of today were older than that."""
    name = made_by(quiet)
    spent(quiet, 3.0)
    now_ = time.time()
    at(datetime.fromtimestamp(now_ + 365 * DAY, UTC).strftime("%Y-%m-%d %H:%M:%S"))
    backup.restore_backup(quiet / "backups" / name, quiet, force=True)
    at(datetime.fromtimestamp(now_, UTC).strftime("%Y-%m-%d %H:%M:%S"))
    assert allowance(quiet, tmp_path)[3] == 3.0


def test_defect_the_page_says_that_the_clock_is_behind(quiet: Path, tmp_path: Path) -> None:
    used(quiet, 5, day=day(1))
    assert any(c["name"] == "clock" and c["status"] == "warn" for c in checks.preflight(make_settings(tmp_path, data_dir=quiet)))


# -- 3. what a check proves, and for how long ----------------------------------------------------------------------------------------------
def other_time(raw: bytes) -> bytes:
    """Another archive of the same length that is good as well: gzip writes down when it was made."""
    return raw[:4] + b"\x01\x02\x03\x04" + raw[8:]


def tamper(p: Path, change: Callable[[bytes], bytes], how: str) -> None:
    """Size and time of the file are the same afterwards."""
    st, raw = p.stat(), change(p.read_bytes())
    if how == "in place":
        p.write_bytes(raw)
    else:
        p.with_name("other").write_bytes(raw)
        os.utime(p.with_name("other"), ns=(st.st_atime_ns, st.st_mtime_ns))
        p.with_name("other").rename(p)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert (p.stat().st_size, p.stat().st_mtime_ns) == (st.st_size, st.st_mtime_ns)


@pytest.mark.parametrize("change", [damaged_in_the_middle, other_time])
@pytest.mark.parametrize("how", ["in place", "another file"])
def test_defect_the_result_of_a_check_ends_with_the_file_that_was_checked(tmp_path: Path, how: str, change: Callable[[bytes], bytes]) -> None:
    data = tmp_path / "data"
    world(data)
    name = made_by(data)
    ok(data, "backup", "verify", name)
    assert "good when it was checked" in ok(data, "backup", "list"), "what was found then, and not what is now"
    tamper(data / "backups" / name, change, how)
    line = ok(data, "backup", "list")
    assert "good" not in line and "not checked" in line and "changed since" in line, line
    b = json.loads(ok(data, "backup", "list", "--json"))[0]
    assert (b["condition"], b["changed_since_check"], b["check"]) == ("not checked", True, None)
    s = make_settings(tmp_path, data_dir=data)
    said = [c for c in checks.preflight(s) if c["name"] == "backup"]
    assert said and all(c["status"] == "warn" for c in said) and any(name in c["message"] and "changed since" in c["message"] for c in said), said
    r = airag(data, "backup", "verify", name)
    assert r.returncode == (1 if change is damaged_in_the_middle else 0), "only reading it tells"
    b = json.loads(ok(data, "backup", "list", "--json"))[0]
    assert b["condition"] == ("damaged" if change is damaged_in_the_middle else "good") and not b["changed_since_check"]


def test_defect_the_administration_does_not_call_it_good(app_ctx: Any) -> None:
    client, ctx = app_ctx
    name = Path(backup.run_backup(ctx.settings)["path"]).name
    f = client.get("/api/admin/operations").json()["backups"]["files"][0]
    assert f["condition"] == "good" and f["check"]["at"] and not f["changed_since_check"]
    tamper(ctx.settings.backups_dir / name, damaged_in_the_middle, "in place")
    o = client.get("/api/admin/operations").json()
    f = o["backups"]["files"][0]
    assert f["condition"] == "not checked" and f["changed_since_check"] and f["check"] is None
    assert o["backups"]["last"]["unchanged"] is False, "the sentence about the last backup knows it too"
    assert any(c["name"] == "backup" and c["status"] == "warn" for c in o["checks"])


@pytest.mark.parametrize("record", ["size and time", "nothing"])
def test_defect_a_record_of_an_older_version_proves_nothing(tmp_path: Path, record: str) -> None:
    """It cannot say which file it was about. What it said is still shown, as what it is."""
    data = tmp_path / "data"
    world(data)
    name = made_by(data)
    state = datadir.read_state(data)
    st = (data / "backups" / name).stat()
    c = state["checks"][name]
    c.pop("file")
    if record == "size and time":
        c["file"] = [st.st_size, st.st_mtime_ns]
    datadir.write_json(data / "ops" / "state.json", state)
    b = backup.list_backups(data / "backups")[0]
    assert (b["condition"], b["changed_since_check"]) == ("not checked", False) and b["earlier_check"]["condition"] == "good"
    assert "older version" in ok(data, "backup", "list")
    said = [x for x in checks.preflight(make_settings(tmp_path, data_dir=data)) if x["name"] == "backup"]
    assert any(x["status"] == "warn" and "verify" in x["message"] for x in said), said
    ok(data, "backup", "verify", name)
    assert backup.list_backups(data / "backups")[0]["condition"] == "good"


def test_defect_a_file_that_is_replaced_during_its_check_does_not_get_the_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "data"
    world(data)
    s = make_settings(tmp_path, data_dir=data)
    a = create_backup(s)
    real = backup._integrity

    def meanwhile(f: Path) -> str:
        tamper(a, damaged_in_the_middle, "another file")
        return real(f)

    monkeypatch.setattr(backup, "_integrity", meanwhile)
    info = backup.verify_backup(a, scratch=s.tmp_dir)
    backup.note_check(s, a.name, True, info=info)
    assert backup.list_backups(s.backups_dir)[0]["condition"] == "not checked"


def test_a_damaged_byte_is_noticed_or_changes_nothing(quiet: Path, tmp_path: Path) -> None:
    """Every fortieth byte. A run on GitHub has shown that an archive can be accepted although a byte is another one: what came out of it was the same."""
    s = make_settings(tmp_path, data_dir=quiet)
    raw, one = create_backup(s).read_bytes(), tmp_path / "one.tar.gz"
    content, noticed, tried = gzip.decompress(raw), 0, range(0, len(raw), 40)
    for i in tried:
        one.write_bytes(raw[:i] + bytes([raw[i] ^ 0xFF]) + raw[i + 1:])
        try:
            backup.verify_backup(one)
        except BackupError:
            noticed += 1
        else:
            assert gzip.decompress(one.read_bytes()) == content, i
    assert noticed > len(tried) * 0.9


def test_what_depends_on_a_backup_reads_it_whatever_the_record_says(tmp_path: Path) -> None:
    """Restore, pruning and the search for a way back never asked the record. The record is forged here to say that the damaged file was checked."""
    data = tmp_path / "data"
    world(data)
    old, name = made_by(data), ""
    (data / "backups" / old).rename(data / "backups" / "airag-backup-20260101T000000Z.tar.gz")
    name = made_by(data)
    p = data / "backups" / name
    tamper(p, damaged_in_the_middle, "in place")
    s = make_settings(tmp_path, data_dir=data)
    backup.note_check(s, name, True)
    assert backup.list_backups(s.backups_dir)[0]["condition"] == "good", "so the record says"
    assert airag(data, "backup", "restore", name, "--force").returncode == 1
    r = airag(data, "backup", "prune", "--keep", "1")
    assert r.returncode == 1 and "Nothing was deleted" in r.stderr
    point = p.with_name("airag-before-upgrade-20260105T000000Z.tar.gz")
    p.rename(point)
    backup.note_check(s, point.name, True)
    with pytest.raises(BackupError, match="no usable backup"):
        backup.recovery_point(s, 18)


def test_looking_at_the_page_reads_no_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the metadata, however often and however many there are."""
    data = tmp_path / "data"
    world(data)
    s = make_settings(tmp_path, data_dir=data)
    for _ in range(3):
        create_backup(s)
    opened: list[str] = []
    real = builtins.open

    def watch(f: Any, *a: Any, **kw: Any) -> Any:
        opened.append(str(f))
        return real(f, *a, **kw)

    monkeypatch.setattr(builtins, "open", watch)
    monkeypatch.setattr(gzip, "open", watch)
    assert len(backup.list_backups(s.backups_dir)) == 3 and checks.preflight(s)
    assert not [f for f in opened if f.endswith(".tar.gz")]


def test_defect_one_in_another_place_counts_only_as_long_as_it_is_that_file(tmp_path: Path) -> None:
    data = tmp_path / "data"
    world(data)
    s = make_settings(tmp_path, data_dir=data)
    a = create_backup(s, tmp_path / "disk" / "b.tar.gz")
    said = lambda: [c["status"] for c in checks.preflight(s) if c["name"] == "backup"]  # noqa: E731
    assert said() == ["ok"]
    tamper(a, damaged_in_the_middle, "another file")
    assert said() == ["warn"]


# -- the decisions of the owner ------------------------------------------------------------------------------------------------------------
def accounts(data: Path) -> dict[str, tuple[str, int]]:
    return {r[0]: (r[1], r[2]) for r in db(data, "SELECT username, password_hash, disabled FROM users")}


NEW = "a password that is newer 1"


def set_password(data: Path, name: str, password: str = NEW) -> None:
    r = airag(data, "user", "set-password", name, "--password-stdin", stdin=password + "\n")
    assert r.returncode == 0, r.stderr


def signs_in(data: Path, tmp_path: Path, name: str, password: str) -> bool:
    ctx = build_context(make_settings(tmp_path, data_dir=data))
    try:
        return ctx.auth.authenticate(name, password) is not None
    finally:
        ctx.db.close()


@pytest.fixture
def people(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    world(data)
    for name in ("bob", "carol"):
        assert airag(data, "user", "create", name, "--password-stdin", stdin=TEST_PASSWORD + "\n").returncode == 0
    return data


def test_defect_a_restore_does_not_bring_back_an_earlier_password(people: Path, tmp_path: Path) -> None:
    name = made_by(people)
    set_password(people, "bob")
    ok(people, "user", "disable", "carol")
    set_password(people, "carol")
    before = accounts(people)
    db(people, "INSERT INTO sessions(token_hash, user_id, csrf_token, created_at, last_seen_at, expires_at) SELECT 't', id, 'c', 1, 1, 9e9 FROM users LIMIT 1")
    said = ok(people, "backup", "restore", name, "--force")
    assert accounts(people) == before, "and who was locked out stays so"
    assert "2 account(s) keep their present password" in said, said
    assert db(people, "SELECT COUNT(*) FROM sessions")[0][0] == 0
    assert signs_in(people, tmp_path, "bob", NEW) and not signs_in(people, tmp_path, "bob", TEST_PASSWORD) and not signs_in(people, tmp_path, "carol", NEW)


def test_defect_undoing_it_keeps_the_newest_password_too(people: Path, tmp_path: Path) -> None:
    ok(people, "backup", "restore", made_by(people), "--force")
    set_password(people, "bob")
    ok(people, "backup", "undo-restore")
    assert signs_in(people, tmp_path, "bob", NEW) and not signs_in(people, tmp_path, "bob", TEST_PASSWORD)


def test_undoing_a_restore_of_an_older_version_keeps_the_password_of_before(people: Path, tmp_path: Path) -> None:
    """There the restored data has the password of the backup, which is the older one. What was moved aside has the newer. Since RC10D.3A it waits for a confirmation: an older
    version has not written down which password it has put in place, so nobody can tell this from one that was given up since."""
    name = made_by(people)
    set_password(people, "bob")
    newest = accounts(people)["bob"][0]
    ok(people, "backup", "restore", name, "--force")
    db(people, ("UPDATE users SET password_hash=?, updated_at=1 WHERE username='bob'", (accounts(people)["alice"][0],)))
    base = json.loads(db(people, "SELECT value_json FROM settings WHERE key='recovery_base'")[0][0])
    db(people, ("UPDATE settings SET value_json=? WHERE key='recovery_base'", (json.dumps({a: {k: v for k, v in b.items() if k != "sign_in"} for a, b in base.items()}),)))
    said = ok(people, "backup", "undo-restore")
    assert accounts(people)["bob"][0] == "held$" + newest and "SIGN-IN WAITS: 1 account(s)" in said, said
    ok(people, "user", "confirm", "bob")
    assert signs_in(people, tmp_path, "bob", NEW)


@pytest.mark.parametrize("what", ["another account with this name", "a damaged table", "no password that can be read"])
def test_an_account_that_is_not_surely_the_same_gets_no_password(people: Path, tmp_path: Path, what: str) -> None:
    """Then nobody knows whether the one of the backup is still good. Until RC10D.3A it applied, and the person was told; the owner has decided that it waits."""
    name = made_by(people)
    earlier = accounts(people)["bob"][0]
    if what == "another account with this name":
        db(people, "DELETE FROM users WHERE username='bob'")
        assert airag(people, "user", "create", "bob", "--password-stdin", stdin=NEW + "\n").returncode == 0
    elif what == "no password that can be read":
        db(people, "UPDATE users SET password_hash='scrypt$' WHERE username='bob'")
    else:
        set_password(people, "bob")
        (page,), (size,) = db(people, "SELECT rootpage FROM sqlite_master WHERE name='sqlite_autoindex_users_2'")[0], db(people, "PRAGMA page_size")[0]
        raw = bytearray((people / "airag.db").read_bytes())
        raw[raw.index(b"bob", (page - 1) * size, page * size)] ^= 1  # one bit, in the index by name
        (people / "airag.db").write_bytes(raw)
        assert db(people, "PRAGMA integrity_check(users)")[0][0] != "ok"
    said = ok(people, "backup", "restore", name, "--force")
    assert accounts(people)["bob"][0] == "held$" + earlier and "SIGN-IN WAITS" in said and "bob" in said.split("lets nobody in: ")[1].splitlines()[0], said
    assert not signs_in(people, tmp_path, "bob", TEST_PASSWORD) and not signs_in(people, tmp_path, "bob", NEW)


def test_defect_on_another_machine_it_is_said_whose_passwords_these_are(people: Path, tmp_path: Path) -> None:
    said = ok(tmp_path / "new", "backup", "restore", str(people / "backups" / made_by(people)))
    assert "SIGN-IN WAITS: 3 account(s) came back with the password of the backup" in said and "user set-password" in said and "user confirm" in said, said
    assert not signs_in(tmp_path / "new", tmp_path, "bob", TEST_PASSWORD), "said was not enough: since RC10D.3A they wait"
    ok(tmp_path / "new", "user", "confirm", "bob")
    assert signs_in(tmp_path / "new", tmp_path, "bob", TEST_PASSWORD), "nobody is locked out for good"


def test_defect_an_accepted_incomplete_recovery_point_is_named_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Whoever accepts it is told after the upgrade, too, what it cannot bring back."""
    from airag.db import migrate
    from airag.ops import upgrade

    data = tmp_path / "data"
    fill(data)
    upload(data, "a", "gone")
    s, every = make_settings(tmp_path, data_dir=data), migrate.available_migrations()
    more = [*every, (every[-1][0] + 1, "9999_later", "CREATE TABLE invented (x);")]
    for m in (migrate, upgrade):
        monkeypatch.setattr(m, "available_migrations", lambda: more)
    with pytest.raises(upgrade.UpgradeError, match="accept-incomplete-backup"):
        upgrade.bring_up_to_date(s)
    caplog.set_level("WARNING", logger="airag")  # an earlier test may have left it at ERROR
    done = upgrade.bring_up_to_date(s, accept_incomplete=True)
    assert len(done["cannot_be_brought_back"]) == 1 and "f_" + "a" * 32 in done["cannot_be_brought_back"][0]
    assert any("cannot be brought back" in r.getMessage() for r in caplog.records)


def test_what_it_counts_is_what_the_helpers_count(quiet: Path, tmp_path: Path) -> None:
    used(quiet, 7)
    assert allowance(quiet, tmp_path)[0] == counted(quiet)["requests"] == 7
