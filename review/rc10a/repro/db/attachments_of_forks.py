"""Demonstrates existing defects: attachments that a conversation shares with its continuation ("go on from here"), when one of them is
moved between projects. The attachment row keeps the project of the conversation it was uploaded to, and the deletion of a project looks
only at that column (routes_chat.delete_project, conversations.fork / move).

 1. the continuation lives in project Q or in none; deleting P destroys the attachment that it still shows
 2. the same continuation cannot be asked again before that (403)
 3. (and 4.) the attachment of a deleted conversation survives, reachable by nobody, when the project of its last user is deleted

    AIRAG_SRC=<repo> python attachments_of_forks.py
"""

import logging

from dbcommon import app, done, new_conv, new_project, note, ok, say, temp_data, upload, verdict


def main() -> None:
    with temp_data() as data, app(data) as (c, ctx):
        p, q = new_project(c, "P"), new_project(c, "Q")
        a = new_conv(c, project_id=p)
        f = upload(c, "contract.txt", "the only copy", conversation_id=a, project_id=p, kind="attachment")  # as the page sends it
        say(c, a, "What does it say?", attachment_ids=[f["id"]])
        b = ok(c.post(f"/api/messages/{ok(c.get(f'/api/conversations/{a}'))['messages'][-1]['id']}/fork"))["id"]
        ok(c.patch(f"/api/conversations/{b}", json={"project_id": q}))
        r = c.post(f"/api/conversations/{b}/regenerate", json={"stream": False})
        verdict(r.status_code == 200, f"a moved continuation can ask again about its attachment: {r.status_code} {r.text[:120] if r.status_code != 200 else ''}")
        ok(c.delete(f"/api/projects/{p}"))
        there = ok(c.get(f"/api/conversations/{b}"))["messages"][0]["attachments"]
        r = c.get(f"/api/files/{f['id']}/content")
        verdict(r.status_code == 200, f"after deleting P, the conversation in Q still has its attachment: the message names {there[0]['filename']}, download says {r.status_code}")
        note(f"files on disk: {len(list((data / 'uploads').iterdir()))}, conversation in Q still open: {c.get(f'/api/conversations/{b}').status_code}")

        # the other way round
        a = new_conv(c)
        f = upload(c, "private.txt", "MARKER-TO-BE-DELETED", conversation_id=a, kind="attachment")
        say(c, a, "What does it say?", attachment_ids=[f["id"]])
        b = ok(c.post(f"/api/messages/{ok(c.get(f'/api/conversations/{a}'))['messages'][-1]['id']}/fork"))["id"]
        ok(c.patch(f"/api/conversations/{b}", json={"project_id": q}))
        ok(c.delete(f"/api/conversations/{a}"))
        ok(c.delete(f"/api/projects/{q}"))
        n = ctx.db.scalar("SELECT COUNT(*) FROM conversations")
        left = [x for x in (data / "uploads").iterdir()]
        row = ctx.db.one("SELECT project_id, conversation_id FROM files WHERE id = ?", (f["id"],))
        verdict(not left, f"with both conversations deleted ({n} left), the attachment is deleted too: files on disk {len(left)}, row {dict(row) if row else None}")
        ctx.tidy()
        note(f"after the clean-up of the application: {len(list((data / 'uploads').iterdir()))} file(s)")

        from airag.core.files import FileStore

        (data / "uploads" / left[0].name).unlink()
        ctx.db.execute("DELETE FROM files")
        a = new_conv(c)
        upload(c, "private.txt", "MARKER-TO-BE-DELETED", conversation_id=a, kind="attachment")
        logging.getLogger("airag.app").disabled = True  # the error is made on purpose
        real, FileStore.delete = FileStore.delete, lambda *x: (_ for _ in ()).throw(RuntimeError("the process ends here"))
        try:
            c.delete(f"/api/conversations/{a}")
        except RuntimeError:
            pass
        FileStore.delete = real
        ctx.tidy()
        n = len(list((data / "uploads").iterdir()))
        verdict(n == 0, f"end of the process while a conversation is deleted: {n} attachment(s) stay, conversations left: {ctx.db.scalar('SELECT COUNT(*) FROM conversations')}")
    done()


if __name__ == "__main__":
    main()
