"""An installation that RC8 itself wrote (``tests/fixtures/rc8_data``) comes to this version, and its operator learns what has to be decided.

EVIDENCE LEVEL: integration. Real files of 0.1.0rc8, the real command line in processes of its own; no provider is contacted."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from airag.db import migrate
from fixtures.acceptance_world import unpack_as_installation
from integration.test_rc7_data_safety import airag

RC8 = Path(__file__).parents[1] / "fixtures" / "rc8_data"
FACTS = json.loads((RC8 / "facts.json").read_text())


@pytest.fixture
def rc8(tmp_path: Path) -> Path:
    unpack_as_installation(RC8 / "backup.tar.gz", tmp_path / "data")
    return tmp_path / "data"


def test_the_operator_is_told_which_providers_wait_for_a_decision_about_costs(rc8: Path) -> None:
    """RC8 had no such decision. Without a word, a provider that worked yesterday would only be refused in the next conversation."""
    r = airag(rc8, "upgrade", "--dry-run")
    assert r.returncode == 0 and "NOTE: provider outside: no request is sent to it: nobody has decided yet" in r.stderr, r.stderr
    assert "provider simulated" not in r.stderr and r.stderr.count("NOTE") == 1, "only what needs a decision is named"
    assert airag(rc8, "upgrade").returncode == 0
    said = airag(rc8, "preflight").stdout
    assert "warn  providers: outside: no request is sent to it: nobody has decided yet" in said, said
    db = sqlite3.connect(rc8 / "airag.db")
    config = json.loads(db.execute("SELECT config_json FROM providers WHERE id='outside'").fetchone()[0])
    for change in ("UPDATE providers SET enabled=0 WHERE id='outside'", None):
        if change:
            db.execute(change)
        else:
            db.execute("UPDATE providers SET enabled=1, config_json=? WHERE id='outside'", (json.dumps({**config, "free_only": True}),))
        db.commit()
        assert "nobody has decided" not in airag(rc8, "preflight").stdout, "switched off, or decided: nothing to say"
    db.close()


def test_everything_of_rc8_is_there_after_the_upgrade(rc8: Path) -> None:
    r = airag(rc8, "upgrade")
    assert r.returncode == 0, r.stderr
    db = sqlite3.connect(rc8 / "airag.db")
    latest = max(v for v, _, _ in migrate.available_migrations())
    assert db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == latest > FACTS["schema"]
    assert {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in FACTS["counts"]} == FACTS["counts"]  # noqa: S608 - fixed names
    assert {k: db.execute("SELECT state FROM agent_runs WHERE id=?", (v["run"],)).fetchone()[0] for k, v in FACTS["runs"].items()} == {
        k: v["state"] for k, v in FACTS["runs"].items()}
    assert db.execute("PRAGMA foreign_key_check").fetchall() == [] and db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    db.close()
