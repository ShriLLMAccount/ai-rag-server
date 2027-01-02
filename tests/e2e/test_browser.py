"""Browser end-to-end test: drives the real UI in headless Chromium against a live server.

Uses Node.js Playwright (``require('playwright')``). Install the pinned version with ``npm ci`` in this
directory, then ``npx playwright install chromium``. The test is skipped when Node.js or Playwright is not
available. Only simulated and scripted providers are used: no inference happens here.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.core.context import build_context
from airag.core.files import FileStore
from airag.ops.backup import create_backup, restore_backup
from airag.providers.base import ChatRequest, ErrorCode, ProviderConfig, ProviderError
from conftest import ROOT, TEST_PASSWORD, make_settings
from fixtures.agent_harness import CALC, FIX, PLAN, WRONG, Harness
from fixtures.model_server import make_model_server
from fixtures.scripted_provider import install
from fixtures.servers import LiveServer
from integration.test_rc6_flow import (
    HALF,
    KEEP,
    KIND_CHANGE,
    KIND_TESTS,
    KINDS,
    MUST_FAIL,
    REST,
    RIGHT,
    TESTS,
    change,
)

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


def _walk(ctx: Any, script: Path, shots: Path, **env: str) -> str:
    shots.mkdir()
    env = {**os.environ, "AIRAG_E2E_USER": "admin", "AIRAG_E2E_PASSWORD": TEST_PASSWORD, "OUT": str(shots), **env}
    with LiveServer(create_app(ctx, background=True)) as srv:
        env["BASE"] = srv.url
        r = subprocess.run(["node", str(script)], env=env, capture_output=True, text=True, timeout=300, check=False)
    ctx.db.close()
    print(r.stdout)
    assert r.returncode == 0, f"browser walkthrough failed:\n{r.stdout}\n{r.stderr}\nscreenshots: {shots}"
    assert "FAIL" not in r.stdout
    return r.stdout


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_ui_walkthrough(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    _walk(ctx, SCRIPT, tmp_path / "screenshots")


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_admin_walkthrough(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    user = ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES ('p_1', ?, 'demo', 1, 1)", (user.id,))
    ctx.workspace.ensure("p_1")  # without it a backup is incomplete, and is called so: see the next test
    ctx.db.execute("INSERT INTO executions(id, project_id, command_json, status, origin, limits_json, created_at)"
                   " VALUES ('x_1', 'p_1', '{}', 'pending_approval', 'model', '{}', 1)")
    _walk(ctx, SCRIPT.with_name("admin_walk.cjs"), tmp_path / "screenshots")


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_what_is_seen_after_a_restore_on_another_machine(tmp_path: Path) -> None:
    """RC10D.2B: an upload that the disk has damaged, and a reconciliation that is owed."""
    first = build_context(make_settings(tmp_path / "first"))
    user = first.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    saved = FileStore(first.db, first.settings.uploads_dir, 1000).save(user.id, io.BytesIO(b"The valve opens at 23 bar."), "valve.txt", project_id=None, conversation_id=None, classification="private", kind="attachment")
    archive = create_backup(first.settings, tmp_path / "b.tar.gz")
    first.db.close()
    second = make_settings(tmp_path / "second")
    assert restore_backup(archive, second.data_dir)["sign_in_waits"]
    checked = create_backup(second)
    st = checked.stat()
    checked.write_bytes(checked.read_bytes()[:-1] + b"x")  # other content, and the same size and time as when it was checked
    os.utime(checked, ns=(st.st_atime_ns, st.st_mtime_ns))
    upload = next(second.uploads_dir.glob(f"{saved['id']}*"))
    upload.write_bytes(upload.read_bytes().replace(b"23", b"32"))
    restored = build_context(second)
    restored.auth.confirm(["admin"])  # before that nobody can sign in: see session_walk.cjs
    _walk(restored, SCRIPT.with_name("recovery_walk.cjs"), tmp_path / "screenshots")


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_conversation_walkthrough(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    user = ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    ctx.providers.upsert(ProviderConfig(id="slow", kind="simulated", display_name="slow", locality="local", approved_classifications=["public", "private"],
                                        config={"token_delay_ms": 120}))
    ctx.providers.upsert(ProviderConfig(id="blind", kind="openai_compatible", display_name="blind", locality="local", base_url="http://127.0.0.1:9/v1",
                                        approved_classifications=["public", "private"], config={"model": "text-only", "vision": False}))
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES ('p_1', ?, 'Kiln', 1, 1)", (user.id,))
    ctx.agent.memory.add("p_1", "convention", "Temperatures are in Celsius.", "user")
    ctx.db.execute("INSERT INTO conversations(id, owner_id, title, provider_id, created_at, updated_at) VALUES ('c_slow', ?, 'slow', 'slow', 1, 1)", (user.id,))
    _walk(ctx, SCRIPT.with_name("chat_walk.cjs"), tmp_path / "screenshots", SLOW="c_slow", WITH_PROJECT="p_1")


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_workspace_walkthrough(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    user = ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES ('p_1', ?, 'Shop', 'public', 1, 1)", (user.id,))
    ctx.workspace.write("p_1", "prices.py", "# price rules\ndef discounted(price, percent):\n    return price - percent\n\n\n")
    ctx.workspace.write("p_1", "notes.md", "# Notes\n\nNothing yet.\n")
    ctx.patches.propose("p_1", {"extra.py": "EXTRA = 1\n", "notes.md": "changed\n"}, title="Two changes", created_by=user.id)
    _walk(ctx, SCRIPT.with_name("code_walk.cjs"), tmp_path / "screenshots", PROJECT="p_1")


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_what_the_page_says_when_the_storage_refuses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulated: statements and moves that contain what the walk has written into a file end like on a full disk."""
    from airag.db import Database
    from airag.workspace import safefs

    ctx = build_context(make_settings(tmp_path))
    user = ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES ('p_1', ?, 'Shop', 'public', 1, 1)", (user.id,))
    ctx.db.execute("INSERT INTO conversations(id, owner_id, title, provider_id, created_at, updated_at) VALUES ('c_1', ?, 'one', 'simulated', 1, 1)", (user.id,))
    for name in "ab":
        ctx.workspace.write("p_1", f"{name}.py", f"{name} = 1\n")
    ctx.patches.propose("p_1", {"a.py": "a = 2\n", "b.py": "b = 2\n"}, title="Two changes", created_by=user.id)
    fault, execute, put, moved = tmp_path / "fault", Database.execute, safefs.put, []

    def refused() -> str:
        return fault.read_text() if fault.exists() else ""

    def full_db(self: Any, sql: str, *a: Any, **k: Any) -> Any:
        if (what := refused()) and what in sql:
            exc = sqlite3.OperationalError("database or disk is full")
            exc.sqlite_errorcode = sqlite3.SQLITE_FULL  # type: ignore[misc]
            raise exc
        return execute(self, sql, *a, **k)

    def full_disk(*a: Any, **k: Any) -> None:
        if refused() == "put":
            moved.append(1)
            if len(moved) > 1:  # the first file is exchanged, and then nothing more, also not back
                raise OSError(28, "No space left on device")
        put(*a, **k)

    monkeypatch.setattr(Database, "execute", full_db)
    monkeypatch.setattr(safefs, "put", full_disk)
    _walk(ctx, SCRIPT.with_name("storage_walk.cjs"), tmp_path / "screenshots", PROJECT="p_1", FAULT=str(fault))


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_what_the_review_found_in_the_page(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    user = ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    ctx.providers.upsert(ProviderConfig(id="slow", kind="simulated", display_name="slow", locality="local", approved_classifications=["public", "private"],
                                        config={"token_delay_ms": 60}))
    for c in ("c_a", "c_b"):
        ctx.db.execute("INSERT INTO conversations(id, owner_id, title, provider_id, created_at, updated_at) VALUES (?, ?, ?, 'slow', 1, 1)", (c, user.id, f"conv {c}"))
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES ('p_1', ?, 'Shop', 'public', 1, 1)", (user.id,))
    for path, text in {"mine.py": "hours = 'of work'\n", "dos.bat": "@echo off\r\nset A=1\r\nset B=2\r\n", "open.py": "saved = 1\n", "sub.py": "x\n"}.items():
        ctx.workspace.write("p_1", path, text)
    ctx.git.init("p_1")
    ctx.git.commit("p_1", "one")
    _walk(ctx, SCRIPT.with_name("review_walk.cjs"), tmp_path / "screenshots", PROJECT="p_1")


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_the_page_with_the_keyboard_in_low_windows_and_without_a_connection(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    user = ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    ctx.providers.upsert(ProviderConfig(id="slow", kind="simulated", display_name="slow", locality="local", approved_classifications=["public", "private"],
                                        config={"token_delay_ms": 60}))
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES ('p_1', ?, 'Shop', 'public', 1, 1)", (user.id,))
    for path in ("src/app.py", "src/lib/util.py", "README.md"):
        ctx.workspace.write("p_1", path, "x = 1\n")
    paragraph = "The quay is open from six to ten. " * 12
    texts = {"c_a": 6, "c_b": 1, "c_long": 8}
    for c in (*texts, "c_quotes"):
        ctx.db.execute("INSERT INTO conversations(id, owner_id, title, provider_id, created_at, updated_at) VALUES (?, ?, ?, 'slow', 1, 1)", (c, user.id, f"conv {c}"))
        for i in range(texts.get(c, 0)):
            for role in ("user", "assistant"):
                ctx.db.execute("INSERT INTO messages(id, conversation_id, role, content, status, created_at, updated_at) VALUES (?,?,?,?,'complete',?,1)", (f"{c}{i}{role}", c, role, paragraph, 2 + 2 * i + (role == "assistant")))
    ctx.db.execute("INSERT INTO messages(id, conversation_id, role, content, status, created_at, updated_at) VALUES ('q', 'c_quotes', 'user', ?, 'complete', 2, 2)", (">" * 3000 + " deep",))
    _walk(ctx, SCRIPT.with_name("usability_walk.cjs"), tmp_path / "screenshots", PROJECT="p_1")


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_what_the_last_look_at_the_corrections_found(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    user = ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    ctx.providers.upsert(ProviderConfig(id="slow", kind="simulated", display_name="slow", locality="local", approved_classifications=["public", "private"],
                                        config={"token_delay_ms": 60}))
    for c in ("c_a", "c_b", "c_c", "c_d", "c_e", "c_f", "c_g", "c_h", "c_i", "c_j", "c_k", "c_l", "c_m", "c_n"):
        ctx.db.execute("INSERT INTO conversations(id, owner_id, title, provider_id, created_at, updated_at) VALUES (?, ?, ?, 'slow', 1, 1)", (c, user.id, f"conv {c}"))
    for i, role in enumerate(("user", "assistant")):
        ctx.db.execute("INSERT INTO messages(id, conversation_id, role, content, status, created_at, updated_at) VALUES (?,'c_a',?,'earlier text','complete',?,1)", (f"m_{role}", role, 2 + i))
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES ('p_1', ?, 'Shop', 'public', 1, 1)", (user.id,))
    for i, command in enumerate(("rm -rf build", "python publish.py", "python publish.py")):
        ctx.db.execute("INSERT INTO executions(id, project_id, command_json, status, origin, limits_json, created_at) VALUES (?, 'p_1', ?, 'pending_approval', 'model', '{}', ?)",
                       (f"x_{i}", json.dumps({"display": command}), 10 - i))
    ctx.git.init("p_1")
    ctx.workspace.write("p_1", "cr.txt", b"progress 1\rprogress 2\rdone\nnext line\n")
    ctx.workspace.write("p_1", "a.py", "a\n")
    Path(os.fsdecode(os.fsencode(ctx.workspace.root("p_1")) + b"/caf\xe9.txt")).write_text("x")  # as an old archive would leave it
    prepare = ctx.chat._prepare

    async def slowly(conv: Any, content: str, *a: Any, **k: Any) -> Any:
        if "slowly" in content:
            await asyncio.sleep(3)
        return await prepare(conv, content, *a, **k)

    ctx.chat._prepare = slowly  # type: ignore[method-assign]
    _walk(ctx, SCRIPT.with_name("late_walk.cjs"), tmp_path / "screenshots", PROJECT="p_1")


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_first_steps_walkthrough(tmp_path: Path) -> None:
    """A new installation and the demonstration. The tests of the sample project run in the stand-in for the sandbox."""
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    Harness(ctx)
    _walk(ctx, SCRIPT.with_name("start_walk.cjs"), tmp_path / "screenshots")


DOCS = {
    "boats.md": "# Boats\n\nThe Skerry 14 weighs 84 kg and takes five people.\n\nThe Skerry 11 weighs 58 kg.\n",
    "hours.md": "# Workshop hours\n\nThe workshop opens at 08:30 and closes at 17:00.\n",
    "reports-a.md": "# Server\n\nReports are kept for 30 days on the server.\n",
    "reports-b.md": "# Retention\n\nReports are kept for 90 days on the server.\n",
}


def _scripted_model(req: ChatRequest) -> str:
    """Answers by question; a strict request is recognised by the JSON it asks for."""
    text = str(req.messages[-1]["content"])
    question = text.split("Question: ")[-1]
    source = {m[1]: m[0] for m in re.findall(r'<source number="(\d+)" from="([\w-]+\.md)', text)}
    if "fail now" in question:
        raise ProviderError(ErrorCode.UNAVAILABLE, "scripted outage", retryable=False)
    if "Compare" in question:  # citations written in every form that must not shift the result of the next one
        n = source["boats.md"]
        return (f"🚤 The Skerry 14 weighs 99 kg[{n}]. Set `row[{n}]` or row[{n}] = 5. The Skerry 14 weighs 84 kg [ {n} ]."
                f"\n\n- The **Skerry 14 weighs 77 kg [source {n}]**.\n- The Skerry 11 weighs 58 kg [{n}].")
    if "Skerry 14" in question:
        return json.dumps({"evidence": [{"source": int(source["boats.md"]), "quote": "The Skerry 14 weighs 84 kg"}],
                           "answer": "The Skerry 14 weighs 84 kg. It was designed by Ada Kestrel in 1987."})
    if "reports" in question:
        return json.dumps({"evidence": [], "answer": "Reports are kept for 30 days on the server."})
    if "workshop" in question:
        return f"The workshop opens at 08:30 [{source['hours.md']}]. Workshops are often noisy. It closes at 19:45 [9]."
    return "Hello. " * 40


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_grounding_walkthrough(tmp_path: Path) -> None:
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    install(ctx, "llm", [_scripted_model], first_token_delay_s=0.8)
    client = TestClient(create_app(ctx, background=False))
    csrf = client.post("/api/auth/login", json={"username": "admin", "password": TEST_PASSWORD}).json()["csrf_token"]
    client.headers["X-CSRF-Token"] = csrf
    pid = client.post("/api/projects", json={"name": "Boathouse"}).json()["id"]
    for path, text in DOCS.items():
        client.put(f"/api/projects/{pid}/files/content", json={"path": path, "content": text}).raise_for_status()
    client.post(f"/api/projects/{pid}/index").raise_for_status()
    ctx.db.execute("UPDATE documents SET chunk_format = ''")  # as after an upgrade
    cid = client.post("/api/conversations", json={"project_id": pid, "provider_id": "llm"}).json()["id"]
    _walk(ctx, SCRIPT.with_name("grounding_walk.cjs"), tmp_path / "screenshots", CONVERSATION=cid)


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_agent_walkthrough(tmp_path: Path) -> None:
    """The model answers from a script. The project's tests run directly on this machine, in a temporary directory."""
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    h = Harness(ctx)
    h.model(PLAN, WRONG, FIX.replace("return price - percent", "return price * percent"),
            PLAN.replace("discounted subtracts the number instead of a percentage", "the second plan"), first_token_delay_s=0.5)
    h.project()
    _walk(ctx, SCRIPT.with_name("agent_walk.cjs"), tmp_path / "screenshots")


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_agent_edges_walkthrough(tmp_path: Path) -> None:
    """Findings of the engineering review of RC5 in the interface (docs/rc5/ENGINEERING_REVIEW.md)."""
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    h = Harness(ctx)
    h.model(ProviderError(ErrorCode.BAD_REQUEST, "scripted outage", retryable=False))
    h.model(PLAN, FIX.replace("price * percent / 100", "price * percent / 100  # \u202e", 1), name="other")
    slow = CALC["tests/test_prices.py"].replace("def test_total", "def test_slow():\n    import time\n\n    time.sleep(6)\n\n\ndef test_total", 1)
    h.project({**CALC, "tests/test_prices.py": slow})
    _walk(ctx, SCRIPT.with_name("agent_edges_walk.cjs"), tmp_path / "screenshots")


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_requirements_walkthrough(tmp_path: Path) -> None:
    """The points of a task, tests from the task, evidence and the result (docs/rc6/)."""
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    h = Harness(ctx)
    tests = TESTS.replace("== 180\n", "== 180\n    assert discounted(300, 10) == 270\n")
    total = "SUMMARY: s\n<<<EDIT calc/prices.py\n<<<<<<< SEARCH\n    return sum(prices)\n=======\n    return round(sum(prices), 2)\n>>>>>>> REPLACE\nEDIT>>>\n"
    h.model(tests, HALF, MUST_FAIL, REST, total, first_token_delay_s=0.3)
    h.project()
    h.model(KIND_TESTS, KEEP, KIND_CHANGE, name="second")
    ctx.db.execute("UPDATE projects SET name='objects' WHERE id=?", (h.project(KINDS)["id"],))
    # The change is right, and two tests from the task are not.
    wrong = TESTS.replace("== 180\n", "== 181\n").replace("(10, 101)", "(10, 100)")
    bend = change("    if percent >= 100:\n", "    if percent > 100:\n")
    h.model(wrong, RIGHT, "Q1 | ten percent of 200 are 20 | 180\nQ2 | 100 is not above 100 | no error", bend, name="third")
    ctx.db.execute("UPDATE projects SET name='doubts' WHERE id=?", (h.project()["id"],))
    _walk(ctx, SCRIPT.with_name("requirements_walk.cjs"), tmp_path / "screenshots")


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_provider_walkthrough(tmp_path: Path) -> None:
    """Set up, test, use, lose and change providers in the interface. The model server gives prepared answers."""
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    with LiveServer(make_model_server()) as models:
        common = {"approved_classifications": ["public", "private"]}
        # As in a private network: declared to be another computer, although the test runs on one.
        ctx.providers.upsert(ProviderConfig(id="box", kind="openai_compatible", display_name="Attic box", locality="private_remote",
                                            base_url=f"{models.url}/v1", config={"default_model": "small-chat", "max_retries": 0}, **common))
        ctx.providers.upsert(ProviderConfig(id="notebook", kind="batch_export", display_name="Notebook by hand", locality="cloud",
                                            config={"models": ["some-larger-model"]}, **common))
        _walk(ctx, SCRIPT.with_name("provider_walk.cjs"), tmp_path / "screenshots", MODEL_SERVER=models.url, PYTHON=sys.executable,
              BATCH_RUNNER=str(SCRIPT.parents[2] / "workers" / "common" / "airag_batch.py"))


def test_documents_walkthrough(tmp_path: Path) -> None:
    from fixtures import office_files as made

    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    files = tmp_path / "files"
    files.mkdir()
    for name, data in {"tides.md": b"# Tide\n\nHigh tide is at noon.\n", "photo.png": made.png(b"x"), "half.pdf": made.pdf(["Words on the first page of this file.", ""]),
                       "plan.docx": made.docx(made.para("Tours", "berschrift1") + made.table([["Boat", "Seats"], ["Heron", "12"]])),
                       "prices.xlsx": made.xlsx({"Prices": [(1, {"A": "Article", "B": "Price", "C": "Since"}), (2, {"A": "Rope", "B": 12.5, "C": (45352, 1)}), (3, {"A": "Anchor", "B": 80})]})}.items():
        (files / name).write_bytes(data)
    _walk(ctx, SCRIPT.with_name("documents_walk.cjs"), tmp_path / "screenshots", FILES=str(files))


def test_reviews_walkthrough(tmp_path: Path) -> None:
    """Scripted providers stand for the models; what they say is fixed here."""
    from airag.providers.base import ErrorCode, ProviderError
    from fixtures.scripted_provider import install
    from integration.test_rc9_reviews import APP, DIVISION, INJECTION, INVENTED, answer

    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    install(ctx, "ann", [answer(DIVISION, INVENTED), answer(verdicts=[{"id": "B1", "verdict": "confirmed", "reason": "name is put into the statement"}]), answer(DIVISION)])
    install(ctx, "bob", [answer(INJECTION), answer(verdicts=[{"id": "A2", "verdict": "disputed", "reason": "there is no such line"}]), answer(INJECTION)])
    install(ctx, "gone", [ProviderError(ErrorCode.UNAVAILABLE, "switched off", retryable=False)])
    install(ctx, "far", [answer()], locality="cloud", approved=["public"])
    _walk(ctx, SCRIPT.with_name("reviews_walk.cjs"), tmp_path / "screenshots", APP=APP)


def test_tasks_walkthrough(tmp_path: Path) -> None:
    """A specification with milestones and the page with everything that works or waits. The model follows a script, its tests really run."""
    from fixtures.agent_harness import CALC, Harness
    from integration.test_rc6_flow import RIGHT, TESTS
    from integration.test_rc9_milestones import SPEC

    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    h = Harness(ctx)
    h.model(TESTS, RIGHT)
    _walk(ctx, SCRIPT.with_name("tasks_walk.cjs"), tmp_path / "screenshots", SPEC=SPEC, FILES=json.dumps(CALC))


def test_evaluation_walkthrough(tmp_path: Path) -> None:
    """What the "models" say is computed from the data sets. The tests of the invented code really run."""
    from airag.evaluation import datasets
    from fixtures.agent_harness import LocalRunner
    from fixtures.scripted_provider import install
    from integration.test_rc9_evaluation import programmer, reader

    known = [c["question"] for c in datasets.built_in()["harbour-development"].cases]
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    install(ctx, "reader", [lambda req: reader(req) if any(q in req.messages[-1]["content"] for q in known) else "The documents do not say this."])
    install(ctx, "guesser", ["The answer is 12,345."])
    install(ctx, "programmer", [programmer({"cod-01", "cod-02", "cod-04"})])
    ctx.executions.backend = LocalRunner(ctx.settings.workspaces_dir)
    _walk(ctx, SCRIPT.with_name("evaluation_walk.cjs"), tmp_path / "screenshots")


def test_routing_walkthrough(tmp_path: Path) -> None:
    """The limits and failures that the page shows are set here; no provider outside is asked."""
    from airag.providers import limits
    from airag.providers.base import ErrorCode, ProviderConfig, ProviderError
    from fixtures.scripted_provider import install

    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    install(ctx, "one", ["hello"])
    install(ctx, "two", ["hello"])
    for pid, rule in (("paid", {"may_cost": True, "daily_request_limit": 5}), ("undecided", {})):
        ctx.providers.upsert(ProviderConfig(id=pid, kind="openai_compatible", display_name=pid.title(), locality="cloud", base_url="https://inference.example.invalid/v1",
                                            approved_classifications=["public"], config={"keyless": True, "models": ["m"], "default_model": "m", **rule}))
    ctx.providers.avail("paid").limits = limits.from_headers({"x-ratelimit-limit-requests": "40", "x-ratelimit-remaining-requests": "39", "x-ratelimit-reset-requests": "5h"})
    for code in (ErrorCode.RATE_LIMITED, ErrorCode.TIMEOUT):
        ctx.providers.record_result("two", False, error=ProviderError(code, "x", provider_id="two", maybe_processed=code == ErrorCode.TIMEOUT), model="m")
    _walk(ctx, SCRIPT.with_name("routing_walk.cjs"), tmp_path / "screenshots")


def test_research_walkthrough(tmp_path: Path) -> None:
    """The wiki is an imitation inside the process; no service outside is asked."""
    import httpx

    from fixtures.scripted_provider import install

    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    install(ctx, "model", ["fastest falcon speed", "The peregrine falcon reaches 389 km/h in a dive [1]. Mira hunts at dawn [2]."])
    found = [{"title": "Peregrine falcon", "timestamp": "2026-11-02T10:00:00Z", "snippet": 'The <span class="searchmatch">peregrine</span> falcon reaches 389 km/h in a dive.'},
             {"title": "Gyrfalcon", "timestamp": "2025-01-05T08:00:00Z", "snippet": "The largest of the falcons."}]
    ctx.research.transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"query": {"search": found}}))
    _walk(ctx, SCRIPT.with_name("research_walk.cjs"), tmp_path / "screenshots")


