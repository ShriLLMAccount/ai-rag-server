"""Manually carried batch jobs: export -> run in a "notebook" (airag_batch.py + a local inference server) -> import.

EVIDENCE LEVEL: real application (TestClient), real HTTP to a fake OpenAI-compatible inference server, the real
notebook-side script. Not run in a Kaggle or Colab notebook.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from pathlib import Path
from typing import Any

import airag_batch as nb
import pytest

from airag.providers.base import ProviderConfig
from airag.workers import batch
from conftest import TEST_PASSWORD, login
from fixtures.fake_inference import make_fake_inference
from fixtures.servers import LiveServer


def _provider(ctx: Any, approved: list[str], pid: str = "nb") -> None:
    ctx.providers.upsert(ProviderConfig(id=pid, kind="batch_export", display_name="Notebook (manual)",
                                        locality="cloud", approved_classifications=approved,
                                        config={"default_model": "qwen-test", "export_ttl_hours": 1}))


def _export(client: Any, *, provider: str = "nb", classification: str = "public", content: str = "write hello",
            project: str | None = None) -> tuple[str, dict[str, Any]]:
    cid = client.post("/api/conversations", json={"title": "t", "provider_id": provider, "model": "qwen-test",
                                                  "classification": classification,
                                                  **({"project_id": project} if project else {})}).json()["id"]
    r = client.post(f"/api/conversations/{cid}/messages", json={"content": content, "stream": False})
    return cid, r.json() if r.status_code == 200 else {"status_code": r.status_code, **r.json()}


def _job_id(body: dict[str, Any]) -> str:
    m = re.search(r"bj_[0-9a-f]+", body["content"])
    assert m, body["content"]
    return m.group(0)


def _run_notebook(tmp_path: Path, job_text: str, *, tokens: int = 6) -> dict[str, Any]:
    jp = tmp_path / "j.job.json"
    jp.write_text(job_text)
    with LiveServer(make_fake_inference("qwen-test", tokens=tokens)) as inf:
        out = tmp_path / "j.result.json"
        assert nb.main(["--job", str(jp), "--inference-url", inf.url + "/v1", "--out", str(out)]) == 0
    return json.loads(out.read_text())


def test_the_digest_functions_are_identical_on_both_sides() -> None:
    msgs = [{"role": "user", "content": "héllo ✓"}]
    assert nb.canonical({"b": 1, "a": [1, 2]}) == batch.canonical({"b": 1, "a": [1, 2]})
    assert nb.input_digest(msgs, "m", {"t": 0.1}) == batch.input_digest(msgs, "m", {"t": 0.1})
    out, usage = {"text": "x", "finish_reason": "stop"}, {"total_tokens": 3}
    assert nb.result_digest("j", "d", "n", out, usage) == batch.result_digest("j", "d", "n", out, usage)


def test_full_round_trip_replaces_the_message_in_place(app_ctx: Any, tmp_path: Path) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    cid, body = _export(client)
    assert body["status"] == "complete" and "bj_" in body["content"]
    jid = _job_id(body)
    job = client.get(f"/api/batch/jobs/{jid}/file")
    assert job.status_code == 200 and "attachment" in job.headers["content-disposition"]
    parsed = json.loads(job.text)
    assert parsed["format"] == batch.JOB_FORMAT and parsed["input"]["messages"][-1]["content"] == "write hello"
    assert "token" not in job.text.lower().replace("max_tokens", "") and "authorization" not in job.text.lower()
    result_text = json.dumps(_run_notebook(tmp_path, job.text))
    r = client.post(f"/api/batch/jobs/{jid}/result", content=result_text, headers={"Content-Type": "application/json"})
    assert r.status_code == 200, r.text
    msgs = client.get(f"/api/conversations/{cid}").json()["messages"]
    assistant = [m for m in msgs if m["role"] == "assistant"][-1]
    assert assistant["content"].startswith("tok0 tok1") and assistant["status"] == "complete"
    assert assistant["routing"]["imported_batch"]["job_id"] == jid
    assert client.get(f"/api/batch/jobs/{jid}").json()["status"] == "imported"
    actions = {r_["action"] for r_ in ctx.db.query("SELECT action FROM audit_log")}
    assert {"batch_job_downloaded", "batch_result_imported"} <= actions


def test_a_job_can_be_imported_only_once(app_ctx: Any, tmp_path: Path) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    _, body = _export(client)
    jid = _job_id(body)
    result = json.dumps(_run_notebook(tmp_path, client.get(f"/api/batch/jobs/{jid}/file").text))
    h = {"Content-Type": "application/json"}
    assert client.post(f"/api/batch/jobs/{jid}/result", content=result, headers=h).status_code == 200
    again = client.post(f"/api/batch/jobs/{jid}/result", content=result, headers=h)
    assert again.status_code == 409 and "already imported" in again.json()["detail"]
    assert client.get(f"/api/batch/jobs/{jid}/file").status_code == 410      # no longer downloadable either


def test_an_import_does_not_hold_up_other_requests(app_ctx: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The answer is checked against its sources during the import, which must not run on the event loop."""
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    _, body = _export(client)
    jid = _job_id(body)
    result = json.dumps(_run_notebook(tmp_path, client.get(f"/api/batch/jobs/{jid}/file").text))
    original, on_loop = batch.import_result, []

    def watched(*args: Any) -> Any:
        with contextlib.suppress(RuntimeError):
            on_loop.append(asyncio.get_running_loop())
        return original(*args)

    monkeypatch.setattr(batch, "import_result", watched)
    assert client.post(f"/api/batch/jobs/{jid}/result", content=result).status_code == 200
    assert on_loop == []


