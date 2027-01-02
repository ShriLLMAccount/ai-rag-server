"""RC10D.3A: who can sign in after a restore, after one was undone, on another machine, and after the way back to an older version.

Real commands and real files in temporary directories. A test with ``defect`` in its name fails on the commit before this batch."""

from __future__ import annotations

import base64
import json
import random
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.core.context import build_context
from conftest import TEST_PASSWORD
from integration.test_rc7_data_safety import airag
from rc10d2b_tools import db, setting, world
from rc10d3a_tools import NEW, OTHER, account, make, restore, settings, sign_in, undo


def signs_in(data: Path, name: str, password: str) -> tuple[int, str]:
    """As a browser does it, at a server that was started anew."""
    ctx = build_context(settings(data))
    try:
        with TestClient(create_app(ctx, background=False), base_url="http://testserver") as client:
            r = sign_in(client, name, password)
            return r.status_code, r.json().get("code", "")
    finally:
        ctx.db.close()


IN, WAITS, NO = (200, ""), (403, "sign_in_held"), (401, "")


def say(data: Path, *args: str, stdin: str = "", code: int = 0) -> str:
    r = airag(data, *args, stdin=stdin)
    assert r.returncode == code, r.stdout + r.stderr
    return r.stdout + r.stderr


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """A machine with an administrator and an ordinary account."""
    data = tmp_path / "home"
    world(data)
    say(data, "user", "create", "bob", "--password-stdin", stdin=OTHER + "\n")
    return data


@pytest.fixture
def fresh(home: Path, tmp_path: Path) -> Path:
    """Its backup, restored on another machine with the command that the documents name."""
    data = tmp_path / "fresh"
    say(data, "backup", "restore", str(make(home)))
    return data


# -- another machine ------------------------------------------------------------------------------------------------------------------------
def test_defect_an_earlier_password_lets_nobody_in_on_another_machine(fresh: Path) -> None:
    assert (signs_in(fresh, "alice", TEST_PASSWORD), signs_in(fresh, "bob", OTHER)) == (WAITS, WAITS)
    assert signs_in(fresh, "bob", "not-the-password") == NO, "who does not know it is told nothing"
    assert signs_in(fresh, "alice", TEST_PASSWORD) == WAITS, "a restart ends nothing"


def test_defect_the_restore_names_who_waits_and_what_to_do(home: Path, tmp_path: Path) -> None:
    said = say(tmp_path / "fresh", "backup", "restore", str(make(home)))
    assert "SIGN-IN WAITS: 2 account(s)" in said and "alice (administrator)" in said and "user confirm" in said and "user set-password" in said, said
    listed = say(tmp_path / "fresh", "user", "list")
    assert listed.count("sign-in=waits for a confirmation") == 2
    shown = say(tmp_path / "fresh", "user", "confirm")
    assert "2 account(s) cannot sign in until somebody at the machine" in airag(tmp_path / "fresh", "preflight").stdout
    assert "administrator: providers, costs, workers and backups" in shown and "its own projects only" in shown and say(tmp_path / "fresh", "user", "list") == listed, "looking changes nothing"


def test_one_account_is_confirmed_and_the_other_gets_a_new_password(fresh: Path) -> None:
    assert "1 account(s) still wait" in say(fresh, "user", "confirm", "alice")
    assert (signs_in(fresh, "alice", TEST_PASSWORD), signs_in(fresh, "bob", OTHER)) == (IN, WAITS)
    say(fresh, "user", "set-password", "bob", "--password-stdin", stdin=NEW + "\n")
    assert (signs_in(fresh, "bob", OTHER), signs_in(fresh, "bob", NEW)) == (NO, IN)
    assert "does not wait" in say(fresh, "user", "confirm", "alice", code=1)
    actions = [r[0] for r in db(fresh, "SELECT action FROM audit_log WHERE actor = 'cli' ORDER BY id")]
    assert actions[-2:] == ["sign_in_confirmed", "password_set"]


