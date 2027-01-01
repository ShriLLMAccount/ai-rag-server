"""RC9, internal review 8: upgrade, restore and the overview of the operator tell what is really so.

EVIDENCE LEVEL: integration. Real files of 0.1.0rc8, the real command line in processes of its own, restores of real archives; no provider is contacted.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from airag.config import unknown_variables
from airag.core.connections import Connections
from airag.db import Database, migrate
from airag.evaluation.service import commit_of
from airag.ops import restored
from airag.ops.backup import create_backup
from airag.providers.base import ProviderConfig
from conftest import TEST_PASSWORD, requires_git
from fixtures.acceptance_world import unpack_as_installation
from integration.test_rc7_data_safety import Server, airag

RC8 = Path(__file__).parents[1] / "fixtures" / "rc8_data"
SQL = "INSERT INTO provider_requests(provider_id, account, model, purpose, free_only, state, cost_kind, cost_usd, holder, started_at, expires_at) VALUES ('far','a',?,'chat',0,?,?,?,'server',?,?)"


def far(**config: Any) -> ProviderConfig:
    return ProviderConfig(id="far", kind="openai_compatible", display_name="Far", locality="cloud", base_url="https://api.example.invalid/v1", approved_classifications=["public"],
                          config={"keyless": True, "default_model": "x", "models": ["x"], **config})


# ---- a restore does not undo what protects ---------------------------------------------------------------------------------------------------------------
@pytest.fixture
def after(ctx: Any, tmp_path: Path) -> Path:
    """A backup from the time before the owner became careful: offline mode, a budget, free only, a search service switched off, two requests."""
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    ctx.providers.upsert(far(may_cost=True, daily_budget_usd=5, monthly_budget_usd=50))
    ctx.providers.upsert(ProviderConfig(**{**far(may_cost=True).__dict__, "id": "near"}))
    ctx.db.execute("INSERT INTO research_services(id, kind, display_name, base_url, config_json, enabled, created_at, updated_at) VALUES ('sx','brave','S','https://s.example.invalid',?,1,1,1)",
                   (json.dumps({"api_key_ref": "env:SEARCH_API_KEY"}),))
    t = time.time()
    ctx.db.execute(SQL, ("early", "in_flight", "reserved", None, t - 100, t + 100))
    create_backup(ctx.settings, tmp_path / "b.tar.gz")
    ctx.db.execute("UPDATE provider_requests SET state='settled', cost_kind='reported', cost_usd=1.5 WHERE model='early'")
    ctx.db.execute(SQL, ("late", "settled", "reported", 2.5, t - 10, t))
    ctx.db.execute(SQL, ("refused", "settled", "refused", None, t - 5, t))
    ctx.providers.upsert(far(may_cost=True, daily_budget_usd=1, monthly_budget_usd=50))
    ctx.providers.upsert(ProviderConfig(**{**far(free_only=True).__dict__, "id": "near"}))
    ctx.db.execute("UPDATE research_services SET enabled = 0")
    ctx.connections.choose("own_network")
    data = Path(ctx.settings.data_dir)
    ctx.db.close()
    r = airag(data, "backup", "restore", str(tmp_path / "b.tar.gz"), "--force")
    assert r.returncode == 0, r.stderr
    (tmp_path / "said").write_text(r.stdout)
    return data


def test_offline_mode_and_the_record_of_costs_do_not_go_back_in_time(after: Path, tmp_path: Path) -> None:
    said = (tmp_path / "said").read_text()
    db = Database(after / "airag.db")
    assert Connections(db).mode() == "own_network" and "offline mode stays switched on" in said
    rows = {r["model"]: (r["state"], r["cost_kind"], r["cost_usd"]) for r in db.query("SELECT * FROM provider_requests")}
    assert rows == {"early": ("settled", "reported", 1.5), "late": ("settled", "reported", 2.5)} and "2 request(s) to cloud providers since the backup still count" in said, (rows, said)
    db.close()


def test_what_was_tightened_after_the_backup_holds_and_is_named(after: Path, tmp_path: Path) -> None:
    """Until RC10D.2B it was only named: the earlier budget, "may cost money" and the search service were in force again (CODEX-05)."""
    said = (tmp_path / "said").read_text()
    for x in ("provider far keeps the present budget per day: 1 instead of 5", "provider near stays at what is free", "search service sx stays disabled: it was disabled"):
        assert x in said, said
    db = Database(after / "airag.db")
    cfg = {r["id"]: json.loads(r["config_json"]) for r in db.query("SELECT id, config_json FROM providers")}
    assert cfg["far"]["daily_budget_usd"] == 1 and cfg["far"]["monthly_budget_usd"] == 50 and cfg["near"]["free_only"] is True and "may_cost" not in cfg["near"], cfg
    assert db.scalar("SELECT enabled FROM research_services WHERE id='sx'") == 0
    db.close()
    assert "budget per month" not in said and "env:SEARCH_API_KEY" in said, "the key of the search service is named among the credentials"


def test_a_restore_of_an_older_version_says_that_the_budgets_begin_at_zero(tmp_path: Path) -> None:
    present = tmp_path / "airag.db"
    db = Database(present)
    migrate.migrate(db)
    db.execute(SQL, ("late", "settled", "reported", 2.5, time.time() - 10, time.time()))
    Connections(db).choose("this_computer")
    db.close()
    old = tmp_path / "old"
    unpack_as_installation(RC8 / "backup.tar.gz", old)
    said = restored.carry_over(present, old / "airag.db")
    assert any("1 request(s) to cloud providers of the last two months count in no budget" in s for s in said) and any("offline mode stays" in s for s in said)
    conn = sqlite3.connect(old / "airag.db")
    assert json.loads(conn.execute("SELECT value_json FROM settings WHERE key='connections'").fetchone()[0]) == "this_computer"
    conn.close()


def test_damaged_present_data_does_not_stop_a_restore(tmp_path: Path) -> None:
    (tmp_path / "airag.db").write_bytes(b"SQLite format 3\x00" + b"\x00" * 500)
    old = tmp_path / "old"
    unpack_as_installation(RC8 / "backup.tar.gz", old)
    said = restored.carry_over(tmp_path / "airag.db", old / "airag.db")
    assert len(said) == 1 and "look at offline mode and at the budgets" in said[0]


# ---- after the upgrade from RC8 ----------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def rc8(tmp_path: Path) -> Path:
    unpack_as_installation(RC8 / "backup.tar.gz", tmp_path / "data")
    return tmp_path / "data"


def test_the_real_upgrade_the_status_and_the_log_name_what_waits_for_a_decision(rc8: Path) -> None:
    r = airag(rc8, "upgrade")
    assert r.returncode == 0 and "NOTE: provider outside: no request is sent to it: nobody has decided yet" in r.stderr and r.stderr.count("NOTE") == 1, r.stderr
    status = {p["id"]: p for p in json.loads(airag(rc8, "status").stdout)["providers"]}
    assert status["outside"]["costs"] == "undecided" and "nobody has decided" in status["outside"]["note"] and "note" not in status["simulated"]
    s = Server(rc8)
    try:
        assert s.healthy()
    finally:
        s.stop()
    assert "provider outside: no request is sent to it: nobody has decided yet" in s.log.read_text()


def test_a_review_of_rc8_is_not_repeated_without_its_text_and_not_called_empty(app_ctx: Any) -> None:
    client, ctx = app_ctx
    uid = ctx.db.scalar("SELECT id FROM users WHERE username='alice'")
    pid = client.post("/api/projects", json={"name": "p", "classification": "public"}).json()["id"]
    definition = {"stages": [{"type": "independent", "reviewers": [{"key": "a", "role": "code_reviewer", "provider_id": "simulated"}]}]}
    ctx.db.execute("INSERT INTO workflows(id, name, definition_json, created_at, updated_at) VALUES ('w','w','{}',1,1)")
    for rid, inp in (("old", {"text": "pasted", "target": {"paths": []}, "definition": definition}), ("new", {"text": "pasted", "spans": [], "target": {}, "definition": definition})):
        ctx.db.execute("INSERT INTO workflow_runs(id, workflow_id, owner_id, project_id, title, status, classification, input_json, created_at, updated_at)"
                       " VALUES (?,'w',?,?,'t','completed','public',?,1,1)", (rid, uid, pid, json.dumps(inp)))
    r = client.post("/api/workflow-runs/old/again")
    assert r.status_code == 409 and "version before 0.1.0rc9" in r.json()["detail"], r.text
    assert {x["id"]: x["counted"] for x in client.get("/api/workflow-runs").json()} == {"old": False, "new": True}


# ---- what the pages say ---------------------------------------------------------------------------------------------------------------------------------------------
def test_an_embedding_provider_that_gets_no_request_is_not_called_in_use(app_ctx: Any) -> None:
    client, ctx = app_ctx
    ctx.providers.upsert(far(may_cost=True))
    from airag.retrieval.embeddings import ProviderEmbedder

    e = ProviderEmbedder(ctx.providers, "far", "m")
    assert e.unusable() == ""
    ctx.connections.choose("own_network")
    assert "offline mode is on" in e.unusable()
    ctx.connections.choose("normal")
    ctx.providers.upsert(far())
    assert "nobody has decided yet" in e.unusable()
    ctx.providers.upsert(ProviderConfig(**{**far(may_cost=True).__dict__, "enabled": False}))
    assert "switched off" in e.unusable()


def test_the_overview_counts_evaluations(app_ctx: Any) -> None:
    client, ctx = app_ctx
    uid = ctx.db.scalar("SELECT id FROM users WHERE username='alice'")
    for i, status in enumerate(("running", "queued", "paused", "waiting", "completed")):
        ctx.db.execute("INSERT INTO evaluations(id, owner_id, kind, title, evidence, status, created_at) VALUES (?,?,'quality','t','local',?,1)", (f"e{i}", uid, status))
    o = client.get("/api/admin/operations").json()
    assert o["going_on"]["evaluations"] == 2 and o["waiting"]["evaluations"] == 2


def test_the_commit_of_an_image_is_a_known_setting_and_reaches_the_build() -> None:
    root = Path(__file__).parents[2]
    assert unknown_variables({"AIRAG_COMMIT": "x"}) == []
    assert "ENV AIRAG_COMMIT=${AIRAG_COMMIT}" in (root / "Dockerfile").read_text() and '--build-arg "AIRAG_COMMIT=$commit"' in (root / "airagctl").read_text()


def test_the_budget_of_an_account_is_counted_with_an_index(ctx: Any) -> None:
    """It is counted before every request."""
    plan = " ".join(r["detail"] for r in ctx.db.query("EXPLAIN QUERY PLAN SELECT SUM(cost_usd) FROM provider_requests WHERE account = ? AND started_at >= ?", ("a", 1)))
    assert "idx_provider_requests_account" in plan


@requires_git
def test_the_commit_is_known_in_a_second_working_copy_and_with_packed_names(tmp_path: Path) -> None:
    """Found when real models were measured from such a copy: the report said "unknown"."""
    def git(*a: str, at: Path = tmp_path / "one") -> str:
        return subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.invalid", *a], cwd=at, check=True, capture_output=True, text=True).stdout.strip()
    (tmp_path / "one").mkdir()
    git("init", "-q", "-b", "main")
    assert commit_of(tmp_path / "one") == "" and commit_of(tmp_path / "none") == ""
    git("commit", "-q", "--allow-empty", "-m", "x")
    sha = git("rev-parse", "HEAD")
    assert commit_of(tmp_path / "one") == sha
    git("worktree", "add", "-q", "-b", "other", str(tmp_path / "two"))
    assert commit_of(tmp_path / "two") == sha
    git("pack-refs", "--all")
    assert commit_of(tmp_path / "one") == sha == commit_of(tmp_path / "two")