def test_the_import_cannot_be_raced(app_ctx: Any, tmp_path: Path) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    _, body = _export(client)
    jid = _job_id(body)
    result = _run_notebook(tmp_path, client.get(f"/api/batch/jobs/{jid}/file").text)
    raw = json.dumps(result).encode()
    row = batch.get_job(ctx.db, ctx.db.scalar("SELECT owner_id FROM batch_jobs WHERE id=?", (jid,)), jid)
    # Simulate a concurrent importer that already won between our status check and our update.
    real = batch.validate_result

    def interloper(raw_: bytes, row_: Any) -> dict[str, Any]:
        fields = real(raw_, row_)
        ctx.db.execute("UPDATE batch_jobs SET status = 'imported' WHERE id = ?", (jid,))
        return fields

    batch.validate_result = interloper  # type: ignore[assignment]
    try:
        with pytest.raises(batch.BatchError, match="already imported"):
            batch.import_result(ctx.db, row["owner_id"], jid, raw)
    finally:
        batch.validate_result = real  # type: ignore[assignment]
    assert ctx.db.scalar("SELECT content FROM messages WHERE id = ?", (row["message_id"],)).startswith("Batch job")


@pytest.mark.parametrize("mutate", [
    lambda r: r.update(job_id="bj_" + "0" * 32),                                   # a different job
    lambda r: r.update(nonce="0" * 32),                                            # wrong nonce
    lambda r: r.update(input_digest="sha256:" + "0" * 64),                         # produced for other input
    lambda r: r["output"].update(text="tampered after the fact"),                  # edited output
    lambda r: r.update(result_digest="sha256:" + "1" * 64),
    lambda r: r.update(format="airag-batch-result/9"),
    lambda r: r.update(output={"text": "", "finish_reason": "stop"}),              # (digest also stale -> rejected)
    lambda r: r.pop("output"),
])
def test_corrupted_mismatched_or_forged_results_are_rejected_and_change_nothing(app_ctx: Any, tmp_path: Path,
                                                                               mutate: Any) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    cid, body = _export(client)
    jid = _job_id(body)
    result = _run_notebook(tmp_path, client.get(f"/api/batch/jobs/{jid}/file").text)
    mutate(result)
    r = client.post(f"/api/batch/jobs/{jid}/result", content=json.dumps(result),
                    headers={"Content-Type": "application/json"})
    assert r.status_code in (400, 409), r.text
    assert client.get(f"/api/batch/jobs/{jid}").json()["status"] == "exported"       # still importable with a good file
    assert "Batch job" in ctx.db.scalar("SELECT content FROM messages WHERE id = ?",
                                        (batch.get_job(ctx.db, ctx.db.scalar("SELECT owner_id FROM batch_jobs WHERE id=?",
                                                                             (jid,)), jid)["message_id"],))


