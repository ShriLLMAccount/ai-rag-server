"""RC9: what the internal review of privacy and security found, each as the test that would have found it.

EVIDENCE LEVEL: the application over HTTP with its test client, its own functions, and files made for the test; no model and no network.
"""

from __future__ import annotations

import asyncio
import io
import json
import struct
import threading
import time
import zipfile
import zlib
from typing import Any

import pytest

from airag.core import redaction
from airag.core.pictures import UnknownBuild, without_metadata
from airag.grounding.text import plain_numbers
from airag.providers.openai_compatible import validate_base_url
from airag.retrieval import parsers
from airag.retrieval.parsers import ParseError, parse_bytes, read_document
from conftest import TEST_PASSWORD, login
from fixtures import office_files as made

BEGIN, END = "-----BEGIN " + "PRIVATE KEY-----", "-----END " + "PRIVATE KEY-----"


# -- time and memory -------------------------------------------------------------------------------------------------
def test_a_text_with_many_beginnings_of_keys_does_not_stop_the_server() -> None:
    t = time.perf_counter()
    text, n = redaction.redact(f"{BEGIN}\n" * 40_000 + "-----END nothing")
    assert time.perf_counter() - t < 3 and n == 0 and text.startswith(BEGIN)
    text, n = redaction.redact(f"{BEGIN}\n" * 40_000 + END)
    assert (text, n) == (redaction.REDACTED + "\n" * 40_000, 1)


def test_keys_are_still_found_and_lines_keep_their_numbers() -> None:
    key = f"{BEGIN}\nabc\ndef\n{END}"
    assert redaction.redact(f"a\n{key}\nb\n{key} c {END}\nd") == (f"a\n{redaction.REDACTED}\n\n\n\nb\n{redaction.REDACTED}\n\n\n c {END}\nd", 2)
    assert redaction.redact(f"{END}\n{BEGIN}")[1] == 0
    assert redaction.redact(f"{BEGIN} x {BEGIN} y {END} z") == (f"{redaction.REDACTED} z", 1)
    rsa = key.replace("PRIVATE", "RSA PRIVATE")
    assert redaction.redact(rsa) == (redaction.REDACTED + "\n\n\n", 1)


def test_a_question_with_thousands_of_codes_is_not_thousands_of_searches(app_ctx: Any, monkeypatch: Any) -> None:
    client, ctx = app_ctx
    pid = client.post("/api/projects", json={"name": "p"}).json()["id"]
    client.post("/api/files", data={"project_id": pid, "kind": "document"}, files={"file": ("a.md", b"# Pump\n\nThe pump is blue.", "text/markdown")})
    client.portal.call(ctx.retrieval.index_project, pid)
    cid = client.post("/api/conversations", json={"provider_id": "simulated", "project_id": pid}).json()["id"]
    asked: list[str] = []
    before = ctx.retrieval.mentions

    def mentions(project: str, word: str) -> bool:
        asked.append(threading.current_thread().name)
        return bool(before(project, word))

    monkeypatch.setattr(ctx.retrieval, "mentions", mentions)
    question = "Is the pump blue? " + " ".join(f"AB-{i}" for i in range(3000))
    r = client.post(f"/api/conversations/{cid}/preview", json={"content": question})
    assert r.status_code == 200 and 0 < len(asked) <= 50
    loop = client.portal.call(_thread)
    assert loop not in asked


async def _thread() -> str:
    return threading.current_thread().name


def test_a_table_in_a_table_is_read_once() -> None:
    inner = made.table([["inner one", "inner two"]])
    body = f"<w:tbl><w:tr><w:tc>{made.para('outer')}{inner}</w:tc><w:tc>{made.para('beside')}</w:tc></w:tr></w:tbl>"
    text = parse_bytes("a.docx", made.docx(body), max_bytes=1_000_000).text
    assert [text.count(w) for w in ("outer", "inner one", "beside")] == [1, 1, 1]
    deep = made.para("core")
    for _ in range(18):
        deep = f"<w:tbl><w:tr><w:tc>{deep}</w:tc></w:tr></w:tbl>"
    assert parse_bytes("a.docx", made.docx(deep), max_bytes=1_000_000).text.count("core") == 1
    # Rows and cells inside a control belong to the table as well.
    wrapped = f"<w:tbl><w:sdt><w:sdtContent><w:tr><w:sdt><w:sdtContent><w:tc>{made.para('in a control')}</w:tc></w:sdtContent></w:sdt></w:tr></w:sdtContent></w:sdt></w:tbl>"
    assert "| in a control |" in parse_bytes("a.docx", made.docx(wrapped), max_bytes=1_000_000).text