def test_all_at_once_only_if_it_is_said(fresh: Path) -> None:
    say(fresh, "user", "create", "carol", "--password-stdin", stdin=OTHER + "\n")
    db(fresh, "UPDATE users SET disabled = 1, password_hash = 'held$' || password_hash WHERE username = 'carol'")
    assert "nothing was changed" in say(fresh, "user", "confirm", "--all", code=3) and signs_in(fresh, "alice", TEST_PASSWORD) == WAITS
    said = say(fresh, "user", "confirm", "--all", "--yes")
    assert "confirmed: alice, bob" in said and "left out" in said and "carol" in said
    assert (signs_in(fresh, "alice", TEST_PASSWORD), signs_in(fresh, "bob", OTHER), signs_in(fresh, "carol", OTHER)) == (IN, IN, NO)
    say(fresh, "user", "enable", "carol")
    assert signs_in(fresh, "carol", OTHER) == WAITS, "enabling an account says nothing about its password"


def test_confirming_several_names_is_all_or_nothing(fresh: Path) -> None:
    assert "no such user" in say(fresh, "user", "confirm", "alice", "nobody", code=1)
    assert signs_in(fresh, "alice", TEST_PASSWORD) == WAITS


def test_the_owner_of_the_machine_gets_in_without_any_earlier_password(fresh: Path) -> None:
    """The password is forgotten, or the only administrator has left: whoever has the machine makes an account, and no wait is in the way."""
    say(fresh, "user", "create", "--admin", "owner", "--password-stdin", stdin=NEW + "\n")
    assert signs_in(fresh, "owner", NEW) == IN and signs_in(fresh, "alice", TEST_PASSWORD) == WAITS
    say(fresh, "user", "set-password", "alice", "--password-stdin", stdin=NEW + "\n")
    assert signs_in(fresh, "alice", NEW) == IN


def test_signing_in_and_reconciling_are_two_questions(fresh: Path) -> None:
    hold = setting(fresh, "recovery_hold")
    say(fresh, "user", "confirm", "--all", "--yes")
    assert hold and setting(fresh, "recovery_hold") == hold and "Nothing leaves your own network" in say(fresh, "reconcile")
    db(fresh, "UPDATE users SET password_hash = 'held$' || password_hash WHERE username = 'bob'")
    say(fresh, "reconcile", "--confirm")
    assert setting(fresh, "recovery_hold") is None and signs_in(fresh, "bob", OTHER) == WAITS


@pytest.mark.parametrize("old", ["verify", "readable"])
def test_a_version_that_does_not_know_the_wait_lets_nobody_in(fresh: Path, old: str) -> None:
    """What the functions of the version before do with it: a downgrade or a rollback does not open what waits."""
    import hashlib
    import hmac

    def verify_password(password: str, encoded: str) -> bool:
        try:
            scheme, log2n, r, p, salt_b64, hash_b64 = encoded.split("$")
            if scheme != "scrypt":
                return False
            expected = base64.b64decode(hash_b64)
            actual = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt_b64), n=2 ** int(log2n), r=int(r), p=int(p), maxmem=128 * 1024 * 1024, dklen=len(expected))
            return hmac.compare_digest(actual, expected)
        except (ValueError, TypeError):
            return False

    def readable(encoded: object) -> bool:
        try:
            scheme, log2_n, r, p, salt, key = str(encoded).split("$")
            return scheme == "scrypt" and 0 < int(log2_n) < 25 and int(r) > 0 and int(p) > 0 and len(base64.b64decode(salt, validate=True)) >= 8 and len(base64.b64decode(key, validate=True)) >= 16
        except ValueError:
            return False

    stored = account(fresh, "alice")["password_hash"]
    assert not (verify_password(TEST_PASSWORD, stored) if old == "verify" else readable(stored))
    say(fresh, "user", "confirm", "alice")
    assert verify_password(TEST_PASSWORD, account(fresh, "alice")["password_hash"]), "and this is the function that lets somebody in"


