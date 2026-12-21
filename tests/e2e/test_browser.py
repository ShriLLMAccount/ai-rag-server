"""Browser end-to-end test: drives the real UI in headless Chromium against a live server.

Uses Node.js Playwright (``require('playwright')``). Install the pinned version with ``npm ci`` in this
directory, then ``npx playwright install chromium``. The test is skipped when Node.js or Playwright is not
available. Only the simulated provider is used.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from airag.api.app import create_app
from airag.core.context import build_context
from conftest import TEST_PASSWORD, make_settings
from fixtures.servers import LiveServer

pytestmark = [pytest.mark.browser, pytest.mark.slow]

SCRIPT = Path(__file__).with_name("ui_walk.cjs")


def _playwright_available() -> bool:
    node = shutil.which("node")
    if not node:
        return False
    # Resolve from this directory so a pinned tests/e2e/node_modules (npm ci) is found as well.
    r = subprocess.run([node, "-e", "require('playwright')"], cwd=SCRIPT.parent, capture_output=True, timeout=30,
                       check=False)
    return r.returncode == 0


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_ui_walkthrough(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    app = create_app(ctx, background=True)
    shots = tmp_path / "screenshots"
    shots.mkdir()
    env = {**os.environ, "AIRAG_E2E_USER": "admin", "AIRAG_E2E_PASSWORD": TEST_PASSWORD, "OUT": str(shots)}
    with LiveServer(app) as srv:
        env["BASE"] = srv.url
        r = subprocess.run(["node", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=300, check=False)
    ctx.db.close()
    print(r.stdout)
    assert r.returncode == 0, f"browser walkthrough failed:\n{r.stdout}\n{r.stderr}\nscreenshots: {shots}"
    assert "FAIL" not in r.stdout
