"""Patch proposal / approval / drift detection / revert / crash recovery."""

from __future__ import annotations

from airag.workspace.patches import apply_hunks, extract_edits, parse_unified_diff, unified_diff


def _pid(client) -> str:
    pid = client.post("/api/projects", json={"name": "p"}).json()["id"]
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.py", "content": "x = 1\ny = 2\n"})
    return pid


def test_diff_roundtrip() -> None:
    old, new = "a\nb\nc\n", "a\nB\nc\nd\n"
    d = unified_diff("f.txt", old, new)
    parsed = parse_unified_diff(d)
    assert parsed[0]["new"] == "f.txt"
    assert apply_hunks(old, parsed[0]["hunks"]) == new


def test_extract_edits_formats() -> None:
    text = ("Here you go\n<<<FILE src/x.py\nprint(1)\nFILE>>>\n<<<DELETE old.txt>>>\n"
            "```diff\n--- a/a.py\n+++ b/a.py\n@@ -1,2 +1,2 @@\n-x = 1\n+x = 10\n y = 2\n```\n")
    edits, diffs = extract_edits(text)
    assert edits["src/x.py"] == "print(1)\n"
    assert edits["old.txt"] is None
    assert diffs and diffs[0]["new"] == "a.py"


def test_patch_is_not_applied_until_approved(client) -> None:
    pid = _pid(client)
    p = client.post(f"/api/projects/{pid}/patches", json={"edits": {"a.py": "x = 99\ny = 2\n"}}).json()
    assert p["status"] == "proposed"
    assert "-x = 1" in p["diff_text"] and "+x = 99" in p["diff_text"]
    assert client.get(f"/api/projects/{pid}/files/content", params={"path": "a.py"}).json()["content"] == "x = 1\ny = 2\n"
    r = client.post(f"/api/projects/{pid}/patches/{p['id']}/decision", json={"approve": False})
    assert r.json()["status"] == "rejected"
    assert client.post(f"/api/projects/{pid}/patches/{p['id']}/decision", json={"approve": True}).status_code == 409


def test_stale_patch_refused(client) -> None:
    pid = _pid(client)
    p = client.post(f"/api/projects/{pid}/patches", json={"edits": {"a.py": "x = 99\ny = 2\n"}}).json()
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.py", "content": "changed meanwhile\n"})
    assert client.get(f"/api/projects/{pid}/patches/{p['id']}").json()["stale_files"] == ["a.py"]
    r = client.post(f"/api/projects/{pid}/patches/{p['id']}/decision", json={"approve": True})
    assert r.status_code == 409
    assert client.get(f"/api/projects/{pid}/files/content", params={"path": "a.py"}).json()["content"] == "changed meanwhile\n"


def test_apply_and_revert_multi_file(client) -> None:
    pid = _pid(client)
    p = client.post(f"/api/projects/{pid}/patches", json={"edits": {"a.py": "x = 3\n", "new/b.py": "b = 1\n"}}).json()
    assert client.post(f"/api/projects/{pid}/patches/{p['id']}/decision", json={"approve": True}).json()["status"] == "applied"
    assert client.get(f"/api/projects/{pid}/files/content", params={"path": "new/b.py"}).status_code == 200
    assert client.post(f"/api/projects/{pid}/patches/{p['id']}/revert").json()["status"] == "reverted"
    assert client.get(f"/api/projects/{pid}/files/content", params={"path": "new/b.py"}).status_code == 404
    assert client.get(f"/api/projects/{pid}/files/content", params={"path": "a.py"}).json()["content"] == "x = 1\ny = 2\n"


def test_revert_refused_after_manual_edit(client) -> None:
    pid = _pid(client)
    p = client.post(f"/api/projects/{pid}/patches", json={"edits": {"a.py": "x = 3\n"}}).json()
    client.post(f"/api/projects/{pid}/patches/{p['id']}/decision", json={"approve": True})
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.py", "content": "manual\n"})
    assert client.post(f"/api/projects/{pid}/patches/{p['id']}/revert").status_code == 409


def test_patch_paths_validated(client) -> None:
    pid = _pid(client)
    for bad in ("../x", ".git/config", "/etc/passwd"):
        r = client.post(f"/api/projects/{pid}/patches", json={"edits": {bad: "x"}})
        assert r.status_code == 400, bad


def test_patch_from_assistant_message(app_ctx) -> None:
    client, ctx = app_ctx
    pid = _pid(client)
    c = client.post("/api/conversations", json={"title": "c", "project_id": pid, "mode": "code"}).json()
    from airag.db import new_id, now

    mid = new_id("m_")
    ctx.db.execute("INSERT INTO messages(id, conversation_id, role, content, status, provider_id, model, created_at,"
                   " updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                   (mid, c["id"], "assistant", "<<<FILE a.py\nx = 5\nFILE>>>", "complete", "simulated", "sim-echo",
                    now(), now()))
    r = client.post(f"/api/projects/{pid}/patches/from-message/{mid}")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "proposed"
    assert r.json()["origin"].startswith("model:")
    # Proposal only; workspace unchanged.
    assert client.get(f"/api/projects/{pid}/files/content", params={"path": "a.py"}).json()["content"] == "x = 1\ny = 2\n"


def test_crash_during_apply_is_rolled_back_on_startup(app_ctx) -> None:
    client, ctx = app_ctx
    pid = _pid(client)
    p = client.post(f"/api/projects/{pid}/patches", json={"edits": {"a.py": "x = 3\n", "c.py": "c\n"}}).json()
    # Simulate a crash after backups were written and one file was changed.
    import json

    bdir = ctx.settings.patch_backups_dir / p["id"]
    bdir.mkdir(parents=True)
    (bdir / "0.orig").write_bytes(b"x = 1\ny = 2\n")
    (bdir / "manifest.json").write_text(json.dumps([{"i": 0, "path": "a.py", "op": "modify"}]))
    ctx.workspace.write(pid, "a.py", "x = 3\n")
    ctx.db.execute("UPDATE patches SET status='applying' WHERE id=?", (p["id"],))
    assert ctx.patches.recover_on_startup() == 1
    got = client.get(f"/api/projects/{pid}/patches/{p['id']}").json()
    assert got["status"] == "failed" and "rolled back" in got["error"]
    assert client.get(f"/api/projects/{pid}/files/content", params={"path": "a.py"}).json()["content"] == "x = 1\ny = 2\n"


def test_concurrent_approval_applies_once(app_ctx) -> None:
    import threading

    client, ctx = app_ctx
    pid = _pid(client)
    p = client.post(f"/api/projects/{pid}/patches", json={"edits": {"a.py": "x = 3\n"}}).json()
    user_id = ctx.db.scalar("SELECT id FROM users WHERE username='alice'")
    results = []

    def go() -> None:
        try:
            results.append(ctx.patches.apply(pid, p["id"], user_id)["status"])
        except Exception as exc:
            results.append(type(exc).__name__)

    ts = [threading.Thread(target=go) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert results.count("applied") == 1