def test_a_backup_of_a_machine_that_waits_waits_too(fresh: Path, tmp_path: Path) -> None:
    third = tmp_path / "third"
    say(third, "backup", "restore", str(make(fresh, "c.tar.gz")))
    assert signs_in(third, "alice", TEST_PASSWORD) == WAITS and account(third, "alice")["password_hash"].count("held$") == 1
    say(third, "user", "confirm", "alice")
    assert signs_in(third, "alice", TEST_PASSWORD) == IN


def test_repeating_the_restore_does_not_end_the_wait_and_does_not_undo_a_confirmation(home: Path, fresh: Path, tmp_path: Path) -> None:
    say(fresh, "user", "confirm", "alice")
    restore(tmp_path / "b.tar.gz", fresh)
    assert (signs_in(fresh, "alice", TEST_PASSWORD), signs_in(fresh, "bob", OTHER)) == (IN, WAITS)
    say(home, "user", "set-password", "bob", "--password-stdin", stdin=NEW + "\n")
    restore(make(home, "newer.tar.gz"), fresh)
    assert signs_in(fresh, "bob", NEW) == WAITS, "while nobody has decided, the password of the newest restore is the one in question"


def test_a_waiting_account_disabled_in_the_backup_stays_disabled(home: Path, tmp_path: Path) -> None:
    say(home, "user", "disable", "bob")
    fresh = tmp_path / "fresh"
    restore(make(home), fresh)
    assert "still disabled: bob" in say(fresh, "user", "confirm", "bob") and signs_in(fresh, "bob", OTHER) == NO


# -- the same machine -------------------------------------------------------------------------------------------------------------------------
def test_on_the_same_healthy_machine_nobody_waits_and_what_was_withdrawn_stays_so(home: Path) -> None:
    for name in ("carol", "dave"):
        say(home, "user", "create", "--admin", name, "--password-stdin", stdin=OTHER + "\n")
    archive = make(home)
    say(home, "user", "set-password", "bob", "--password-stdin", stdin=NEW + "\n")
    db(home, "UPDATE users SET is_admin = 0 WHERE username = 'carol'", "UPDATE users SET disabled = 1 WHERE username = 'dave'")
    restore(archive, home)
    assert [signs_in(home, *x) for x in (("alice", TEST_PASSWORD), ("bob", NEW), ("bob", OTHER), ("carol", OTHER), ("dave", OTHER))] == [IN, IN, NO, IN, NO]
    assert [account(home, x)["is_admin"] for x in ("alice", "carol")] == [1, 0]


def test_defect_an_account_that_was_deleted_does_not_come_back_to_life(home: Path) -> None:
    archive = make(home)
    db(home, "DELETE FROM users WHERE username = 'bob'")
    restore(archive, home)
    assert account(home, "bob")["disabled"] == 1
    say(home, "user", "enable", "bob")
    assert signs_in(home, "bob", OTHER) == WAITS


def test_defect_a_deleted_account_whose_name_was_given_to_somebody_else_does_not_come_back(home: Path) -> None:
    archive, before = make(home), account(home, "bob")["id"]
    db(home, "DELETE FROM users WHERE username = 'bob'")
    say(home, "user", "create", "bob", "--password-stdin", stdin=NEW + "\n")
    info = restore(archive, home)
    now_ = account(home, "bob")
    assert now_["id"] == before and now_["disabled"] == 1 and any("another one" in x for x in info["carried_over"])
    assert signs_in(home, "bob", OTHER) == signs_in(home, "bob", NEW) == NO


