"""Launch a private disposable UI, test it with Node/Playwright, leave only optional screenshots."""
import os
import secrets
import subprocess
import tempfile
from pathlib import Path

from airag.api.app import create_app
from airag.config import Settings
from airag.core.context import build_context
from fixtures.servers import LiveServer

with tempfile.TemporaryDirectory() as tmp:
    settings = Settings(data_dir=Path(tmp) / "data", connections="this_computer")
    app = build_context(settings)
    pw = secrets.token_hex(16)
    app.auth.create_user("tester", pw, is_admin=True)
    with LiveServer(create_app(app)) as server:
        subprocess.run(["node", str(Path(__file__).with_suffix(".cjs"))], check=True, timeout=150,
                       env=dict(os.environ, BASE=server.url, TEST_SESSION=pw, OUT=os.getenv("SHOTS", tmp)))
