"""RC8: findings of the internal review about the notebooks.

EVIDENCE LEVEL: the cells of the generated notebooks run in this process with a small stand-in for the inference server and a loopback
model registry. No notebook ran on Kaggle or Colab, and no GPU or TPU was used.
"""

from __future__ import annotations

import builtins
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path
from typing import Any

import airag_batch as nb
import airag_runtime as rt
import pytest
from test_rc3_notebooks import SERVER, Registry, gguf, make_job, refused, registry, session, t4s  # noqa: F401

OWN = {"HF_REPO": "someone/files", "HF_FILE": "other.gguf", "HF_REVISION": "a" * 40, "HF_SHA256": hashlib.sha256(gguf(layers=12)).hexdigest()}
GOOD = {"I_HAVE_REVIEWED_THE_TERMS": True, "LLAMA_SERVER": str(SERVER)}


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch) -> None:
    def fetch(repo: str, file: str, revision: str, local_dir: str) -> str:
        os.makedirs(local_dir, exist_ok=True)
        p = Path(local_dir) / file
        p.write_bytes(gguf(layers=12))
        return str(p)

    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(hf_hub_download=fetch))


def result(n: Any, jid: str) -> dict[str, Any]:
    return json.loads((n.out / f"bj_{jid}.result.json").read_text())


# --- a file of one's own, and the name in the result ---------------------------------------------------------------------------
def test_a_model_file_of_ones_own_works_and_is_named_in_the_result(session: Any, hub: None) -> None:  # noqa: F811
    """The free space was asked of a folder that did not exist yet, and the result named the model of the setting MODEL."""
    n = session("kaggle-gpu")
    n.add_job(make_job("5" * 32, model="qwen3-4b"))
    n.setup(**OWN)
    for step in "34567":
        n.run(step)
    assert result(n, "5" * 32)["output"]["model"] == "someone/files/other.gguf"


def test_without_a_name_the_result_says_what_the_server_says(tmp_path: Path) -> None:
    """llama.cpp answers with the one model that it has, whatever name it is asked for."""
    lines = [b'data: {"model": "real-model.gguf", "choices": [{"delta": {"content": "hi"}, "finish_reason": "stop"}]}\n']
    assert nb.read_answer(lines)["model"] == "real-model.gguf"


# --- which files are jobs, and which are still to be run --------------------------------------------------------------------------
def test_a_renamed_job_file_is_found(session: Any, tmp_path: Path) -> None:  # noqa: F811
    n = session("colab")
    n.setup()
    (tmp_path / "question.json").write_text(json.dumps(make_job("4" * 32)))
    n.uploads = [tmp_path / "question.json"]
    for step in "34567":
        n.run(step)
    assert result(n, "4" * 32)["output"]["text"]
    (n.jobs / "table.json").write_text('{"rows": []}')
    assert [Path(p).name for p in nb.find_jobs(str(n.jobs))] == ["question.json"]


def test_a_file_that_is_no_job_is_not_passed_over_in_silence(session: Any, tmp_path: Path) -> None:  # noqa: F811
    n = session("colab")
    n.setup()
    sys.modules["google.colab"].files.upload = lambda: {"holiday.json": b"{}"}  # type: ignore[attr-defined]
    refused("SystemExit", "None of the files", n.run, "3")


def test_an_expired_job_leads_to_the_question_for_another_one(session: Any, tmp_path: Path) -> None:  # noqa: F811
    n = session("colab")
    n.add_job(make_job("1" * 32, expires_in=-5))
    n.setup()
    (tmp_path / "new.job.json").write_text(json.dumps(make_job("2" * 32)))
    n.uploads = [tmp_path / "new.job.json"]
    n.run("3")
    assert not n.uploads and len(n.ns["found"]) == 1


