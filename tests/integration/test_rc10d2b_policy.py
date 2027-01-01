"""What protects privacy and money does not go back in time: with a restore, when one is undone, and where nobody knows what has happened since
(RC10D.2B, CODEX-05 and CODEX-10).

Everything is done with the commands that an operator uses. Every test whose name begins with ``test_defect_`` fails on RC10D.2A."""

from __future__ import annotations

import contextlib
import json
import re
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from airag.core.connections import Connections
from airag.core.context import build_context
from airag.db import Database
from airag.ops import checks
from airag.providers.costs import account_of
from conftest import TEST_PASSWORD, make_settings
from integration.test_rc7_data_safety import airag, fill
from rc10d2b_tools import (
    choose,
    cloud,
    counted,
    db,
    newer,
    provider,
    put,
    service,
    setting,
    spent,
    today,
    used,
    world,
)


def ok(data: Path, *args: str, stdin: str = "") -> str:
    r = airag(data, *args, stdin=stdin)
    assert r.returncode == 0, (args, r.stdout, r.stderr)
    return r.stdout


def made(data: Path) -> str:
    ok(data, "backup", "create")
    return str(json.loads(ok(data, "backup", "list", "--json"))[0]["name"])


def restore(data: Path, name: str) -> str:
    return ok(data, "backup", "restore", name, "--force")


def undo(data: Path) -> str:
    return ok(data, "backup", "undo-restore")


def mode(data: Path) -> str:
    """As the application itself reads it, whatever is behind it."""
    d = Database(data / "airag.db")
    try:
        return Connections(d).mode()
    finally:
        d.close()


@pytest.fixture
def data(tmp_path: Path) -> Path:
    world(tmp_path / "data")
    return tmp_path / "data"


# -- undoing a restore (CODEX-05) ---------------------------------------------------------------------------------------------------
def test_defect_undoing_a_restore_keeps_offline_mode_and_what_was_spent(data: Path) -> None:
    """The reviewer's case: between the restore and its undoing the owner went offline, and money was spent."""
    restore(data, made(data))
    choose(data, "this_computer")
    spent(data, 0.7, "since")
    used(data, 9)
    said = undo(data)
    assert mode(data) == "this_computer" and counted(data) == {"usd": 1.2, "records": 2, "requests": 9, "searches": 9}, counted(data)
    assert "offline mode stays" in said and "1 request(s) to cloud providers" in said, said


def test_defect_undoing_a_restore_keeps_what_was_withdrawn_since(data: Path) -> None:
    restore(data, made(data))
    put(data, cloud(approved_classifications=["public"], daily_budget_usd=1.0, daily_request_limit=10))
    service(data, enabled=False)
    db(data, "UPDATE users SET disabled=1 WHERE username='alice'")
    said = undo(data)
    p = provider(data)
    assert (p["approved"], p["daily_budget_usd"], p["daily_request_limit"]) == (["public"], 1.0, 10), p
    assert db(data, "SELECT enabled FROM research_services")[0][0] == 0 and db(data, "SELECT disabled FROM users")[0][0] == 1
    for x in ("provider far: nothing that is private", "budget per day", "search service sx stays disabled", "alice stays disabled"):
        assert x in said, (x, said)


def test_undoing_a_restore_at_once_loses_nothing_that_the_owner_had_decided(data: Path) -> None:
    """The stricter one wins only where somebody has decided something since. What the old backup did not know yet is no decision."""
    put(data, cloud(approved_classifications=["public"], daily_budget_usd=1.0))
    name = made(data)
    put(data, cloud())  # allowed after the backup
    put(data, cloud("later"))
    service(data, "s2")
    db(data, ("INSERT INTO users(id, username, password_hash, created_at, updated_at) VALUES ('u_later','later','x',1,1)", ()))
    before = (provider(data), provider(data, "later"), db(data, "SELECT id, enabled FROM research_services ORDER BY id"), db(data, "SELECT username, disabled FROM users ORDER BY 1"))
    restore(data, name)
    assert provider(data)["approved"] == ["public"], "what the backup did not allow is not allowed by it"
    undo(data)
    assert (provider(data), provider(data, "later"), db(data, "SELECT id, enabled FROM research_services ORDER BY id"), db(data, "SELECT username, disabled FROM users ORDER BY 1")) == before
    assert mode(data) == "normal" and setting(data, "recovery_hold") is None