@pytest.mark.skipif(not _playwright_available(), reason="Node.js Playwright is not available")
def test_sessions_tabs_and_two_people_at_one_device(tmp_path: Path) -> None:
    """RC10D.3A. The administrator works with the command line, in another process, while the server runs."""
    ctx = build_context(make_settings(tmp_path))
    ctx.auth.create_user("admin", TEST_PASSWORD, is_admin=True)
    bob = ctx.auth.create_user("bob", TEST_PASSWORD)
    ctx.auth.create_user("carol", TEST_PASSWORD)
    ctx.db.execute("UPDATE users SET password_hash = 'held$' || password_hash WHERE username = 'carol'")
    ctx.db.execute("INSERT INTO projects(id, owner_id, name, created_at, updated_at) VALUES ('p_b', ?, 'of bob', 1, 1)", (bob.id,))
    ctx.workspace.write("p_b", "a.txt", "one\n")
    ctx.git.init("p_b")
    ctx.git.commit("p_b", "first", author_name="bob", author_email="bob@localhost.invalid")
    _walk(ctx, SCRIPT.with_name("session_walk.cjs"), tmp_path / "screenshots", PROJECT="p_b", PYTHON=sys.executable, DATA=str(ctx.settings.data_dir), PYTHONPATH=os.pathsep.join([str(ROOT / "backend"), os.environ.get("PYTHONPATH", "")]))