def test_oversized_garbage_and_non_json_results_are_refused(app_ctx: Any) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    _, body = _export(client)
    jid = _job_id(body)
    h = {"Content-Type": "application/json"}
    assert client.post(f"/api/batch/jobs/{jid}/result", content=b"x" * (batch.MAX_RESULT_BYTES + 10),
                       headers=h).status_code == 413
    assert client.post(f"/api/batch/jobs/{jid}/result", content=b"not json", headers=h).status_code == 400
    assert client.post(f"/api/batch/jobs/{jid}/result", content=b"[1,2,3]", headers=h).status_code == 400


def test_an_expired_job_is_refused_for_download_and_import(app_ctx: Any, tmp_path: Path) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    _, body = _export(client)
    jid = _job_id(body)
    result = json.dumps(_run_notebook(tmp_path, client.get(f"/api/batch/jobs/{jid}/file").text))
    ctx.db.execute("UPDATE batch_jobs SET expires_at = ? WHERE id = ?", (time.time() - 5, jid))
    assert client.get(f"/api/batch/jobs/{jid}/file").status_code == 410
    r = client.post(f"/api/batch/jobs/{jid}/result", content=result, headers={"Content-Type": "application/json"})
    assert r.status_code == 410
    assert client.get(f"/api/batch/jobs/{jid}").json()["status"] == "expired"


def test_the_notebook_side_refuses_expired_edited_and_foreign_files(app_ctx: Any, tmp_path: Path) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    _, body = _export(client)
    job = json.loads(client.get(f"/api/batch/jobs/{_job_id(body)}/file").text)
    p = tmp_path / "j.json"
    p.write_text(json.dumps(job))
    assert nb.load_job(str(p))["job_id"] == job["job_id"]
    with pytest.raises(nb.BatchJobError, match="expired"):
        nb.load_job(str(p), now=job["expires_at"] + 1)
    job["input"]["messages"][-1]["content"] = "something else entirely"
    p.write_text(json.dumps(job))
    with pytest.raises(nb.BatchJobError, match="digest"):
        nb.load_job(str(p))
    p.write_text(json.dumps({"format": "other/1"}))
    with pytest.raises(nb.BatchJobError, match="not an"):
        nb.load_job(str(p))
    assert nb.main(["--job", str(p), "--out", str(tmp_path / "o.json")]) == 1


def test_jobs_belong_to_their_owner(app_ctx: Any, tmp_path: Path) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    _, body = _export(client)
    jid = _job_id(body)
    ctx.auth.create_user("mallory", "mallory-synthetic-password-1", is_admin=False)
    client.post("/api/auth/logout")
    login(client, "mallory", "mallory-synthetic-password-1")
    assert client.get(f"/api/batch/jobs/{jid}").status_code == 404
    assert client.get(f"/api/batch/jobs/{jid}/file").status_code == 404
    assert client.post(f"/api/batch/jobs/{jid}/result", content=b"{}", headers={"Content-Type": "application/json"}
                       ).status_code == 404
    assert client.get("/api/batch/jobs").json() == []
    login(client, "alice", TEST_PASSWORD)


# --- privacy -------------------------------------------------------------------------------------------------
def test_data_the_provider_is_not_approved_for_is_never_exported(app_ctx: Any) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    cid, body = _export(client, classification="private")
    assert body["status_code"] == 409                                          # routing refused: not approved
    assert ctx.db.scalar("SELECT COUNT(*) FROM batch_jobs", (), 0) == 0


def test_local_only_data_can_never_be_exported_even_if_someone_approves_it(app_ctx: Any) -> None:
    client, ctx = app_ctx
    with pytest.raises(ValueError):
        _provider(ctx, ["public", "local_only"])                               # worker-like locality rejects it
    with pytest.raises(batch.BatchError, match="local_only"):
        batch.create_job(ctx.db, owner_id="u", conversation_id="c", message_id="m", provider_id="nb", model="m",
                         messages=[{"role": "user", "content": "x"}], params={}, classification="local_only",
                         ttl_hours=1)


def test_retrieved_private_context_raises_the_classification_and_blocks_a_public_only_export(app_ctx: Any) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    pid = client.post("/api/projects", json={"name": "p", "classification": "private"}).json()["id"]
    cid = client.post("/api/conversations", json={"title": "t", "project_id": pid, "provider_id": "nb",
                                                  "model": "qwen-test"}).json()["id"]
    r = client.post(f"/api/conversations/{cid}/messages", json={"content": "hello", "stream": False})
    assert r.status_code == 409
    assert ctx.db.scalar("SELECT COUNT(*) FROM batch_jobs", (), 0) == 0