def test_defect_what_was_deleted_since_the_restore_comes_back_disabled(data: Path) -> None:
    restore(data, made(data))
    db(data, "DELETE FROM providers WHERE id='far'", "DELETE FROM research_services")
    said = undo(data)
    assert not provider(data)["enabled"] and db(data, "SELECT enabled FROM research_services")[0][0] == 0 and "deleted" in said


def test_defect_undoing_ends_the_sessions_and_holds_the_work(data: Path) -> None:
    """A session that was ended after the restore would be valid again, and half-finished work would go on by itself."""
    u = db(data, "SELECT id FROM users")[0][0]
    db(data, ("INSERT INTO sessions(token_hash, user_id, csrf_token, created_at, last_seen_at, expires_at) VALUES ('t', ?, 'c', 1, 1, 9e9)", (u,)))
    db(data, ("INSERT INTO workflows(id, name, definition_json, created_at, updated_at) VALUES ('w','w','{}',1,1)", ()),
       ("INSERT INTO workflow_runs(id, workflow_id, owner_id, status, classification, input_json, budget_json, usage_json, created_at, updated_at) VALUES ('r','w',?,'running','public','{}','{}','{}',1,1)", (u,)))
    restore(data, made(data))
    undo(data)
    assert db(data, "SELECT COUNT(*) FROM sessions")[0][0] == 0
    import asyncio

    ctx = build_context(make_settings(data.parent, data_dir=data))
    asyncio.run(_started(ctx))
    row = db(data, "SELECT status, error FROM workflow_runs")[0]
    assert row[0] == "paused" and "undoing a restore" in row[1], row


async def _started(ctx: Any) -> None:
    await ctx.startup(background=False)
    await ctx.shutdown()


# -- a restore (CODEX-10) -----------------------------------------------------------------------------------------------------------
def test_defect_a_restore_does_not_begin_the_day_anew(data: Path) -> None:
    name = made(data)
    used(data, 49)
    restore(data, name)
    assert counted(data)["requests"] == counted(data)["searches"] == 49


def test_defect_the_limit_of_the_day_holds_after_a_restore(tmp_path: Path) -> None:
    """Not only the number: the next request is refused by the code that refuses it in the application."""

    from airag.providers.base import ProviderError

    data = tmp_path / "data"
    world(data)
    put(data, cloud(daily_request_limit=5))
    service(data, limit=5)
    name = made(data)
    used(data, 5)
    restore(data, name)
    ctx = build_context(make_settings(tmp_path, data_dir=data))
    try:
        cfg = ctx.providers.get_config("far")
        with pytest.raises(ProviderError, match="limit of 5 requests a day"):
            ctx.providers._count(cfg)
        research = ctx.research
        assert "limit of 5 questions" in research.unusable(research.service("sx"))
    finally:
        ctx.db.close()


def test_defect_repeated_restores_and_undos_count_everything_once(data: Path) -> None:
    name = made(data)
    used(data, 4)
    spent(data, 1.0, "second")
    want = {"usd": 1.5, "records": 2, "requests": 4, "searches": 4}
    for n in range(3):
        restore(data, name)
        assert counted(data) == want, n
        undo(data)
        assert counted(data) == want, n
    restore(data, name)
    used(data, 6)
    spent(data, 0.25, "third")
    undo(data)
    assert counted(data) == {"usd": 1.75, "records": 3, "requests": 6, "searches": 6}
    undo(data)
    assert counted(data) == {"usd": 1.75, "records": 3, "requests": 6, "searches": 6}


