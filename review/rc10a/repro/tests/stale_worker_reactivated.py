"""Demonstrates an EXISTING small defect: a notebook worker that was stale when its token was withdrawn is refused, but its record says "active" afterwards.

Run: AIRAG_SRC=/path/to/ai-rag-server python stale_worker_reactivated.py     (temporary installation, no network)
"""
import os
import pathlib
import sys
import tempfile

SRC = pathlib.Path(os.environ.get("AIRAG_SRC") or pathlib.Path(__file__).resolve().parents[2]).resolve()
sys.path.insert(0, str(SRC / "backend"))
from airag.config import load_settings  # noqa: E402
from airag.core.context import build_context  # noqa: E402
from airag.providers.base import ProviderConfig  # noqa: E402
from airag.workers.broker import WorkerAuthError  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    ctx = build_context(load_settings(env={"AIRAG_DATA_DIR": tmp, "AIRAG_LOG_JSON": "false"}))
    ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="Pool", locality="worker_pool", approved_classifications=["public"]))
    b = ctx.broker
    token, info = b.create_enrollment("pool")
    wid, wtoken, _ = b.register(token, name="w", models=[], capabilities={})
    ctx.db.execute("UPDATE workers SET last_heartbeat_at = 1 WHERE id = ?", (wid,))
    b.reap()
    said = [ctx.db.scalar("SELECT status FROM workers WHERE id = ?", (wid,))]
    b.revoke_enrollment(info["id"])
    said.append(ctx.db.scalar("SELECT status FROM workers WHERE id = ?", (wid,)))
    try:
        b.authenticate(wtoken)
        refused = False
    except WorkerAuthError as exc:
        refused = str(exc)
    said.append(ctx.db.scalar("SELECT status FROM workers WHERE id = ?", (wid,)))
    ctx.db.close()
print("status: before the withdrawal, after it, after the worker came back:", said, "| refused:", refused)
print("PASS" if refused and said[2] != "active" else "DEFECT: refused, but recorded as active" if refused else "DEFECT: a withdrawn worker works again")
