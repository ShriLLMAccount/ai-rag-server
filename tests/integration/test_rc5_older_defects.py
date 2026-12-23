"""Defects in parts that existed before the coding agent, found while it was built and reviewed. They fail on RC4 (``scripts/failfirst_rc5.sh``)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.core.redaction import redact
from airag.providers.base import ProviderConfig
from airag.workspace import safefs
from airag.workspace.patches import apply_hunks, parse_unified_diff, unified_diff


@pytest.fixture
def project(ctx: Any) -> str:
    user = ctx.auth.create_user("bob", "correct-horse-battery-staple")
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES ('p_1', ?, 'x', 0, 0)", (user.id,))
    ctx.workspace.ensure("p_1")
    return "p_1"


def _apply(ctx: Any, project: str, edits: dict[str, str | None]) -> None:
    patch = ctx.patches.propose(project, edits, title="t", created_by="u_x")
    ctx.patches.apply(project, patch["id"], "u_x")


def test_a_patch_keeps_the_executable_bit(ctx: Any, project: str) -> None:
    ctx.workspace.write(project, "run.sh", "#!/bin/sh\n")
    path = Path(ctx.workspace.root(project), "run.sh")
    path.chmod(0o755)
    _apply(ctx, project, {"run.sh": "#!/bin/sh\necho\n"})
    assert path.stat().st_mode & 0o111


def test_a_patch_leaves_the_end_and_the_line_ends_of_a_file_alone() -> None:
    old = "a\nb\nc\nd\ne\nf\ng\nh\ni"  # no line end at the end
    hunks = parse_unified_diff(unified_diff("x", old, old.replace("a\n", "A\n")))[0]["hunks"]
    windows = old.replace("\n", "\r\n")
    assert apply_hunks(windows, hunks) == windows.replace("a\r\n", "A\r\n")


@pytest.mark.parametrize("path", ["sub/.git/config", ".GIT/config"])
def test_git_directories_are_out_of_reach_at_any_depth_and_in_any_case(path: str) -> None:
    with pytest.raises(safefs.PathError):
        safefs.normalize_rel(path)


def test_a_job_file_cannot_be_downloaded_after_the_project_became_stricter(ctx: Any) -> None:
    ctx.auth.create_user("alice", "correct-horse-battery-staple")
    ctx.providers.upsert(ProviderConfig(id="nb", kind="batch_export", display_name="nb", locality="cloud", approved_classifications=["public", "private"],
                                        config={"models": [{"id": "m"}]}))
    with TestClient(create_app(ctx, background=False), base_url="http://testserver") as client:
        csrf = client.post("/api/auth/login", json={"username": "alice", "password": "correct-horse-battery-staple"}).json()["csrf_token"]
        client.headers["X-CSRF-Token"] = csrf
        pid = client.post("/api/projects", json={"name": "p", "classification": "private"}).json()["id"]
        cid = client.post("/api/conversations", json={"project_id": pid, "provider_id": "nb", "model": "m"}).json()["id"]
        client.post(f"/api/conversations/{cid}/messages", json={"content": "the plan for spring"}).raise_for_status()
        job = ctx.db.scalar("SELECT id FROM batch_jobs LIMIT 1")
        assert client.get(f"/api/batch/jobs/{job}/file").status_code == 200
        client.patch(f"/api/projects/{pid}", json={"classification": "local_only"}).raise_for_status()
        r = client.get(f"/api/batch/jobs/{job}/file")
        assert r.status_code == 409 and "spring" not in r.text


@pytest.mark.parametrize("unit", ["password", "secret_", "a@", "x://", "eyJaaaaaaaaaaa", "-----BEGIN PRIVATE KEY-----\n"])
def test_hiding_secrets_takes_linear_time(unit: str) -> None:
    text = unit * (60_000 // len(unit))
    t0 = time.perf_counter()
    redact(text)
    assert time.perf_counter() - t0 < 1.5