def test_a_finished_job_does_not_stand_in_the_way_of_the_next(session: Any, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: F811
    """It asked for another model than the new one, and one session runs one model."""
    n = session("kaggle-gpu")
    n.add_job(make_job("1" * 32))
    n.start()
    n.run("7")
    n.hw = t4s(1)
    n.add_job(make_job("2" * 32, model="granite-4.2-8b"))
    n.run("3")
    out = capsys.readouterr().out
    assert n.ns["SESSION"].spec.key == "granite-4.2-8b-q4" and "To run it again, delete" in out


def test_results_from_before_an_interruption_are_offered(session: Any) -> None:  # noqa: F811
    n = session("colab")
    for i, c in enumerate("12"):
        p = n.add_job(make_job(c * 32))
        os.utime(p, (1000 + i, 1000 + i))
    n.start()
    real, calls = n.ns["run_job"], []

    def run_job(job: Any, *a: Any, **k: Any) -> Any:
        calls.append(1)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return real(job, *a, **k)

    n.ns["run_job"] = run_job
    with pytest.raises(KeyboardInterrupt):
        n.run("7")
    n.run("7")
    n.run("7")
    assert sorted(Path(p).name for p in n.downloads) == [f"bj_{c * 32}.result.json" for c in "12"]


def test_all_cells_in_one_go_reach_the_end_without_a_job(session: Any) -> None:  # noqa: F811
    n = session("kaggle-gpu")
    n.setup()
    for step in "3456789":
        n.run(step)
    assert (n.out / "airag-notebook-report.json").exists() and n.ns["SERVER"] is None


# --- what is planned ------------------------------------------------------------------------------------------------------------------
def test_the_smaller_model_can_really_be_fetched(session: Any) -> None:  # noqa: F811
    n = session("kaggle-gpu", t4s(1))
    n.setup(MODEL="granite-4.2-8b-q4", CTX=49152, ALLOW_SMALLER_FALLBACK=True)
    n.run("3")
    assert n.ns["SESSION"].spec.key != "granite-4.2-8b-q4" and n.ns["SESSION"].spec.source


def test_text_without_spaces_needs_more_tokens() -> None:
    text = "数据库连接池的最大大小是多少" * 1500
    assert nb.tokens_needed(make_job(text=text)) > len(text) and nb.tokens_needed(make_job(text="word " * 6000)) < 11_000


def test_a_job_that_is_too_long_for_the_model_gets_advice_that_helps(session: Any) -> None:  # noqa: F811
    """It said "set CTX", and with CTX it said that the model was not made for that."""
    n = session("kaggle-gpu")
    n.add_job(make_job(text="word " * 6000))
    n.setup()
    said = refused("RuntimeCheckError", "Choose another MODEL", n.run, "3")
    assert "Set CTX" not in said


def test_checking_again_does_not_prolong_the_session(session: Any) -> None:  # noqa: F811
    n = session("kaggle-gpu")
    n.setup(MAX_SESSION_HOURS=1.0)
    n.ns["BEGAN"] -= 3000
    for step in ("2 (1", "3"):
        n.run(step)
        n.ns["detect_hardware"] = lambda: n.hw
    assert n.ns["SESSION"].left_s() < 610


# --- the program and the model file ------------------------------------------------------------------------------------------------------
def test_a_program_that_lost_its_permission_to_run_is_used(session: Any, tmp_path: Path) -> None:  # noqa: F811
    p = tmp_path / "attached" / "llama-server"
    p.parent.mkdir()
    shutil.copy(SERVER, p)
    p.chmod(0o444)
    n = session("kaggle-gpu")
    n.setup(LLAMA_SERVER=str(p))
    n.run("3")
    n.run("4")
    assert os.access(n.ns["PROGRAM"], os.X_OK) and p.stat().st_mode & 0o777 == 0o444
    n.run("1", **(GOOD | {"LLAMA_SERVER": str(tmp_path / "nothing")}))
    n.run("3")
    refused("RuntimeCheckError", "there is no file", n.run, "4")


def test_without_internet_the_reason_is_given(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rt, "LLAMA_SOURCE", ("http://127.0.0.1:9/source.tar.gz", "0" * 64))
    monkeypatch.setattr(rt.shutil, "which", lambda name: "/usr/bin/" + name)
    refused("RuntimeCheckError", "internet access", rt.build_llama_server, str(tmp_path), rt.Hardware([], 2, 1, 1, None))


def test_a_download_that_breaks_off_often_goes_on(registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setattr(rt.time, "sleep", lambda s: None)
    size = len(gguf())
    registry.cut, registry.cuts = max(200, size // 20), 12
    d = rt.ModelDownload("ai/tiny", registry.digest, **registry.options)
    assert Path(d.fetch(str(tmp_path))[0]).stat().st_size == size


def test_a_download_that_does_not_go_on_keeps_what_it_has(registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setattr(rt.time, "sleep", lambda s: None)
    d = rt.ModelDownload("ai/tiny", registry.digest, **registry.options)
    registry.cut, registry.cuts = 1, 9
    refused("RuntimeCheckError", "goes on from there", d.fetch, str(tmp_path))
    assert (tmp_path / "tiny.gguf.part").stat().st_size >= 1
    registry.cuts = 0
    assert Path(d.fetch(str(tmp_path))[0]).stat().st_size == len(gguf())


def test_a_full_disk_is_called_that(registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setattr(rt.time, "sleep", lambda s: None)
    real = builtins.open

    class Full:
        def __init__(self, fh: Any) -> None:
            self.fh = fh

        def __enter__(self) -> Full:
            return self

        def __exit__(self, *a: Any) -> None:
            self.fh.close()

        def write(self, b: bytes) -> int:
            raise OSError(28, "No space left on device")

    monkeypatch.setattr(builtins, "open", lambda p, m="r", *a, **k: Full(real(p, m, *a, **k)) if str(p).endswith(".part") and m != "rb" else real(p, m, *a, **k))
    refused("RuntimeCheckError", "disk of this session is full", rt.ModelDownload("ai/tiny", registry.digest, **registry.options).fetch, str(tmp_path))


def test_another_program_at_the_same_port_is_not_taken_for_the_new_server(session: Any) -> None:  # noqa: F811
    n = session("kaggle-gpu")
    n.setup()
    for step in "345":
        n.run(step)
    port = n.url.split(":")[2].split("/")[0]
    old = subprocess.Popen([str(SERVER), "-m", n.ns["MODEL_PATH"], "--alias", "airag-model", "--host", "127.0.0.1", "--port", port])
    try:
        time.sleep(1.5)
        refused("RuntimeCheckError", "another program already answers", n.run, "6")
    finally:
        old.terminate()
        old.wait()


def test_a_smaller_model_that_was_permitted_may_run_the_job(session: Any, capsys: Any) -> None:  # noqa: F811
    """The settings said "take the largest one that fits", and then the job was refused because of the model."""
    n = session("kaggle-gpu", t4s(1))
    n.add_job(make_job(model="qwen3-coder-30b-a3b-q4"))
    n.setup(ALLOW_SMALLER_FALLBACK=True)
    n.run("3")
    s = n.ns["SESSION"]
    assert s.spec.key == "gpt-oss-20b-q4" == s.ran and "SUBSTITUTED" in capsys.readouterr().out
    assert "asks for" in s.refuses("granite-4.2-8b-q4", 100) and "asks for" in s.refuses("a model that nobody knows", 100)


def test_without_a_gpu_the_smaller_model_is_one_that_the_processor_can_run(session: Any) -> None:  # noqa: F811
    n = session("kaggle-gpu")
    n.setup(MODEL="granite-4.2-8b-q4", ALLOW_SMALLER_FALLBACK=True)
    n.run("3")
    assert n.ns["SESSION"].spec.weights_gib <= 3 and n.ns["SESSION"].spec.source


def test_the_tpu_notebook_names_only_settings_that_it_has(session: Any) -> None:  # noqa: F811
    pod = rt.Hardware(tpu={"markers": {}, "device_nodes": 8}, cpu_count=96, ram_b=300 * rt.GIB, disk_free_b=100 * rt.GIB)
    n = session("kaggle-tpu", pod)
    n.run("1", I_HAVE_REVIEWED_THE_TERMS=True, MODEL="qwen2.5-coder-7b-bf16")
    n.run("2 (1")
    n.run("2 (2")
    said = refused("RuntimeCheckError", "Choose one of: qwen3-4b-bf16", n.run, "3")
    assert "HF_REPO" not in said