def test_defect_a_count_of_another_day_is_kept_and_is_not_one_of_today(data: Path) -> None:
    """A day later the allowance begins again, as it does without a restore."""
    db(data, "DELETE FROM provider_usage", "DELETE FROM research_usage")
    used(data, 7, day=today(1))
    name = made(data)
    used(data, 9, day=today(1))
    restore(data, name)
    assert counted(data)["requests"] == 0 and db(data, ("SELECT requests FROM provider_usage WHERE day=?", (today(1),)))[0][0] == 9


def test_defect_a_restore_keeps_every_restriction(data: Path) -> None:
    for pid in ("off", "gone", "near", "moved", "key", "quiet", "stopped"):
        put(data, cloud(pid, **({"background_checks": True} if pid == "quiet" else {"may_cost": False, "free_only": True, "daily_budget_usd": None} if pid == "stopped" else {})))
    service(data, "gone-too")
    name = made(data)
    db(data, "UPDATE providers SET enabled=0 WHERE id='off'", "DELETE FROM providers WHERE id='gone'", "DELETE FROM research_services WHERE id='gone-too'")
    put(data, cloud("near", may_cost=False, free_only=True, daily_budget_usd=None))
    put(data, cloud("moved", base_url="https://other.example.invalid/v1"))
    put(data, cloud("key", keyless=False, api_key_ref="env:OTHER_KEY"))
    put(data, cloud("quiet", background_checks=False))
    put(data, cloud("far", monthly_budget_usd=7.0, unknown_cost_limit=1, prices={"x": {"prompt": 3, "completion": 1}}))
    service(data, limit=3)
    stop = cloud("stopped", may_cost=False, free_only=True, daily_budget_usd=None)
    db(data, ("INSERT INTO provider_checks(provider_id, model, subject, outcome, detail, origin, setup, checked_at) VALUES ('stopped','','charged','failed','it reported a cost','use',?,1)", (account_of(stop),)))
    said = restore(data, name)
    assert {p: provider(data, p)["enabled"] for p in ("off", "gone", "moved", "key", "near", "far")} == {"off": False, "gone": False, "moved": False, "key": False, "near": True, "far": True}, said
    near, far = provider(data, "near"), provider(data)
    assert near.get("free_only") and not near.get("may_cost") and near.get("daily_budget_usd") is None
    assert (far["monthly_budget_usd"], far["unknown_cost_limit"], far["daily_budget_usd"], far["prices"]) == (7.0, 1, 5.0, {"x": {"prompt": 3, "completion": 1}})
    assert not provider(data, "quiet")["background_checks"]
    assert db(data, "SELECT detail FROM provider_checks WHERE subject='charged'") == [("it reported a cost",)]
    assert {r[0]: (r[1], json.loads(r[2])["daily_limit"]) for r in db(data, "SELECT id, enabled, config_json FROM research_services")} == {"sx": (1, 3), "gone-too": (0, 50)}
    d = Database(data / "airag.db")
    try:
        from airag.providers.registry import ProviderRegistry

        configs = ProviderRegistry(d).list_configs()
        assert not [c for c in configs if c.config.get("free_only") and c.config.get("daily_budget_usd") is not None], "nothing that the settings themselves forbid"
    finally:
        d.close()


