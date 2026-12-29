#!/usr/bin/env python3
"""Makes the small synthetic backup of this machine's kind: python tests/fixtures/archives/make.py OUTPUT

``x86_64.tar.gz`` was made on x86-64, ``aarch64.tar.gz`` on ARM64 (a GitHub runner), both with 0.1.0rc7. tests/integration/
test_rc7_archives.py restores them wherever it runs: a move between the architectures, and later versions with archives of this one.
Everything in them is invented; the password of the account is in the test.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import tempfile
from pathlib import Path

FILES = {"docs/harbor.md": "# Harbor\n\nThe lantern at the pier is made of copper.\n", "docs/größe.txt": "Umlaute: äöü, 灯台\n",
         "run.sh": "#!/bin/sh\necho synthetic\n", "src/main.py": "def lantern() -> str:\n    return 'copper'\n"}


def make(out: Path, tmp: Path) -> None:
    from airag.core.context import build_context
    from airag.ops.backup import create_backup
    from conftest import TEST_PASSWORD, make_settings

    ctx = build_context(make_settings(tmp))
    user = ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES ('p_00000000000000000000000000000001',?,'harbor','sensitive',1,1)", (user.id,))
    pid = "p_00000000000000000000000000000001"
    for path, text in FILES.items():
        ctx.workspace.write(pid, path, text)
    ws = ctx.settings.workspaces_dir / pid
    (ws / "run.sh").chmod(0o755)
    (ws / "empty").mkdir()
    (ws / "link.md").symlink_to("docs/harbor.md")
    for args in (["init", "-b", "main"], ["add", "-A"], ["commit", "-m", "first"], ["gc", "-q"]):
        subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.invalid", *args], cwd=ws, check=True, capture_output=True)
    asyncio.run(ctx.retrieval.index_project(pid))
    ctx.db.execute("INSERT INTO conversations(id, owner_id, project_id, title, created_at, updated_at) VALUES ('c_00000000000000000000000000000001',?,?,'About the lantern',1.5,2.25)", (user.id, pid))
    ctx.db.execute("INSERT INTO messages(id, conversation_id, role, content, status, created_at, updated_at) VALUES ('m_00000000000000000000000000000001','c_00000000000000000000000000000001','user','Of what is it made?','complete',2.25,2.25)")
    ctx.db.close()
    create_backup(ctx.settings, out)


if __name__ == "__main__":
    sys.path[:0] = [str(Path(__file__).resolve().parents[3] / "backend"), str(Path(__file__).resolve().parents[2])]
    with tempfile.TemporaryDirectory() as d:
        make(Path(sys.argv[1]).resolve(), Path(d))