@pytest.mark.parametrize("damage", ["the table of accounts", "one password", "the whole database", "no database"])
def test_defect_when_the_present_accounts_cannot_be_read_everybody_concerned_waits(home: Path, damage: str) -> None:
    archive, file = make(home), home / "airag.db"
    if damage == "one password":
        db(home, "UPDATE users SET password_hash = 'scrypt$' WHERE username = 'bob'")
    elif damage == "the table of accounts":
        (page,), (size,) = db(home, "SELECT rootpage FROM sqlite_master WHERE name='sqlite_autoindex_users_2'")[0], db(home, "PRAGMA page_size")[0]
        raw = bytearray(file.read_bytes())
        raw[raw.index(b"bob", (page - 1) * size, page * size)] ^= 1
        file.write_bytes(raw)
    elif damage == "the whole database":
        file.write_bytes(b"no database any more" * 500)
    else:
        file.unlink()
    for x in ("airag.db-wal", "airag.db-shm"):
        (home / x).unlink(missing_ok=True)
    restore(archive, home)
    assert signs_in(home, "bob", OTHER) == WAITS
    assert signs_in(home, "alice", TEST_PASSWORD) == (IN if damage == "one password" else WAITS)


def test_defect_data_of_another_installation_gives_nobody_a_way_in(home: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    world(other)
    restore(make(home), other)
    assert signs_in(other, "alice", TEST_PASSWORD) == signs_in(other, "bob", OTHER) == WAITS
    undo(other)
    assert signs_in(other, "alice", TEST_PASSWORD) == IN, "this one was never in question on this machine"


# -- undoing ----------------------------------------------------------------------------------------------------------------------------------------
def test_undoing_a_restore_changes_no_password_that_nobody_has_changed(home: Path) -> None:
    archive = make(home)
    say(home, "user", "set-password", "bob", "--password-stdin", stdin=NEW + "\n")
    say(home, "user", "create", "carol", "--password-stdin", stdin=OTHER + "\n")
    restore(archive, home)
    undo(home)
    assert [signs_in(home, *x) for x in (("alice", TEST_PASSWORD), ("bob", NEW), ("carol", OTHER))] == [IN, IN, IN]


@pytest.mark.parametrize("clock", [0, -400 * 86400])
def test_defect_a_password_changed_since_the_restore_counts_whatever_the_clock_said(home: Path, clock: int) -> None:
    """Until now the later time decided. A clock that was wrong when the password was changed brought the earlier one back."""
    archive = make(home)
    restore(archive, home)
    say(home, "user", "set-password", "bob", "--password-stdin", stdin=NEW + "\n")
    db(home, ("UPDATE users SET updated_at = ? WHERE username = 'bob'", (time.time() + clock,)))
    undo(home)
    assert (signs_in(home, "bob", NEW), signs_in(home, "bob", OTHER)) == (IN, NO)
    undo(home)
    assert (signs_in(home, "bob", NEW), signs_in(home, "bob", OTHER)) == (IN, NO), "and again, the other way round"


def test_defect_an_account_deleted_since_the_restore_stays_away_when_it_is_undone(home: Path) -> None:
    restore(make(home), home)
    db(home, "DELETE FROM users WHERE username = 'bob'")
    undo(home)
    assert account(home, "bob")["disabled"] == 1 and account(home, "bob")["password_hash"].startswith("held$")


def test_undoing_after_a_restore_by_an_older_version_trusts_only_what_is_the_same_on_both_sides(home: Path) -> None:
    """It has not written down with which passwords the restored data began."""
    archive = make(home)
    say(home, "user", "set-password", "bob", "--password-stdin", stdin=NEW + "\n")
    newest = account(home, "bob")["password_hash"]
    restore(archive, home)
    base = setting(home, "recovery_base")
    for b in base.values():
        del b["sign_in"]
    earlier = sqlite3.connect(home / "airag.db")
    earlier.execute("UPDATE settings SET value_json = ? WHERE key = 'recovery_base'", (json.dumps(base),))
    earlier.execute("UPDATE users SET password_hash = (SELECT password_hash FROM users WHERE username = 'alice'), updated_at = 1 WHERE username = 'bob'")
    earlier.commit()
    earlier.close()
    undo(home)
    assert account(home, "bob")["password_hash"] == "held$" + newest and signs_in(home, "alice", TEST_PASSWORD) == IN


def test_a_wait_is_not_ended_by_undoing_and_restoring_again(home: Path, fresh: Path) -> None:
    db(fresh, "UPDATE projects SET name = 'here'")
    restore(make(fresh, "c.tar.gz"), fresh)
    undo(fresh)
    undo(fresh)
    assert signs_in(fresh, "alice", TEST_PASSWORD) == signs_in(fresh, "bob", OTHER) == WAITS


@pytest.mark.parametrize("seed", range(6))
def test_whatever_happens_only_the_password_that_was_decided_on_last_lets_somebody_in(home: Path, seed: int) -> None:
    """Backups, restores of any of them, undoing any of them, new passwords, disabling and removing, in any order, on one machine whose clock jumps."""
    rnd = random.Random(seed)
    names = ["alice", "bob"]
    last: dict[str, str | None] = {n: account(home, n)["password_hash"] for n in names}
    off: dict[str, bool] = dict.fromkeys(names, False)
    archives, history = [make(home, "0.tar.gz")], []
    for step in range(20):
        name = rnd.choice(names)
        there = [r[0] for r in db(home, "SELECT username FROM users")]
        what = rnd.choice(["backup", "restore", "restore", "undo", "password", "password", "disable", "enable", "remove"])
        history.append((what, name))
        if what == "backup":
            archives.append(make(home, f"{step + 1}.tar.gz"))
        elif what == "restore":
            restore(rnd.choice(archives), home)
        elif what == "undo" and (asides := sorted(p.name for p in home.glob("pre-restore-*"))):
            undo(home, rnd.choice(asides))
        elif name not in there:
            continue
        elif what == "password":
            last[name] = f"scrypt$14$8$1$c2FsdHNhbHQ=${base64.b64encode(f'password of step {step:03}'.encode()).decode()}"
            db(home, ("UPDATE users SET password_hash = ?, updated_at = ? WHERE username = ?", (last[name], time.time() + rnd.choice([-1e7, 0, 1e7]), name)))
        elif what in ("disable", "enable"):
            off[name] = what == "disable"
            db(home, ("UPDATE users SET disabled = ? WHERE username = ?", (int(off[name]), name)))
        elif what == "remove" and name == "bob":
            db(home, "DELETE FROM users WHERE username = 'bob'")
            last[name], off[name] = None, True
        for n, stored, disabled in db(home, "SELECT username, password_hash, disabled FROM users"):
            if not stored.startswith("held$"):
                assert stored == last[n], (n, history)
            assert disabled or not off[n], (n, history)
        if "remove" not in {w for w, _ in history}:
            assert not any(h.startswith("held$") for (h,) in db(home, "SELECT password_hash FROM users")), ("nobody waits on a healthy machine without a reason", history)


# -- interrupted ----------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("step", ["policy.hold", "policy.hold_sign_in"])
def test_data_whose_accounts_could_not_be_held_does_not_take_its_place(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str) -> None:
    from airag.ops import policy
    from airag.ops.backup import BackupError

    def full(*_: Any) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(policy, step.split(".")[1], full)
    archive, fresh = make(home), tmp_path / "fresh"
    with pytest.raises(BackupError, match="was not changed"):
        restore(archive, fresh)
    assert not (fresh / "airag.db").exists()
    monkeypatch.undo()
    restore(archive, fresh)
    assert signs_in(fresh, "alice", TEST_PASSWORD) == WAITS


def test_copying_the_data_directory_is_no_restore_and_says_so_nowhere(home: Path, tmp_path: Path) -> None:
    """Moving the disk, or copying the directory of a stopped installation, goes on with the present state. That is no defect, and it is written down in KNOWN_LIMITATIONS.md."""
    shutil.copytree(home, tmp_path / "moved")
    assert signs_in(tmp_path / "moved", "alice", TEST_PASSWORD) == IN