def test_defect_a_restore_keeps_the_stricter_confidentiality(data: Path) -> None:
    ids = {k: db(data, f"SELECT id FROM {k}")[0][0] for k in ("projects", "conversations", "files")}  # noqa: S608
    db(data, "UPDATE projects SET classification='public'", "UPDATE files SET classification='public'",
       "UPDATE conversations SET classification='public', settings_json='{\"web_research\": true}'",
       ("INSERT INTO documents(id, project_id, source, source_ref, path, classification, created_at, updated_at) VALUES ('d1', ?, 'workspace', 'src/main.py', 'src/main.py', 'public', 1, 1)", (ids["projects"],)),
       ("INSERT INTO documents(id, project_id, source, source_ref, path, classification, created_at, updated_at) VALUES ('d2', ?, 'upload', ?, 'note.txt', 'public', 1, 1)", (ids["projects"], ids["files"])),
       ("INSERT INTO index_state(project_id, embedding_consent) VALUES (?, 'm cloud https://api.example.invalid')", (ids["projects"],)))
    name = made(data)
    db(data, "UPDATE projects SET classification='sensitive'", "UPDATE files SET classification='local_only'", "UPDATE conversations SET classification='private', settings_json='{\"local_only\": true}'",
       "UPDATE index_state SET embedding_consent=''")
    said = restore(data, name)
    assert db(data, "SELECT p.classification, f.classification, c.classification FROM projects p, files f, conversations c")[0] == ("sensitive", "local_only", "private"), said
    assert json.loads(db(data, "SELECT settings_json FROM conversations")[0][0]) == {"web_research": False, "local_only": True}
    assert dict(db(data, "SELECT id, classification FROM documents WHERE id IN ('d1','d2')")) in ({"d1": "sensitive", "d2": "local_only"}, {"d2": "local_only"}), "what is in the index follows"
    assert db(data, "SELECT embedding_consent FROM index_state")[0][0] == "" and "confidentiality" in said


def test_defect_a_model_outside_that_reads_everything_is_not_chosen_again(data: Path) -> None:
    far = {"kind": "provider", "provider": "far", "model": "e", "revision": "", "doc_prefix": "", "query_prefix": "", "dim": 0, "max_chars": 6000}
    db(data, ("INSERT INTO settings(key, value_json, updated_at) VALUES ('embedding', ?, 1)", (json.dumps(far),)))
    name = made(data)
    db(data, ("UPDATE settings SET value_json=? WHERE key='embedding'", (json.dumps({**far, "kind": "hash", "provider": "", "model": ""}),)))
    restore(data, name)
    assert setting(data, "embedding")["kind"] == "hash"


def test_what_the_backup_forbids_stays_forbidden(data: Path) -> None:
    """The other direction: the present data allows more than the backup. Nothing is loosened by a restore."""
    choose(data, "own_network")
    put(data, cloud(approved_classifications=["public"], daily_budget_usd=1.0))
    name = made(data)
    choose(data, "normal")
    put(data, cloud())
    restore(data, name)
    assert mode(data) == "own_network" and provider(data)["approved"] == ["public"] and provider(data)["daily_budget_usd"] == 1.0


def test_defect_accounts_that_were_closed_stay_closed(data: Path) -> None:
    for u in ("bob", "carol"):
        ok(data, "user", "create", u, "--password-stdin", stdin=TEST_PASSWORD + "\n")
    db(data, "UPDATE users SET is_admin=1 WHERE username IN ('bob','carol')")
    name = made(data)
    db(data, "UPDATE users SET disabled=1 WHERE username='bob'", "UPDATE users SET is_admin=0 WHERE username='carol'")
    said = restore(data, name)
    assert dict((u, (d, a)) for u, d, a in db(data, "SELECT username, disabled, is_admin FROM users")) == {"alice": (0, 1), "bob": (1, 1), "carol": (0, 0)}, said