def test_the_exported_job_contains_the_context_the_chat_pipeline_assembled(app_ctx: Any) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public", "private"])
    pid = client.post("/api/projects", json={"name": "p", "classification": "public"}).json()["id"]
    client.put(f"/api/projects/{pid}/files/content", json={"path": "n.md", "content": "The zebra-falcon is blue."})
    client.post(f"/api/projects/{pid}/index")
    cid = client.post("/api/conversations", json={"title": "t", "project_id": pid, "provider_id": "nb",
                                                  "model": "qwen-test", "classification": "public"}).json()["id"]
    body = client.post(f"/api/conversations/{cid}/messages", json={"content": "zebra-falcon?", "stream": False}).json()
    job = json.loads(client.get(f"/api/batch/jobs/{_job_id(body)}/file").text)
    # Since 0.1.0rc4 the sources stand in front of the question instead of in the system message (measured to work
    # better with small models, and document text no longer has the system message's authority).
    system, user = (job["input"]["messages"][i]["content"] for i in (0, -1))
    assert "zebra-falcon is blue" in user and "UNTRUSTED" in user and "zebra-falcon" not in system
    assert job["classification"] == "public"


def test_a_malicious_result_is_stored_as_text_only(app_ctx: Any, tmp_path: Path) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    cid, body = _export(client)
    jid = _job_id(body)
    result = _run_notebook(tmp_path, client.get(f"/api/batch/jobs/{jid}/file").text)
    evil = "<script>alert(1)</script>\x00\x07 rm -rf / ```bash\nrm -rf /\n```"
    result["output"]["text"] = evil
    result["result_digest"] = nb.result_digest(jid, result["input_digest"], result["nonce"], result["output"],
                                               result["usage"])
    result["usage"] = {"total_tokens": 10**30, "prompt_tokens": "NaN"}
    result["result_digest"] = nb.result_digest(jid, result["input_digest"], result["nonce"], result["output"],
                                               result["usage"])
    r = client.post(f"/api/batch/jobs/{jid}/result", content=json.dumps(result),
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 200
    stored = ctx.db.scalar("SELECT content FROM messages WHERE id = (SELECT message_id FROM batch_jobs WHERE id=?)",
                           (jid,))
    assert "\x00" not in stored and "\x07" not in stored and stored.startswith("<script>")  # control chars stripped
    assert ctx.db.scalar("SELECT COUNT(*) FROM executions", (), 0) == 0                    # nothing was run or queued
    assert json.loads(ctx.db.scalar("SELECT usage_json FROM messages WHERE id = (SELECT message_id FROM batch_jobs"
                                    " WHERE id=?)", (jid,)))["total_tokens"] <= 10**12


def test_an_imported_strict_answer_gets_the_same_check_as_a_direct_one(app_ctx: Any) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    pid = client.post("/api/projects", json={"name": "p", "classification": "public",
                                             "settings": {"default_grounding": "strict"}}).json()["id"]
    client.put(f"/api/projects/{pid}/files/content", json={"path": "a.md", "content": "The mast is 9 metres high.\n"})
    client.post(f"/api/projects/{pid}/index")
    cid, body = _export(client, content="How high is the mast?", project=pid)
    assert body["grounding_report"]["outcome"] == "pending"
    jid = _job_id(body)
    job = json.loads(client.get(f"/api/batch/jobs/{jid}/file").text)
    out = {"text": json.dumps({"evidence": [], "answer": "The mast is 9 metres high. It was built in 1987."}),
           "finish_reason": "stop"}
    result = {"format": batch.RESULT_FORMAT, "job_id": jid, "input_digest": job["input_digest"], "nonce": job["result_nonce"],
              "output": out, "usage": {}, "worker": {}}
    result["result_digest"] = batch.result_digest(jid, job["input_digest"], job["result_nonce"], out, {})
    r = client.post(f"/api/batch/jobs/{jid}/result", content=json.dumps(result))
    assert r.status_code == 200, r.text
    m = client.get(f"/api/conversations/{cid}").json()["messages"][-1]
    assert m["content"] == "The mast is 9 metres high [1]." and m["grounding"]["outcome"] == "partial"
    assert "1987" in m["grounding"]["withheld"][0]["text"]
