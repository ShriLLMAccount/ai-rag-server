"""A server without the git binary must answer git requests with a clear 503, not a 500 or a crash."""

from __future__ import annotations

from pathlib import Path

import pytest


def test_git_endpoints_report_missing_git(app_ctx, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ctx = app_ctx
    pid = client.post("/api/projects", json={"name": "nogit"}).json()["id"]
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    monkeypatch.setenv("PATH", str(empty_bin))

    r = client.post(f"/api/projects/{pid}/git/init")
    assert r.status_code == 503
    assert "git is not installed" in r.json()["detail"]

    # Read-only status must not turn into a 500 either (404: not a repository yet).
    r = client.get(f"/api/projects/{pid}/git/status")
    assert r.status_code in (404, 503)
    if r.status_code == 503:
        assert "git is not installed" in r.json()["detail"]
