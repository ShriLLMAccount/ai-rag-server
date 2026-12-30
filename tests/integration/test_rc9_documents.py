"""Files as documents and attachments: what is read of them, what is said about the rest, versions, progress.

EVIDENCE LEVEL: the application with files made for these tests (tests/fixtures/office_files.py); no file of a real Office program.
"""

from __future__ import annotations

import asyncio
import base64
import itertools
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_rc9_conversations import heard, new, say

from airag.core.files import FileStore
from airag.core.pictures import UnknownBuild, without_metadata
from airag.db import Database, migrate
from airag.retrieval import office, parsers
from airag.retrieval.chunking import chunk_document
from airag.retrieval.parsers import ParseError, ParseSkip, read_document
from fixtures import office_files as made

LIMIT = 5_000_000


def read(name: str, data: bytes, **kw: Any) -> parsers.ParsedDocument:
    return read_document(name, data, max_bytes=LIMIT, **kw)


def add(client: Any, pid: str, name: str, data: bytes, **form: str) -> dict[str, Any]:
    r = client.post("/api/files", data={"project_id": pid, "kind": "document", **form}, files={"file": (name, data, "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


def documents(client: Any, pid: str, **q: Any) -> dict[str, Any]:
    r = client.get(f"/api/projects/{pid}/documents", params=q)
    assert r.status_code == 200, r.text
    return r.json()


# -- formats ---------------------------------------------------------------------------------------------------------
def test_a_word_document_keeps_headings_lists_tables_and_notes() -> None:
    body = (made.para("Tours in winter", "berschrift1") + made.para("Boats", "H2") + made.para("life vests", extra="<w:numPr/>")
            + made.table([["Boat", "Seats"], ["Heron", "12"]])
            + "<w:p><w:r><w:t>Closed</w:t></w:r><w:del><w:r><w:delText>open</w:delText></w:r></w:del><w:r><w:tab/><w:t>on Mondays</w:t><w:footnoteReference w:id=\"2\"/></w:r></w:p>")
    notes = f'<w:footnotes {made.W}><w:footnote w:type="separator" w:id="0">{made.para("-----")}</w:footnote><w:footnote w:id="2">{made.para("Except in July.")}</w:footnote></w:footnotes>'
    d = read("plan.docx", made.docx(body, footnotes=notes))
    assert d.text == ("# Tours in winter\n\n## Boats\n\n- life vests\n\n| Boat | Seats |\n| --- | --- |\n| Heron | 12 |\n\nClosed\ton Mondays[note 2]\n[note 2] Except in July.\n")
    assert not d.has_source_lines
    assert [c.symbol for c in chunk_document(d.text, d.language, 60, 0)][:2] == ["Tours in winter", "Boats"]


def test_a_spreadsheet_keeps_sheets_row_numbers_dates_and_results() -> None:
    d = read("prices.xlsx", made.xlsx({"Prices": [(1, {"A": "Article", "B": "Price", "D": "Since"}), (4, {"A": "Rope", "B": 0.30000000000000004, "D": (45352, 1)}),
                                                 (5, {"A": "Anchor", "B": (0.07, 2), "C": True})], "Old": [(1, {"A": "x"})]}, hidden=("Old",)))
    assert d.text == ("## Sheet: Prices\n\nrow 1: Article | Price |  | Since\nrow 4: Rope | 0.3 |  | 2024-03-01\nrow 5: Anchor | 0.07 | TRUE\n\n## Sheet: Old (hidden)\n\nrow 1: x\n")


@pytest.mark.parametrize(("number", "old_mac", "text"), [("1", False, "1900-01-01"), ("59", False, "1900-02-28"), ("61", False, "1900-03-01"), ("0", True, "00:00:00"),
                                                       ("45352.75", False, "2024-03-01 18:00:00"), ("0.5", False, "12:00:00"), ("43890", True, "2024-03-01"), ("1e300", False, "1e300")])
def test_dates_are_counted_as_spreadsheets_count_them(number: str, old_mac: bool, text: str) -> None:
    assert office._date(number, old_mac) == text


def test_every_passage_of_a_table_names_the_columns_and_its_rows() -> None:
    rows = [(1, {"A": "Article", "B": "Price"})] + [(n, {"A": f"thing {n}", "B": n}) for n in range(2, 60)]
    d = read("prices.xlsx", made.xlsx({"Prices": rows}))
    chunks = chunk_document(d.text, d.language, 400, 50)
    assert len(chunks) > 3 and all(c.text.startswith("Sheet Prices\nrow 1: Article | Price\n") and len(c.text) <= 400 for c in chunks)
    assert chunks[0].text.count("Article") == 1 and chunks[0].symbol.startswith("Prices, rows 1-") and chunks[-1].symbol.endswith("-59")
    text = "name;age\n" + "\n".join(f"person {n};{n}" for n in range(200))
    chunks = chunk_document(text, "csv", 300, 50)
    assert all(c.text.startswith("name;age\n") and len(c.text) <= 300 for c in chunks)
    lines = text.split("\n")
    assert all(c.text.split("\n")[-1] == lines[c.end_line - 1] for c in chunks)  # the lines are those of the rows in the file
    assert [c.start_line for c in chunks[1:]] == [c.end_line + 1 for c in chunks[:-1]]  # nothing twice, nothing missing


def test_slides_come_in_the_order_of_the_talk_with_the_notes_of_the_speaker() -> None:
    d = read("talk.pptx", made.pptx([("Welcome", ["The harbour"], "Wait for silence."), ("Prices", ["Ten each"], "")]))
    assert d.text == "## Slide 1: Welcome\n\nThe harbour\nSpeaker notes: Wait for silence.\n\n## Slide 2: Prices\n\nTen each\n" and d.pages == 2


def test_a_notebook_is_read_as_its_cells() -> None:
    nb = ('{"metadata": {"kernelspec": {"language": "python"}}, "cells": [{"cell_type": "markdown", "source": ["# Tides\\n", "How high?"]},'
          ' {"cell_type": "code", "source": "1 + 1", "outputs": [{"data": {"text/plain": ["2"], "image/png": "' + "A" * 5000 + '"}}]}]}')
    d = read("tides.ipynb", nb.encode())
    assert d.text == "# Tides\nHow high?\n\n## Cell 2\n```python\n1 + 1\n```\nOutput:\n```\n2\n```\n"
    with pytest.raises(ParseError, match="not a notebook"):
        read("x.ipynb", b'{"cells": 5}')


def test_a_pdf_says_on_which_pages_no_text_was_found() -> None:
    d = read("scan.pdf", made.pdf(["The first page has some words.", "", "The third page as well."]))
    assert d.pages == 3 and "2" in d.note and "1 of 3 pages" in d.note
    with pytest.raises(ParseSkip, match="no text layer"):
        read("scan.pdf", made.pdf(["", ""]))


@pytest.mark.parametrize(("name", "words"), [("a.png", "Attach it to a question"), ("a.zip", "import a ZIP file"), ("a.doc", "Save it as DOCX"), ("a.ods", "Save it as XLSX"), ("a.exe", "binary")])
def test_what_cannot_be_read_says_what_can_be_done_instead(name: str, words: str) -> None:
    with pytest.raises(ParseSkip, match=words):
        read(name, b"\x00\x01")


# -- hostile files ---------------------------------------------------------------------------------------------------
def test_a_file_that_unpacks_to_very_much_is_refused_before_it_is_unpacked() -> None:
    big = made.para("a" * 30_000_000)
    with pytest.raises(ParseSkip, match="more than the allowed size"):
        read("bomb.docx", made.docx(big))
    many = made.archive({"xl/workbook.xml": made.xlsx({"a": []})[:0] or f"<workbook {made.S}><sheets>" + "".join(f'<sheet name="s{n}" sheetId="{n}" r:id="r"/>' for n in range(500)) + "</sheets></workbook>",
                         "xl/_rels/workbook.xml.rels": made.rels({"r": "worksheets/sheet1.xml"}),
                         "xl/worksheets/sheet1.xml": f"<worksheet {made.S}><sheetData/>" + " " * 1_000_000 + "</worksheet>"})
    with pytest.raises(ParseSkip, match="more than the allowed size"):  # one small part, used five hundred times
        read("again.xlsx", many)


@pytest.mark.parametrize("xml", ['<!DOCTYPE x [<!ENTITY a "b">]><w:document/>', "<w:document", "no xml"])
def test_declarations_and_damage_are_refused(xml: str) -> None:
    with pytest.raises(ParseError):
        read("x.docx", made.archive({"word/document.xml": xml}))
    with pytest.raises(ParseError):
        read("x.docx", b"PK\x03\x04 not an archive")


def test_a_reader_that_does_not_come_to_an_end_or_breaks_costs_one_file(monkeypatch: Any) -> None:
    good = made.docx(made.para("fine"))
    monkeypatch.setattr(parsers, "_CHILD", parsers._CHILD.replace("answer(a)", "while True: pass"))
    with pytest.raises(ParseError, match="too much time|longer than"):
        read("x.docx", good, time_s=1)
    monkeypatch.setattr(parsers, "_CHILD", parsers._CHILD.replace("while True: pass", "x = bytearray(3 * 1024**3)"))
    with pytest.raises(ParseError, match="memory"):
        read("x.docx", good)


def test_the_process_that_reads_a_file_knows_nothing_of_the_server_and_cannot_write(monkeypatch: Any, tmp_path: Any) -> None:
    monkeypatch.setenv("AIRAG_SOMETHING", "of the server")
    probe = ("import os\nw = 'no'\ntry:\n    os.write(os.open(" + repr(str(tmp_path / "x")) + ", os.O_CREAT | os.O_WRONLY), b'x' * 10); w = 'yes'\nexcept OSError:\n    pass\n"
             "print(json.dumps({'text': w + ' ' + ' '.join(k for k in os.environ if 'AIRAG' in k), 'language': 'docx', 'mime': ''}))")
    monkeypatch.setattr(parsers, "_CHILD", parsers._CHILD.replace("answer(a)", "import signal; signal.signal(signal.SIGXFSZ, signal.SIG_IGN)\n" + probe))
    assert read("x.docx", b"PK").text == "no "


# -- the list, versions, progress --------------------------------------------------------------------------------------
def test_the_list_says_what_was_read_and_what_not_and_why(client: Any) -> None:
    pid = client.post("/api/projects", json={"name": "Harbour"}).json()["id"]
    add(client, pid, "notes.md", b"# Tide\n\nHigh at noon.")
    add(client, pid, "photo.png", made.png(b"x"))
    add(client, pid, "half.pdf", made.pdf(["Words on the first page of it.", ""]))
    client.put(f"/api/projects/{pid}/files/content", json={"path": "copy.md", "content": "# Tide\n\nHigh at noon."})
    before = documents(client, pid)
    assert before["counts"]["waiting"] == 3 and {d["status"] for d in before["items"]} == {"waiting"}
    client.post(f"/api/projects/{pid}/index")
    r = documents(client, pid)
    by = {d["path"]: d for d in r["items"]}
    assert r["counts"] == {"all": 4, "read": 3, "partly": 1, "not_read": 1, "waiting": 0, "same": 2}
    assert by["notes.md"]["same_as"] == ["copy.md"] and by["copy.md"]["source"] == "workspace"
    assert "picture" in by["photo.png"]["error"] and "1 of 2 pages" in by["half.pdf"]["error"]
    assert [d["path"] for d in documents(client, pid, state="not_read")["items"]] == ["photo.png"]
    assert [d["path"] for d in documents(client, pid, q="HALF")["items"]] == ["half.pdf"]
    assert documents(client, pid, limit=1, offset=1)["total"] == 4
    p = client.get(f"/api/projects/{pid}/documents/{by['half.pdf']['id']}/passages").json()
    assert p["passages"][0]["page"] == 1 and "first page" in p["passages"][0]["text"]


def test_the_same_content_is_not_stored_twice_when_that_is_asked(client: Any) -> None:
    pid = client.post("/api/projects", json={"name": "Harbour"}).json()["id"]
    a = add(client, pid, "a.txt", b"the same words", once="true")
    b = add(client, pid, "b.txt", b"the same words", once="true")
    assert b["already_there"] and (b["id"], b["filename"]) == (a["id"], "a.txt")
    c = add(client, pid, "c.txt", b"the same words")
    assert "already_there" not in c and len(client.get("/api/files", params={"project_id": pid}).json()) == 2


def test_a_new_version_takes_the_place_of_the_old_one_with_its_protection(app_ctx: Any) -> None:
    client, ctx = app_ctx
    pid = client.post("/api/projects", json={"name": "Harbour", "classification": "public"}).json()["id"]
    old = add(client, pid, "tide.md", b"High tide at noon.", classification="sensitive")
    client.post(f"/api/projects/{pid}/index")
    doc = documents(client, pid)["items"][0]
    new_one = add(client, pid, "tide-2.md", b"High tide at four.")
    assert client.post(f"/api/projects/{pid}/documents/replace", json={"old": old["id"], "new": new_one["id"]}).json() == {"ok": True}
    client.post(f"/api/projects/{pid}/index")
    items = documents(client, pid)["items"]
    assert [(d["id"], d["path"], d["classification"]) for d in items] == [(doc["id"], "tide-2.md", "sensitive")]
    assert "four" in client.get(f"/api/projects/{pid}/documents/{doc['id']}/passages").json()["passages"][0]["text"]
    assert not (ctx.settings.uploads_dir / f"{old['id']}.bin").exists() and client.get(f"/api/files/{old['id']}/content").status_code == 404
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    foreign = add(client, other, "x.md", b"x")
    assert client.post(f"/api/projects/{pid}/documents/replace", json={"old": new_one["id"], "new": foreign["id"]}).status_code == 404


def test_a_version_that_arrives_while_the_index_runs_does_not_break_the_run(app_ctx: Any, monkeypatch: Any) -> None:
    from airag.retrieval import service

    client, ctx = app_ctx
    pid = client.post("/api/projects", json={"name": "Harbour"}).json()["id"]
    old = add(client, pid, "tide.md", b"noon")
    client.post(f"/api/projects/{pid}/index")
    doc = documents(client, pid)["items"][0]["id"]
    fresh = add(client, pid, "tide.md", b"four")
    store, real = service_store(ctx), service.read_document

    def meanwhile(path: str, data: bytes, **kw: Any) -> Any:
        if data == b"four":
            uid = ctx.db.scalar("SELECT owner_id FROM projects WHERE id = ?", (pid,))
            store.replace(uid, store.get(uid, old["id"]), store.get(uid, fresh["id"]))
        return real(path, data, **kw)

    monkeypatch.setattr(service, "read_document", meanwhile)
    r = client.post(f"/api/projects/{pid}/index").json()
    assert r["status"] == "ok" and r["errors"] == 0
    assert [(d["id"], d["status"]) for d in documents(client, pid)["items"]] == [(doc, "indexed")]


def service_store(ctx: Any) -> FileStore:
    return FileStore(ctx.db, ctx.settings.uploads_dir, LIMIT)


def test_one_document_can_be_read_again(app_ctx: Any) -> None:
    client, ctx = app_ctx
    pid = client.post("/api/projects", json={"name": "Harbour"}).json()["id"]
    add(client, pid, "a.md", b"one")
    add(client, pid, "b.md", b"two")
    client.post(f"/api/projects/{pid}/index")
    doc = documents(client, pid)["items"][0]
    r = client.post(f"/api/projects/{pid}/documents/{doc['id']}/read-again").json()
    assert (r["indexed"], r["unchanged"]) == (1, 1)


async def test_a_run_shows_where_it_is_can_be_ended_and_goes_on_later(settings: Any, monkeypatch: Any) -> None:
    from airag.core.context import build_context
    from airag.retrieval import service

    ctx = build_context(settings)
    uid = ctx.auth.create_user("demo", "a-long-password-here", is_admin=True).id
    pid = "p_run"
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES (?,?,?,1,1)", (pid, uid, "Harbour"))
    for n in range(4):
        ctx.workspace.write(pid, f"f{n}.md", f"text {n}")
    at_two, go_on, real, seen = asyncio.Event(), threading.Event(), service.read_document, []
    loop = asyncio.get_running_loop()

    def slow(path: str, data: bytes, **kw: Any) -> Any:
        seen.append(path)
        if len(seen) == 2:
            loop.call_soon_threadsafe(at_two.set)
            go_on.wait(20)
        return real(path, data, **kw)

    monkeypatch.setattr(service, "read_document", slow)
    clock = itertools.count()
    monkeypatch.setattr(service, "time", SimpleNamespace(monotonic=lambda: float(next(clock))))  # every look at the clock is a second later
    task = asyncio.create_task(ctx.retrieval.index_project(pid))
    await asyncio.wait_for(at_two.wait(), 20)
    st = ctx.retrieval.state(pid)
    assert st["status"] == "indexing" and st["progress"]["total"] == 4 and st["progress"]["seen"] == 1 and st["progress"]["current"] == "f1.md"
    assert ctx.retrieval.stop_indexing(pid)
    go_on.set()
    r = await task
    assert r["status"] == "stopped" and r["indexed"] == 2
    st = ctx.retrieval.state(pid)
    assert st["status"] == "idle" and "goes on from there" in st["error"] and st["chunks"] == 2
    assert not ctx.retrieval.stop_indexing(pid)
    r = await ctx.retrieval.index_project(pid)
    assert (r["status"], r["indexed"], r["unchanged"]) == ("ok", 2, 2) and ctx.retrieval.state(pid)["error"] is None


def test_the_documents_of_another_person_are_not_found(client: Any, app_ctx: Any) -> None:
    _, ctx = app_ctx
    uid = ctx.auth.create_user("somebody", "a-long-password-here").id
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES ('p_other', ?, 'x', 1, 1)", (uid,))
    for method, path in (("get", "documents"), ("get", "documents/d/passages"), ("post", "documents/d/read-again"), ("post", "index/stop"), ):
        assert getattr(client, method)(f"/api/projects/p_other/{path}").status_code == 404
    assert client.post("/api/projects/p_other/documents/replace", json={"old": "a", "new": "b"}).status_code == 404


def test_an_upgrade_reads_again_only_what_is_read_better_now(tmp_path: Any) -> None:
    db = Database(tmp_path / "a.sqlite")
    migrate.migrate(db)
    db.execute("INSERT INTO users(id, username, password_hash, created_at, updated_at) VALUES ('u', 'u', 'x', 1, 1)")
    db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES ('p', 'u', 'x', 1, 1)")
    rows = [("a.md", "markdown", "indexed", 3), ("b.docx", "docx", "indexed", 1), ("c.csv", "csv", "indexed", 1), ("d.csv", "csv", "indexed", 2), ("e.XLSX", "", "skipped", 0),
            ("f.png", "", "skipped", 0), ("g.ipynb", "json", "indexed", 1)]
    for name, lang, status, n in rows:
        db.execute("INSERT INTO documents(id, project_id, source, source_ref, path, language, status, chunk_count, sha256, chunk_format, created_at, updated_at)"
                   " VALUES (?, 'p', 'upload', ?, ?, ?, ?, ?, 'abc', 'now', 1, 1)", (name, name, name, lang, status, n))
    db.conn.executescript((Path(migrate.__file__).parent / "migrations" / "0012_files.sql").read_text())
    again = {r["path"] for r in db.query("SELECT path FROM documents WHERE chunk_format = '' OR sha256 = ''")}
    assert again == {"b.docx", "d.csv", "e.XLSX", "g.ipynb"}


# -- pictures --------------------------------------------------------------------------------------------------------
def test_a_photo_goes_to_a_model_without_place_and_device_but_upright() -> None:
    secret = b"GPS 12.345 of my home"
    for data, mime in ((made.jpeg(6, secret), "image/jpeg"), (made.png(secret), "image/png")):
        assert secret in data
        out = without_metadata(data, mime)
        assert secret not in out and without_metadata(out, mime) == out
        assert b"\x01\x12\x00\x03\x00\x00\x00\x01\x00\x06" in out  # orientation 6
    out = without_metadata(made.jpeg(1, secret), "image/jpeg")
    assert b"Exif" not in out and b"ICC_PROFILE" in out and out.startswith(b"\xff\xd8\xff\xe0") and out.endswith(b"\x78\xff\xd9")
    body = (b"VP8X" + (10).to_bytes(4, "little") + b"\x0c" + bytes(9) + b"VP8L" + (3).to_bytes(4, "little") + b"abc\x00" + b"EXIF" + (len(secret)).to_bytes(4, "little") + secret + b"\x00")
    out = without_metadata(b"RIFF" + (len(body) + 4).to_bytes(4, "little") + b"WEBP" + body, "image/webp")
    assert secret not in out and out[20] == 0 and int.from_bytes(out[4:8], "little") == len(out) - 8
    with pytest.raises(UnknownBuild):  # it was given back as it is before, with whatever it says about its maker
        without_metadata(b"\xff\xd8 broken", "image/jpeg")


def test_a_picture_is_sent_without_its_metadata_and_a_table_as_text(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    got = heard(ctx, monkeypatch)
    cid = new(client)
    secret = b"taken at my home"

    def attach(name: str, data: bytes) -> dict[str, Any]:
        return dict(client.post("/api/files", data={"conversation_id": cid}, files={"file": (name, data, "application/octet-stream")}).json())

    f, t = attach("p.png", made.png(secret)), attach("t.xlsx", made.xlsx({"Crew": [(1, {"A": "Ada", "B": 7})]}))
    assert "are not sent to the model" in client.get(f"/api/files/{f['id']}/text").json()["note"]
    image = ctx.chat._read_attachments([f], vision=True, max_chars=1000)[0].image
    sent = base64.b64decode(image.split(",")[1])
    assert secret not in sent and sent.startswith(b"\x89PNG")
    assert ctx.chat._read_attachments([f], vision=False, max_chars=1000)[0].note == "image p.png omitted: selected model does not accept images"
    say(client, cid, "Who is in the crew?", attachment_ids=[t["id"]])
    assert "row 1: Ada | 7" in str(got[-1])
