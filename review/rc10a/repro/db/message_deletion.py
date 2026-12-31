"""Demonstrates an existing defect: "Delete with its answer" of a question leaves its attachment, the notebook job with the complete prompt, and a
summary made of it on the server. The page shows none of the three as belonging to anything afterwards.

    AIRAG_SRC=<repo> python message_deletion.py
"""

from dbcommon import app, done, new_conv, note, ok, say, temp_data, upload, verdict

WORD = "zqwvkmarker"


def main() -> None:
    from airag.providers.base import ProviderConfig

    with temp_data() as data, app(data) as (c, ctx):
        cid = new_conv(c)
        f = upload(c, "payslip.txt", f"salary {WORD}", conversation_id=cid, kind="attachment")
        say(c, cid, f"What is {WORD}?", attachment_ids=[f["id"]])
        for i in range(4):
            say(c, cid, f"harmless {i}")
        ok(c.post(f"/api/conversations/{cid}/summary"))
        ok(c.put(f"/api/conversations/{cid}/summary", json={"text": f"It was about {WORD}."}))
        ok(c.delete(f"/api/messages/{ok(c.get(f'/api/conversations/{cid}'))['messages'][0]['id']}"))
        v = ok(c.get(f"/api/conversations/{cid}"))
        note(f"the page: {WORD in str(v)=}, summary shown: {v['summary']}")
        fid = f["id"]
        verdict(c.get(f"/api/files/{fid}/content").status_code == 404, f"the attachment of the deleted question is gone (GET says {c.get(f'/api/files/{fid}/content').status_code})")
        verdict(not ctx.db.scalar("SELECT COUNT(*) FROM conversation_summaries WHERE instr(text, ?)", (WORD,)), "the summary that repeats it is gone (it is hidden, not deleted)")

        ctx.providers.upsert(ProviderConfig(id="nb", kind="batch_export", display_name="Notebook", locality="worker_pool", approved_classifications=["public", "private"],
                                            config={"models": [{"id": "m"}]}))
        cid = new_conv(c, provider_id="nb", model="m")
        say(c, cid, f"What is {WORD}?")
        ok(c.delete(f"/api/messages/{ok(c.get(f'/api/conversations/{cid}'))['messages'][0]['id']}"))
        jobs = ctx.db.query("SELECT id, status, instr(job_json, ?) AS has FROM batch_jobs", (WORD,))
        verdict(not any(j["has"] for j in jobs), f"the notebook job made for the deleted question is without its text: {[(j['status'], bool(j['has'])) for j in jobs]}")
        listed = ok(c.get("/api/batch/jobs")) if c.get("/api/batch/jobs").status_code == 200 else None
        note(f"job list: {str(listed)[:200]}")
        r = c.get(f"/api/batch/jobs/{jobs[0]['id']}/content")
        note(f"its content can still be opened: {r.status_code}, contains the text: {WORD in r.text}")
    done()


if __name__ == "__main__":
    main()
