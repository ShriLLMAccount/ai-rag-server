"""What is left in the data directory after something was deleted through the HTTP interface? A unique word goes in, is deleted the way the
page does it, and then every byte of the data directory is searched for it: while the application runs, and after an orderly stop.
Rows and tables that still hold it are named. Reports; a DEFECT line says that the text of the confirmation or of the manual promises more.

    AIRAG_SRC=<repo> python deletion_search.py
    DBCHECK_SECURE_DELETE=off ...      the same with a SQLite that does not overwrite what it deletes (the application does not ask for it)
"""

from __future__ import annotations

import sqlite3

from dbcommon import app, done, find, new_conv, new_project, note, ok, say, temp_data, upload, verdict


def tables(data, word: str) -> dict[str, int]:
    """Table.column -> number of rows that hold the word (full-text shadow tables included)."""
    conn = sqlite3.connect(f"{(data / 'airag.db').resolve().as_uri()}?mode=ro", uri=True)
    out = {}
    for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND sql NOT LIKE 'CREATE VIRTUAL%'").fetchall():
        for col in [r[1] for r in conn.execute(f"PRAGMA table_info({t})")]:
            n = conn.execute(f"SELECT COUNT(*) FROM {t} WHERE instr(lower(CAST({col} AS BLOB)), CAST(? AS BLOB)) OR instr(CAST({col} AS BLOB), CAST(? AS BLOB))", (word, word.upper())).fetchone()[0]  # noqa: S608
            if n:
                out[f"{t}.{col}"] = n
    conn.close()
    return out


WORDS = iter(f"zq{x}xwvkmarkerj{x}" for x in "abcdefghiklmnoprstuvw")


def case(title: str, make, promise: str = "", expect: tuple[str, ...] = (), restart_between: bool = True) -> None:
    """make(client, ctx, word) -> delete(client, ctx)"""
    word = next(WORDS)
    with temp_data() as data:
        with app(data) as (c, ctx):
            delete = make(c, ctx, word)
            before = tables(data, word)
            if not restart_between:
                delete(c, ctx)
        if restart_between:
            with app(data) as (c, ctx):
                delete(c, ctx)
                live = find(data, word)
        else:
            live = []
        # searched without the first two letters: the full-text index leaves out what neighbouring words share
        after, files = tables(data, word[3:]), find(data, word[3:])
        print(f"\n== {title}")
        note(f"before: {before}")
        note(f"files with it while running: {live}; after a stop: {files}; rows: {after}")
        left = {k: v for k, v in after.items() if k not in expect}
        verdict(not left and not [f for f in files if f != "airag.db" or not after], f"{promise or 'nothing is left'}" + (f" -> left: {left or files}" if left or (files and not after) else ""))


def document(c, ctx, word):
    p = new_project(c)
    f = upload(c, "notes.md", f"# Kiln notes\n\nThe code word of the kiln is {word}. " + "Glaze and firing notes follow here. " * 20, project_id=p, kind="document")
    for i in range(3):
        upload(c, f"other{i}.md", f"# Other {i}\n\n" + f"Something else about pottery {i}. " * 60, project_id=p, kind="document")
    ok(c.post(f"/api/projects/{p}/index"))

    def delete(c, ctx):
        ok(c.delete(f"/api/files/{f['id']}"))
        ok(c.post(f"/api/projects/{p}/index"))
    return delete


def document_in_answer(c, ctx, word):
    p = new_project(c)
    f = upload(c, "notes.md", f"# Kiln notes\n\nThe code word of the kiln is {word}.", project_id=p, kind="document")
    ok(c.post(f"/api/projects/{p}/index"))
    cid = new_conv(c, project_id=p)
    say(c, cid, "What is the code word of the kiln?")
    return lambda c, ctx: ok(c.delete(f"/api/files/{f['id']}"))


def conversation(c, ctx, word):
    cid = new_conv(c, title=f"about {word}", system_prompt=f"always say {word}")
    f = upload(c, f"{word}.txt", f"secret {word}", conversation_id=cid, kind="attachment")
    say(c, cid, f"the word is {word}", attachment_ids=[f["id"]])
    for i in range(3):
        say(c, cid, f"more {word} {i}")
    m = ok(c.get(f"/api/conversations/{cid}"))["messages"]
    ok(c.post(f"/api/messages/{m[-2]['id']}/edit", json={"content": f"changed {word}", "stream": False}))
    ok(c.post(f"/api/conversations/{cid}/summary"))
    ok(c.put(f"/api/conversations/{cid}/summary", json={"text": f"summary {word}"}))
    return lambda c, ctx: ok(c.delete(f"/api/conversations/{cid}"))


def message(c, ctx, word):
    cid = new_conv(c)
    f = upload(c, "a.txt", f"secret {word}", conversation_id=cid, kind="attachment")
    say(c, cid, f"first {word}", attachment_ids=[f["id"]])
    for i in range(4):
        say(c, cid, f"harmless {i}")
    ok(c.post(f"/api/conversations/{cid}/summary"))
    ok(c.put(f"/api/conversations/{cid}/summary", json={"text": f"summary: the word was {word}"}))
    first = ok(c.get(f"/api/conversations/{cid}"))["messages"][0]["id"]
    return lambda c, ctx: ok(c.delete(f"/api/messages/{first}"))


def project(c, ctx, word):
    p = new_project(c, f"P {word}", description=word)
    ok(c.put(f"/api/projects/{p}/files/content", json={"path": f"src/{word}.py", "content": f"def {word}():\n    return '{word}'\n"}))
    upload(c, f"{word}.md", f"# {word}\n\ntext {word}", project_id=p, kind="document")
    ok(c.post(f"/api/projects/{p}/index"))
    cid = new_conv(c, project_id=p)
    say(c, cid, f"What about {word}?")
    ok(c.get(f"/api/projects/{p}/map"))
    ok(c.post(f"/api/projects/{p}/memory", json={"kind": "decision", "text": f"we use {word}"}))
    ok(c.post(f"/api/projects/{p}/files/delete", json={"path": f"src/{word}.py"}))
    ok(c.post("/api/tasks", json={"objective": f"do {word}", "project_id": p}))
    return lambda c, ctx: ok(c.delete(f"/api/projects/{p}"))


def workspace_file(c, ctx, word):
    p = new_project(c)
    ok(c.put(f"/api/projects/{p}/files/content", json={"path": "secret.py", "content": f"KEY = '{word}'\n"}))
    ok(c.post(f"/api/projects/{p}/index"))

    def delete(c, ctx):
        ok(c.post(f"/api/projects/{p}/files/delete", json={"path": "secret.py", "forever": True}))
        ok(c.post(f"/api/projects/{p}/index"))
    return delete


def main() -> None:
    case("a document of a project, removed, index run again", document, "'deleted from this server, with everything a search knew of it' (confirmation of Remove)")
    case("a document that an answer has used", document_in_answer, "answers keep their passages, as the confirmation says; nothing else is left", ("messages.citations_json", "messages.content", "messages.grounding_json"))
    case("a conversation with attachment, versions, summary", conversation, "'... and all its messages. What was attached to it goes as well'")
    case("the first question of a conversation, with an attachment and a summary", message, "the message, its attachment and the summary made of it are gone")
    case("a project with everything in it", project, "'Delete project, its workspace, documents and conversations. This cannot be undone'")
    case("a file of the workspace, deleted for good", workspace_file, "'Delete it for good'")
    done()


if __name__ == "__main__":
    main()
