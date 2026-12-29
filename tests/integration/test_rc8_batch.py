"""RC8: what a notebook job contains can be read before it leaves, it can be withdrawn, and only whole answers come back.

EVIDENCE LEVEL: the real application (TestClient), real HTTP to a scripted inference server, the real notebook-side script. Not run
in a Kaggle or Colab notebook.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import airag_batch as nb
import pytest
from airag_worker import AiragWorker, WorkerConfig

from airag.providers.base import ProviderConfig
from airag.workers import batch
from conftest import TEST_PASSWORD, login
from fixtures.fake_inference import scripted
from fixtures.servers import LiveServer

TEXT = '{"choices":[{"delta":{"content":"%s"},"finish_reason":null}]}'
END = '{"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":3,"completion_tokens":2,"total_tokens":5}}'


def _provider(ctx: Any, approved: list[str], model: str = "qwen3-4b") -> None:
    ctx.providers.upsert(ProviderConfig(id="nb", kind="batch_export", display_name="Notebook (manual)", locality="cloud",
                                        approved_classifications=approved, config={"default_model": model, "export_ttl_hours": 1}))


def _ask(client: Any, content: str = "write hello", *, cid: str = "", project: str = "", provider: str = "nb",
         model: str = "qwen3-4b") -> tuple[str, dict[str, Any]]:
    cid = cid or client.post("/api/conversations", json={"title": "t", "provider_id": provider, "model": model, "classification": "public",
                                                         **({"project_id": project} if project else {})}).json()["id"]
    r = client.post(f"/api/conversations/{cid}/messages", json={"content": content, "stream": False})
    assert r.status_code == 200, r.text
    return cid, r.json()


def _job_id(body: dict[str, Any]) -> str:
    return re.search(r"bj_[0-9a-f]+", body["content"])[0]


def _result(client: Any, jid: str, text: str = "done", model: str | None = "qwen3-4b-q4", **output: Any) -> dict[str, Any]:
    job = client.get(f"/api/batch/jobs/{jid}/file").json()
    out = {"text": text, "finish_reason": "stop", **({"model": model} if model is not None else {}), **output}
    return {"format": batch.RESULT_FORMAT, "job_id": jid, "input_digest": job["input_digest"], "nonce": job["result_nonce"], "output": out,
            "usage": {}, "worker": {}, "result_digest": batch.result_digest(jid, job["input_digest"], job["result_nonce"], out, {})}


def _import(client: Any, jid: str, result: Any) -> Any:
    return client.post(f"/api/batch/jobs/{jid}/result", content=result if isinstance(result, bytes) else json.dumps(result))


# --- before the file leaves ---------------------------------------------------------------------------------------------------------------
def test_the_owner_can_read_everything_that_a_job_file_contains(app_ctx: Any) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    pid = client.post("/api/projects", json={"name": "p", "classification": "public"}).json()["id"]
    client.put(f"/api/projects/{pid}/files/content", json={"path": "n.md", "content": "The zebra-falcon is blue."})
    client.post(f"/api/projects/{pid}/index")
    _, body = _ask(client, "zebra-falcon?", project=pid)
    jid = _job_id(body)
    assert body["grounding_report"]["job_id"] == jid                       # so that the conversation can offer the job itself
    seen = client.get(f"/api/batch/jobs/{jid}/content").json()
    job = client.get(f"/api/batch/jobs/{jid}/file").json()
    assert seen["messages"] == job["input"]["messages"] and seen["params"] == job["model"]["params"]
    assert seen["sources"] == ["n.md"] and seen["allowed"] is True and seen["provider_name"] == "Notebook (manual)"
    assert seen["characters"] == sum(len(m["content"]) for m in job["input"]["messages"])
    # The project became stricter in the meantime: the page says so before the download refuses it.
    ctx.db.execute("UPDATE projects SET classification = 'sensitive' WHERE id = ?", (pid,))
    seen = client.get(f"/api/batch/jobs/{jid}/content").json()
    assert seen["allowed"] is False and seen["current_classification"] == "sensitive"
    assert client.get(f"/api/batch/jobs/{jid}/file").status_code == 409
    ctx.auth.create_user("mallory", "mallory-synthetic-password-1", is_admin=False)
    client.post("/api/auth/logout")
    login(client, "mallory", "mallory-synthetic-password-1")
    assert client.get(f"/api/batch/jobs/{jid}/content").status_code == 404
    assert client.post(f"/api/batch/jobs/{jid}/cancel").status_code == 404
    login(client, "alice", TEST_PASSWORD)
    assert client.get(f"/api/batch/jobs/{jid}").json()["status"] == "exported"


def test_a_job_can_be_withdrawn(app_ctx: Any) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    cid, body = _ask(client)
    jid = _job_id(body)
    result = _result(client, jid)
    assert client.post(f"/api/batch/jobs/{jid}/cancel").json()["status"] == "cancelled"
    assert client.get(f"/api/batch/jobs/{jid}/file").status_code == 410
    r = _import(client, jid, result)
    assert r.status_code == 409 and "cancelled" in r.json()["detail"]
    m = client.get(f"/api/conversations/{cid}").json()["messages"][-1]
    assert m["status"] == "cancelled" and "bj_" not in m["content"]
    assert client.post(f"/api/batch/jobs/{jid}/cancel").status_code == 409
    assert ctx.db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'batch_job_cancelled'") == 1


def test_an_imported_answer_cannot_be_withdrawn(app_ctx: Any) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    cid, body = _ask(client)
    jid = _job_id(body)
    assert _import(client, jid, _result(client, jid)).status_code == 200
    assert client.post(f"/api/batch/jobs/{jid}/cancel").status_code == 409
    assert client.get(f"/api/conversations/{cid}").json()["messages"][-1]["content"] == "done"


def test_the_notice_of_a_job_does_not_enter_later_prompts(app_ctx: Any) -> None:
    """It says "download the job file": to a model this looked like its own earlier answer."""
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    cid, first = _ask(client, "the first question")
    _, second = _ask(client, "the second question", cid=cid)
    msgs = client.get(f"/api/batch/jobs/{_job_id(second)}/content").json()["messages"]
    assert not [m for m in msgs if "Batch job" in m["content"]]
    assert [m["role"] for m in msgs] == ["system", "user"] and "the first question" in msgs[1]["content"]
    assert _import(client, _job_id(first), _result(client, _job_id(first), "the first answer")).status_code == 200
    _, third = _ask(client, "the third question", cid=cid)
    msgs = client.get(f"/api/batch/jobs/{_job_id(third)}/content").json()["messages"]
    assert [m["content"] for m in msgs if m["role"] == "assistant"] == ["the first answer"]


# --- what comes back -------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("ran", "other"), [("qwen3-4b-q4", False), ("Qwen/Qwen3-4B", False), ("smollm2-1.7b-q4", True), ("qwen3-8b-q4", True),
                                            (None, False)])
def test_an_answer_of_another_model_is_marked(app_ctx: Any, ran: str | None, other: bool) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    cid, body = _ask(client)
    jid = _job_id(body)
    r = _import(client, jid, _result(client, jid, model=ran))
    assert r.status_code == 200 and r.json()["other_model"] is other
    info = client.get(f"/api/conversations/{cid}").json()["messages"][-1]["routing"]["imported_batch"]
    assert info["model"] == (ran or "") and info["other_model"] is other


def test_strange_but_valid_json_is_stored_or_refused_never_an_error(app_ctx: Any) -> None:
    client, ctx = app_ctx
    _provider(ctx, ["public"])
    cid, body = _ask(client)
    jid = _job_id(body)
    good = _result(client, jid)
    assert _import(client, jid, b"[" * 200_000).status_code == 400
    assert _import(client, jid, {**good, "nonce": "é" * 32}).status_code == 409
    assert _import(client, jid, {**good, "usage": [1]}).status_code in (200, 409)
    ctx.db.execute("UPDATE batch_jobs SET status = 'exported' WHERE id = ?", (jid,))
    halves = _result(client, jid, "smile \ud83d\ude00 half \ud83d", model="x\ud83d", finish_reason="STOP\x00\ud83d")
    assert _import(client, jid, halves).status_code == 200
    m = client.get(f"/api/conversations/{cid}").json()["messages"][-1]
    assert m["content"] == "smile \U0001f600 half \ufffd" and m["routing"]["finish_reason"] == "stop\ufffd"


# --- the notebook side ------------------------------------------------------------------------------------------------------------------------
def _job(tmp_path: Path, **params: Any) -> tuple[Path, dict[str, Any]]:
    msgs, p = [{"role": "user", "content": "hello"}], {"max_tokens": 32, **params}
    job = {"format": nb.JOB_FORMAT, "job_id": "bj_" + "a" * 32, "expires_at": time.time() + 900, "classification": "public",
           "model": {"requested": "m", "params": p}, "input": {"messages": msgs}, "input_digest": nb.input_digest(msgs, "m", p),
           "result_nonce": "n" * 32}
    path = tmp_path / "j.job.json"
    path.write_text(json.dumps(job))
    return path, job


@pytest.mark.parametrize(("events", "why"), [
    ([TEXT % "one", TEXT % "two"], "broke off in the middle"),                       # RC7 stored this as a complete answer
    ([TEXT % "one", '{"choices":[{"del', TEXT % "three", END], "cannot be read"),    # and this one with a gap
    ([TEXT % "one", '["not an object"]', END], "cannot be read"),
    ([TEXT % "one", '{"error":{"message":"out of memory"}}'], "out of memory"),
    ([TEXT % "one", "!error: slot unavailable"], "slot unavailable"),
])
def test_an_answer_that_is_not_whole_gives_no_result_file(tmp_path: Path, capsys: Any, events: list[str], why: str) -> None:
    path, _ = _job(tmp_path)
    out = tmp_path / "r.json"
    with LiveServer(scripted(events)) as srv:
        assert nb.main(["--job", str(path), "--inference-url", srv.url + "/v1", "--out", str(out)]) == 1
    assert why in capsys.readouterr().err and not out.exists()
    assert (tmp_path / "r.json.partial.txt").read_text() == "one" + ("two" if len(events) == 2 and "two" in events[1] else "")


def test_what_the_server_says_about_a_refusal_is_shown(tmp_path: Path, capsys: Any) -> None:
    path, _ = _job(tmp_path)
    with LiveServer(scripted([], status=400, error="the request exceeds the available context size")) as srv:
        assert nb.main(["--job", str(path), "--inference-url", srv.url + "/v1", "--out", str(tmp_path / "r.json")]) == 1
    assert "HTTP 400): the request exceeds the available context size" in capsys.readouterr().err


def test_a_model_that_only_thought_gives_no_result(tmp_path: Path, capsys: Any) -> None:
    path, _ = _job(tmp_path)
    with LiveServer(scripted(['{"choices":[{"delta":{"reasoning_content":"hm"},"finish_reason":"length"}]}', "[DONE]"])) as srv:
        assert nb.main(["--job", str(path), "--inference-url", srv.url + "/v1", "--out", str(tmp_path / "r.json")]) == 1
    assert "output limit for thinking" in capsys.readouterr().err


def test_a_character_in_two_pieces_is_put_together(tmp_path: Path) -> None:
    path, _ = _job(tmp_path)
    with LiveServer(scripted([TEXT % "\\ud83d", TEXT % "\\ude00", END])) as srv:
        assert nb.main(["--job", str(path), "--inference-url", srv.url + "/v1", "--out", str(tmp_path / "r.json"), "--ran", "tiny-q4"]) == 0
    assert json.loads((tmp_path / "r.json").read_text())["output"] == {"text": "\U0001f600", "finish_reason": "stop", "model": "tiny-q4"}


def test_a_damaged_job_file_is_explained(tmp_path: Path, capsys: Any) -> None:
    path, job = _job(tmp_path)
    whole = path.read_text()
    for text, why in ((whole[:-20], "damaged or not completely"), ("\x00\xff", "damaged"), (json.dumps({**job, "expires_at": "soon"}), "damaged"),
                      (json.dumps({**job, "job_id": "../../x"}), "damaged"), (json.dumps({**job, "input": {"messages": ["x"]}}), "no messages")):
        path.write_text(text, encoding="latin-1")
        assert nb.main(["--job", str(path)]) == 1
        assert why in capsys.readouterr().err
    path.write_text(whole)
    assert nb.main(["--job", str(path)]) == 0                    # without --out the job is only checked
    said = capsys.readouterr().out
    assert "asks for model m" in said and "hello" not in said


def test_a_session_that_is_about_to_end_starts_nothing(tmp_path: Path) -> None:
    path, _ = _job(tmp_path)
    r, = nb.run_jobs([str(path)], str(tmp_path), "http://127.0.0.1:9/v1", model="m", ran="m", time_left=lambda: 30.0, log=lambda s: None)
    assert r["state"] == "failed" and "MAX_SESSION_HOURS" in r["error"]


# --- the worker client has the same reader's duties ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("events", "status"), [
    ([TEXT % "one", END, "[DONE]"], "completed"), ([TEXT % "one", END], "completed"), ([TEXT % "one"], "failed"),
    ([TEXT % "one", '{"choices":[{"del', END], "failed"), ([TEXT % "one", '{"error":{"message":"out of memory"}}'], "failed"),
])
def test_the_worker_reports_an_answer_that_broke_off_as_failed(monkeypatch: pytest.MonkeyPatch, events: list[str], status: str) -> None:
    sent: list[tuple[str, dict[str, Any]]] = []
    with LiveServer(scripted(events)) as srv:
        w = AiragWorker(WorkerConfig(server_url="https://airag.example.invalid", enrollment_token="", inference_url=srv.url + "/v1", models=["m"]))
        monkeypatch.setattr(w, "_send", lambda job, path, body: sent.append((path, body)) or {})
        assert w.process({"id": "j", "lease_id": "l", "messages": [{"role": "user", "content": "x"}]}) == status
    assert [p for p, _ in sent][-1] == ("complete" if status == "completed" else "fail")
