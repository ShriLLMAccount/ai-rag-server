"""A data directory of 0.1.0rc4 is opened by this version: nothing is lost, and the old project can be worked on."""

from __future__ import annotations

from pathlib import Path

from airag.auth.service import AuthService
from airag.core.context import build_context
from airag.db import Database, migrate, now
from conftest import TEST_PASSWORD, make_settings
from fixtures.agent_harness import CALC, Harness


async def test_a_database_of_rc4_is_upgraded(tmp_path: Path, monkeypatch) -> None:
    every = migrate.available_migrations()
    with monkeypatch.context() as m:
        m.setattr(migrate, "available_migrations", lambda: every[:5])  # exactly the schema of 0.1.0rc4
        s = make_settings(tmp_path)
        s.data_dir.mkdir(parents=True, exist_ok=True)
        db = Database(s.db_path)
        migrate.migrate(db)
        assert db.scalar("SELECT MAX(version) FROM schema_migrations") == 5
        assert "kind" not in {r["name"] for r in db.query("PRAGMA table_info(projects)")}
        user = AuthService(db, ttl_hours=1, idle_hours=1).create_user("alice", TEST_PASSWORD, is_admin=True)
        db.execute(
            "INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES ('p_old',?,'old','private',?,?)",
            (user.id, now(), now()),
        )
        db.execute(
            "INSERT INTO conversations(id, owner_id, project_id, title, mode, classification, created_at, updated_at)"
            " VALUES ('c_old',?,'p_old','kept','chat','private',?,?)",
            (user.id, now(), now()),
        )
        db.close()
    ctx = build_context(make_settings(tmp_path))
    try:
        assert ctx.db.scalar("SELECT MAX(version) FROM schema_migrations") == every[-1][0]
        assert ctx.db.scalar("SELECT title FROM conversations") == "kept"
        project = dict(ctx.db.one("SELECT * FROM projects WHERE id='p_old'"))
        assert (project["kind"], project["parent_id"]) == ("user", None)
        for path, text in CALC.items():
            ctx.workspace.write("p_old", path, text)
        h = Harness(ctx)
        h.model("not a plan", "still not a plan", "no")
        run = await h.settle(h.create(project))
        assert run["state"] == "AWAITING_PLAN_APPROVAL" and run["plan"]["source"] == "app"
        assert ctx.db.query("PRAGMA foreign_key_check") == []
    finally:
        ctx.db.close()