def _wide(cells: int, length: int) -> bytes:
    """A workbook in which many cells name the same long text."""
    names = [chr(65 + i // 26 - 1) * (i >= 26) + chr(65 + i % 26) for i in range(cells)]
    return made.xlsx({"a": [(1, dict.fromkeys(names, "x"))]}) if length == 1 else made.archive({
        **_parts(made.xlsx({"a": [(1, dict.fromkeys(names, "x"))]})), "xl/sharedStrings.xml": f"<sst {made.S}>" + f"<si><t>{'a' * length}</t></si>" * cells + "</sst>"})


def _parts(data: bytes) -> dict[str, str | bytes]:
    z = zipfile.ZipFile(io.BytesIO(data))
    return {n: z.read(n) for n in z.namelist()}


def test_a_small_workbook_does_not_become_an_enormous_text(monkeypatch: Any) -> None:
    from airag.retrieval import office

    data = _wide(100, 20_000)
    text, note = office.xlsx(data, 20_000_000, max_text=100_000)
    assert len(text) < 130_000 and note == "only the first 0 rows were read"
    assert not office.xlsx(_wide(100, 1), 20_000_000, max_text=100_000)[1]
    monkeypatch.setattr(parsers, "MOST_TEXT", 8_000_000)
    many = "".join(made.para("word " * 200) for _ in range(9000))
    d = read_document("a.docx", made.docx(many), max_bytes=5_000_000)
    assert len(d.text) == 8_000_000 and "only the first 8 million characters" in d.note


def test_no_more_than_two_files_are_read_at_once(monkeypatch: Any) -> None:
    going, most, lock = [0], [0], threading.Lock()

    def slow(*_: Any) -> Any:
        with lock:
            going[0] += 1
            most[0] = max(most[0], going[0])
        time.sleep(0.1)
        with lock:
            going[0] -= 1

    monkeypatch.setattr(parsers, "_in_a_process", slow)
    threads = [threading.Thread(target=read_document, args=("a.docx", b"x"), kwargs={"max_bytes": 10}) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert most == [2]


def test_a_file_that_cannot_be_read_is_tried_once(app_ctx: Any, monkeypatch: Any) -> None:
    from airag.core import chat

    client, _ = app_ctx
    cid = client.post("/api/conversations", json={"provider_id": "simulated"}).json()["id"]
    f = client.post("/api/files", data={"conversation_id": cid}, files={"file": ("a.docx", made.docx(made.para("x")), "application/octet-stream")}).json()
    tried = []

    def broken(*_: Any, **__: Any) -> Any:
        tried.append(1)
        raise ParseError("reading it took longer than 60 seconds and was ended")

    monkeypatch.setattr(chat, "read_document", broken)
    for _ in range(3):
        assert "took longer" in client.get(f"/api/files/{f['id']}/text").json()["note"]
    client.post(f"/api/conversations/{cid}/messages", json={"content": "What is in it?", "attachments": [f["id"]], "stream": False})
    assert len(tried) == 1


def test_a_number_with_hundreds_of_digits_is_a_text() -> None:
    long = "1" * 400
    assert long in plain_numbers(f"The code is {long} and 1,234.50.") and "1234.5" in plain_numbers(f"The code is {long} and 1,234.50.")


# -- pictures --------------------------------------------------------------------------------------------------------
GPS = b"MM\0*GPS-52.5200N-13.4050E"


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def test_a_picture_whose_data_cannot_be_removed_is_not_sent(app_ctx: Any) -> None:
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + _chunk(b"eXIf", GPS) + _chunk(b"IDAT", zlib.compress(b"\0\0\0\0"))
    exif = b"\xff\xe1" + struct.pack(">H", 8 + len(GPS)) + b"Exif\0\0" + GPS
    scan = b"\xff\xda" + struct.pack(">H", 8) + b"\1\1\0\0\x3f\0" + b"\x12\x34" * 20 + b"\xff\xd9"
    broken = {"image/png": [png, b"GIF89a"], "image/jpeg": [b"\xff\xd8" + exif + b"\0" + scan, b"\xff\xd8" + exif + b"\xff\xe0\xff\xff" + scan, b"\xff\xd8 broken"],
              "image/webp": [b"RIFF\x20\0\0\0WEBPEXIF\xff\xff\0\0" + GPS, b"nothing"], "image/gif": [b"GIF89a\1\0\1\0\0\0\0\x21\xfe\x0bGPS"]}
    for mime, files in broken.items():
        for data in files:
            with pytest.raises(UnknownBuild):
                without_metadata(data, mime)
    client, ctx = app_ctx
    cid = client.post("/api/conversations", json={"provider_id": "simulated"}).json()["id"]
    f = client.post("/api/files", data={"conversation_id": cid}, files={"file": ("a.png", png, "image/png")}).json()
    assert "is not sent to a model" in client.get(f"/api/files/{f['id']}/text").json()["note"]
    a = ctx.chat._read_attachments([f], vision=True, max_chars=1000)[0]
    assert not a.image and "could not be removed" in a.note


def test_a_gif_and_unknown_parts_of_a_picture_keep_nothing_about_it() -> None:
    frame = b"\x2c" + bytes(8) + b"\x80" + bytes(6) + b"\x02\x02\x44\x01\x00"
    again = b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"
    shown = b"GIF89a\1\0\1\0\x80\0\0" + bytes(6)
    data = shown + again + b"\x21\xfe\x04home\x00" + b"\x21\xff\x0bXMP DataXMP\x04home\x00" + b"\x21\xf9\x04\0\0\0\0\0" + frame + b";" + b"home"
    assert without_metadata(data, "image/gif") == shown + again + b"\x21\xf9\x04\0\0\0\0\0" + frame + b";"
    png = made.png(b"home")
    marked = png[:33] + _chunk(b"meTa", b"home") + png[33:]
    assert b"home" in marked and b"home" not in without_metadata(marked, "image/png")


# -- who may see and do what ------------------------------------------------------------------------------------------
def test_work_of_a_disabled_account_ends(app_ctx: Any) -> None:
    client, ctx = app_ctx
    uid = ctx.db.scalar("SELECT id FROM users WHERE username = 'alice'")
    w = next(x for x in client.get("/api/workflows").json() if x["builtin"])["id"]
    pid = client.post("/api/projects", json={"name": "p"}).json()["id"]
    ctx.db.execute("INSERT INTO workflow_runs(id, workflow_id, owner_id, project_id, status, input_json, created_at, updated_at) VALUES ('r', ?, ?, ?, 'paused', '{}', 1, 1)", (w, uid, pid))
    ctx.db.execute("INSERT INTO evaluations(id, owner_id, kind, title, evidence, status, created_at) VALUES ('e', ?, 'answers', 'x', 'external', 'running', 1)", (uid,))
    g = ctx.generations.create("m", uid)
    assert client.portal.call(ctx.end_work_of_disabled) == 0 and not g.cancel.is_set()
    ctx.auth.set_disabled("alice", True, force=True)  # the only administrator, on purpose
    ctx.db.execute("UPDATE workflow_runs SET status = 'running' WHERE id = 'r'")
    assert client.portal.call(ctx.end_work_of_disabled) == 3
    assert g.cancel.is_set() and ctx.db.scalar("SELECT cancel_requested FROM workflow_runs WHERE id = 'r'") == 1
    assert ctx.db.scalar("SELECT status FROM evaluations WHERE id = 'e'") == "cancelled"
    g.done = True
    assert client.portal.call(ctx.end_work_of_disabled) == 0


async def test_the_server_looks_for_work_of_disabled_accounts_by_itself(ctx: Any) -> None:
    await ctx.startup()
    assert ctx._watch is not None and not ctx._watch.done()
    await ctx.shutdown()
    with pytest.raises(asyncio.CancelledError):
        await ctx._watch


def test_a_user_who_does_not_administer_sees_no_address_key_or_budget(app_ctx: Any) -> None:
    client, ctx = app_ctx
    body = {"id": "out", "kind": "openai_compatible", "display_name": "Out", "locality": "cloud", "base_url": "https://models.example.invalid/v1",
            "approved_classifications": ["public"], "config": {"api_key_ref": "env:AIRAG_KEY_OUT", "default_model": "m", "may_cost": True, "daily_budget_usd": 3.5}}
    assert client.put("/api/providers/out", json=body).status_code == 200
    here = {**body, "id": "here", "locality": "private_remote", "base_url": "http://10.1.2.3:8080/v1", "config": {"default_model": "m"}}
    assert client.put("/api/providers/here", json=here).status_code == 200
    q = {"provider_id": "out", "classification": "public"}
    mine = client.get("/api/providers").text + client.get("/api/routing", params=q).text
    assert all(w in mine for w in ("AIRAG_KEY_OUT", "3.5", "10.1.2.3"))
    ctx.auth.create_user("bob", TEST_PASSWORD)
    login(client, "bob")
    listed, routing = client.get("/api/providers"), client.get("/api/routing", params=q)
    for w in ("AIRAG_KEY_OUT", "daily_budget", "3.5", "10.1.2.3", "/v1", "usage_today", "used_today", "costs_today"):
        assert w not in listed.text + routing.text, w
    out = next(p for p in listed.json() if p["id"] == "out")
    assert (out["base_url"], out["cost_rule"], out["config"]["default_model"]) == ("https://models.example.invalid", "may_cost", "m")
    assert out["status"]["state"] and next(p for p in routing.json()["providers"] if p["provider_id"] == "out")["cost_rule"] == "may_cost"


@pytest.mark.parametrize("url", ["https://a.example.invalid/v1?key=x", "https://a.example.invalid/v1#x", "https://a.example.invalid/v1?"])
def test_an_address_with_a_question_mark_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match="api_key_ref"):
        validate_base_url(url, "cloud")


def test_a_wrong_type_is_an_answer_and_not_a_failure(app_ctx: Any) -> None:
    client, _ = app_ctx
    pid = client.post("/api/projects", json={"name": "p"}).json()["id"]
    cid = client.post("/api/conversations", json={"provider_id": "simulated"}).json()["id"]
    w = next(x for x in client.get("/api/workflows").json() if x["builtin"])
    for settings in ({"index_excludes": 5}, {"test_command": 5}, {"test_command": [1]}):
        assert client.patch(f"/api/projects/{pid}", json={"settings": settings}).status_code == 400, settings
    assert client.patch(f"/api/conversations/{cid}", json={"settings": {"fallbacks": 5}}).status_code == 400
    assert client.get(f"/api/projects/{pid}/documents", params={"offset": 10**30}).status_code == 422
    for budget in ({"max_model_requests": "x"}, {"max_model_requests": [1]}, {"max_runtime_s": True}):
        assert client.post("/api/workflow-runs/check", json={"workflow_id": w["id"], "text": "x", "budget": budget}).status_code == 400, budget
    d = w["definition"]
    r = client.post("/api/workflows", content=json.dumps({"name": "a", "definition": {"stages": d["stages"], "budget": {"max_model_requests": -7}}}).replace("-7", "1e999"),
                    headers={"content-type": "application/json"})
    assert r.status_code == 200 and r.json()["definition"]["budget"]["max_model_requests"] == 200
    for stages in ([5], [{"type": "synthesize"}], [{"type": "independent", "reviewers": 5}], [{**d["stages"][0]}, {"type": "cross_review", "rounds": "x"}]):
        assert client.post("/api/workflows", json={"name": "a", "definition": {"stages": stages}}).status_code == 400, stages
