"""Wrote ``backup.tar.gz`` and ``facts.json``: an installation of 0.1.0rc8 with synthetic data, filled and backed up by its own code.

    git worktree add --detach /tmp/rc8 a2778e1 && python tests/fixtures/rc8_data/make.py /tmp/rc8 tests/fixtures/rc8_data

The ids and times differ with every call. The password in it is the one of all tests, no key is in it, and no address exists."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

PASSWORD = "correct-horse-battery-staple"


async def runs_of(ctx: Any) -> dict[str, Any]:
    from fixtures.agent_harness import FIX, PLAN, Harness

    h, out = Harness(ctx), {}
    for name, decisions in (("patch", 1), ("completed", 4)):
        project = h.project()
        h.model(PLAN, FIX)
        run = await h.settle(h.create(project))
        for _ in range(decisions):
            run = await h.go(run)
        out[name] = {"run": run["id"], "project": project["id"], "state": run["state"]}
    return out


def make(data: Path, target: Path) -> dict[str, Any]:
    from fastapi.testclient import TestClient

    from airag.api.app import create_app
    from airag.config import load_settings
    from airag.core.context import build_context
    from airag.ops.backup import create_backup
    from airag.providers.base import ProviderConfig

    settings = load_settings(env={"AIRAG_DATA_DIR": str(data), "AIRAG_LOG_JSON": "false", "AIRAG_LOG_LEVEL": "ERROR", "AIRAG_ALLOWED_HOSTS": "testserver"})
    ctx = build_context(settings)
    ctx.auth.create_user("alice", PASSWORD, is_admin=True)
    ctx.providers.upsert(ProviderConfig(id="own-server", kind="openai_compatible", display_name="Server at home", locality="local", base_url="http://127.0.0.1:9/v1",
                                        config={"models": [{"id": "small-chat", "context_length": 8192}]}))
    # As RC8 stored a provider outside: approved for public data, and nothing says whether it may cost money.
    ctx.providers.upsert(ProviderConfig(id="outside", kind="openai_compatible", display_name="Somewhere outside", locality="cloud", base_url="https://inference.example.invalid/v1",
                                        approved_classifications=["public"], config={"api_key_ref": "env:AIRAG_KEY_OUTSIDE", "models": [{"id": "large-chat", "context_length": 32768}]}))
    facts: dict[str, Any] = {"version": "0.1.0rc8", "username": "alice", "runs": asyncio.run(runs_of(ctx))}
    with TestClient(create_app(ctx, background=False)) as c:
        c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "alice", "password": PASSWORD}).json()["csrf_token"]

        def ok(r: Any) -> Any:
            assert r.status_code < 300, r.text
            return r.json()

        p = ok(c.post("/api/projects/sample"))["id"]
        ok(c.post(f"/api/projects/{p}/index"))
        plain = ok(c.post("/api/conversations", json={"title": "Before the upgrade", "provider_id": "simulated"}))["id"]
        ok(c.post(f"/api/conversations/{plain}/messages", json={"content": "Hello from the old version", "stream": False}))
        asked = ok(c.post("/api/conversations", json={"title": "With sources", "project_id": p, "provider_id": "simulated"}))["id"]
        ok(c.post(f"/api/conversations/{asked}/messages", json={"content": "How much does a ticket for an adult cost?", "stream": False}))
        ok(c.put(f"/api/projects/{p}/files/content", json={"path": "docs/night.md", "content": "# Night\n\nThe last ferry of the night leaves at 23:40.\n"}))
        ok(c.post(f"/api/projects/{p}/index"))
        facts |= {"sample": p, "plain": plain, "asked": asked, "schema": ctx.db.scalar("SELECT MAX(version) FROM schema_migrations"),
                  "counts": {t: ctx.db.scalar(f"SELECT COUNT(*) FROM {t}") for t in ("projects", "conversations", "messages", "chunks", "patches", "agent_runs", "providers")}}  # noqa: S608 - names from the line itself
    target.unlink(missing_ok=True)
    create_backup(settings, target)
    ctx.db.close()
    return facts


def main() -> None:
    root, out = Path(sys.argv[1]), Path(sys.argv[2])
    sys.path[:0] = [str(root / "backend"), str(root / "tests")]
    with tempfile.TemporaryDirectory() as tmp:
        facts = make(Path(tmp) / "data", out / "backup.tar.gz")
    (out / "facts.json").write_text(json.dumps(facts, indent=1) + "\n")


if __name__ == "__main__":
    main()