# -- nobody knows what has happened since -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("where", ["fresh", "other machine", "damaged", "lost", "another installation"])
def test_defect_an_unknown_state_sends_nothing_out_until_somebody_has_looked(data: Path, tmp_path: Path, where: str) -> None:
    """Missing information is not zero usage. Offline mode holds until the operator says what applies."""
    name = made(data)
    new = data
    if where in ("fresh", "other machine"):
        new = tmp_path / "new"
        said = ok(data, "backup", "restore", str(data / "backups" / name), "--target-dir", str(new)) if where == "fresh" else ok(new, "backup", "restore", str(data / "backups" / name))
    elif where == "another installation":
        new = tmp_path / "new"
        world(new, "other")
        said = ok(new, "backup", "restore", str(data / "backups" / name), "--force")
    else:
        if where == "damaged":
            raw = bytearray((data / "airag.db").read_bytes())
            raw[100:] = b"\x55" * (len(raw) - 100)
            (data / "airag.db").write_bytes(raw)
        else:
            (data / "airag.db").unlink()
        said = restore(data, name)
    assert mode(new) == "own_network" and re.search(r"airag(ctl)? reconcile", said), said  # in a container with the name that is used from outside
    s = make_settings(tmp_path, data_dir=new)
    assert any(c["name"] == "after a restore" and "reconcile" in c["message"] for c in checks.preflight(s)), "and it says so everywhere"
    ctx = build_context(s)
    try:
        cfg = ctx.providers.get_config("far")
        assert cfg.enabled and "offline" in ctx.providers.no_connection(cfg)
        assert ctx.connections.to_dict()["held"]["why"]
        ctx.connections.choose("normal")
        assert ctx.connections.mode() == "own_network", "a click is not an answer to the question what was spent"
    finally:
        ctx.db.close()


def test_defect_reconciling_shows_what_is_known_and_asks_for_an_answer(data: Path, tmp_path: Path) -> None:
    new = tmp_path / "new"
    ok(new, "backup", "restore", str(data / "backups" / made(data)))
    shown = ok(new, "reconcile")
    assert "far" in shown and "sx" in shown and "--confirm" in shown and mode(new) == "own_network", "looking changes nothing"
    said = ok(new, "reconcile", "--spent-today", "far=3.5", "--requests-today", "far=40", "--requests-today", "sx=12", "--confirm")
    assert mode(new) == "normal" and counted(new)["usd"] == 3.5 and counted(new)["requests"] == 40 and counted(new)["searches"] == 12, said
    ctx = build_context(make_settings(tmp_path, data_dir=new))
    try:
        assert ctx.providers.costs.spent(ctx.providers.get_config("far"))["daily"] == 3.5
        assert ctx.db.one("SELECT actor FROM audit_log WHERE action='restore.reconciled'") is not None
    finally:
        ctx.db.close()
    assert "nothing" in ok(new, "reconcile")


def test_defect_reconciling_never_lowers_a_number(data: Path, tmp_path: Path) -> None:
    new = tmp_path / "new"
    ok(new, "backup", "restore", str(data / "backups" / made(data)))
    for bad in (("--spent-today", "far=0.1"), ("--requests-today", "far=1"), ("--requests-today", "nobody=5"), ("--spent-today", "far=-1"), ("--spent-today", "far=nan"), ("--spent-today", "far")):
        r = airag(new, "reconcile", *bad, "--confirm")
        assert r.returncode == 1 and mode(new) == "own_network", (bad, r.stdout, r.stderr)
    assert counted(new) == counted(data)
    ok(new, "reconcile", "--spent-month", "far=9", "--confirm")
    ctx = build_context(make_settings(tmp_path, data_dir=new))
    try:
        assert ctx.providers.costs.spent(ctx.providers.get_config("far"))["monthly"] == pytest.approx(9)
    finally:
        ctx.db.close()


def test_defect_the_hold_outlives_further_restores_and_backups(data: Path, tmp_path: Path) -> None:
    new = tmp_path / "new"
    ok(new, "backup", "restore", str(data / "backups" / made(data)))
    again = made(new)
    restore(new, again)
    assert mode(new) == "own_network", "restoring once more is no answer"
    undo(new)
    assert mode(new) == "own_network"
    ok(new, "reconcile", "--confirm")
    restore(new, again)
    assert mode(new) == "normal", "the present state is known now, and was taken over"


