"""Demonstrates an existing defect: for a conversation answered by a worker pool, the whole prompt (question, history, document passages) is
also stored in inference_jobs.request_json. Deleting the conversation leaves that row; it goes only with a clean-up seven days after its end.

    AIRAG_SRC=<repo> python worker_job_after_deletion.py
"""

import threading
import time

from dbcommon import app, done, new_conv, note, ok, temp_data, verdict

WORD = "zqwvkmarker"


def main() -> None:
    from airag.providers.base import ProviderConfig

    with temp_data() as data, app(data) as (c, ctx):
        ctx.providers.upsert(ProviderConfig(id="pool", kind="worker_pool", display_name="pool", locality="worker_pool", approved_classifications=["public"],
                                            config={"models": [{"id": "m"}]}))
        cid = new_conv(c, provider_id="pool", model="m", classification="public")
        r = {}
        t = threading.Thread(target=lambda: r.setdefault("r", c.post(f"/api/conversations/{cid}/messages", json={"content": f"remember {WORD}", "stream": False})))
        t.start()
        for _ in range(200):
            if ctx.db.scalar("SELECT COUNT(*) FROM inference_jobs"):
                break
            time.sleep(0.02)
        m = ctx.db.scalar("SELECT id FROM messages WHERE status='streaming'")
        if m:
            ok(c.post(f"/api/messages/{m}/cancel"))
        t.join(20)
        note(f"jobs: {[tuple(x) for x in ctx.db.query('SELECT status, length(request_json) FROM inference_jobs')]}")
        ok(c.delete(f"/api/conversations/{cid}"))
        ctx.broker.reap() if hasattr(ctx.broker, "reap") else None
        left = ctx.db.scalar("SELECT COUNT(*) FROM inference_jobs WHERE instr(request_json, ?)", (WORD,))
        verdict(left == 0, f"after deleting the conversation no worker job holds its text any more: {left} row(s) do")
    done()


if __name__ == "__main__":
    main()