def test_defect_a_backup_without_a_record_of_costs_is_held(data: Path) -> None:
    """One of an older version, over data of this one: the costs cannot be carried into it, so they are not forgotten either."""
    name = made(data)
    a = data / "backups" / name

    from rc10d2b_tools import repack

    def older(m: dict[str, Any], members: dict[str, bytes]) -> None:
        f = data.parent / "older.db"
        f.write_bytes(members["data/airag.db"])
        db(f, "DROP TABLE provider_requests", "DELETE FROM schema_migrations WHERE version >= 10")
        members["data/airag.db"] = f.read_bytes()

    repack(a, data / "backups" / "older.tar.gz", older)
    said = restore(data, "older.tar.gz")
    assert "count in no budget" in said and mode(data) == "own_network", said


def test_defect_a_clock_that_was_set_back_is_noticed(data: Path) -> None:
    """The counters of "tomorrow" say that today is not what the clock claims. Without them the allowance would begin anew."""
    db(data, "DELETE FROM provider_usage", "DELETE FROM research_usage")
    used(data, 50, day=today(-1))  # the next day, which was not noticed at first: test_rc10d2b_review.py
    name = made(data)
    said = restore(data, name)
    assert mode(data) == "own_network" and "clock" in said, said


def test_a_restore_over_the_same_healthy_installation_needs_no_reconciliation(data: Path) -> None:
    """The negative control: where everything is known, nobody is bothered."""
    said = restore(data, made(data))
    assert mode(data) == "normal" and "reconcile" not in said and setting(data, "recovery_hold") is None and "kept from the present" not in said, said


def test_an_installation_without_any_account_is_not_taken_for_another_one(data: Path) -> None:
    with_accounts = made(data)
    db(data, "DELETE FROM users")
    nobody = next(n for n in (x["name"] for x in json.loads(ok(data, "backup", "create") and ok(data, "backup", "list", "--json"))) if n != with_accounts)
    spent(data, 0.5)
    now_ = counted(data)
    restore(data, nobody)
    assert setting(data, "recovery_hold") is None and counted(data) == now_
    restore(data, with_accounts)
    assert "another installation" in str(setting(data, "recovery_hold")), "there are accounts in it that nobody here knows"


def test_a_refused_restore_changes_nothing_in_either(data: Path, tmp_path: Path) -> None:
    from rc10d2b_tools import snapshot

    name = made(data)
    restore(data, name)
    aside = next(data.glob("pre-restore-*"))
    newer(aside / "airag.db")
    shutil.copy(aside / "airag.db", tmp_path / "was.db")
    before = snapshot(data)
    r = airag(data, "backup", "undo-restore")
    assert r.returncode == 1 and snapshot(data) == before
    with contextlib.closing(sqlite3.connect(tmp_path / "was.db")) as was, contextlib.closing(sqlite3.connect(aside / "airag.db")) as is_:
        assert list(was.iterdump()) == list(is_.iterdump())


def test_defect_everything_at_once_and_the_next_day(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Restore, undo, restore, with a decision between each: the strictest of all of them applies in the end, and every cost is there once."""
    name = made(data)
    put(data, cloud(daily_budget_usd=4.0))
    spent(data, 0.1, "a")
    restore(data, name)
    put(data, cloud(daily_budget_usd=3.0))
    spent(data, 0.1, "b")
    undo(data)
    assert provider(data)["daily_budget_usd"] == 3.0
    choose(data, "own_network")
    spent(data, 0.1, "c", at=time.time() - 86400)
    restore(data, name)
    assert provider(data)["daily_budget_usd"] == 3.0 and mode(data) == "own_network"
    assert counted(data)["records"] == 4 and counted(data)["usd"] == pytest.approx(0.8)


def test_fill_has_no_provider(tmp_path: Path) -> None:
    """An installation without anything outside is restored in the same way, and its files and keyword search need no answer."""
    fill(tmp_path / "data")
    new = tmp_path / "new"
    ok(new, "backup", "restore", str(tmp_path / "data" / "backups" / made(tmp_path / "data")))
    assert ok(new, "status") and mode(new) == "own_network"
