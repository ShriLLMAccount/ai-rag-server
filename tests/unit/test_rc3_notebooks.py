"""RC3 notebooks: their hardware-independent cells are EXECUTED here with simulated hardware.

This is not GPU/TPU validation: no accelerator exists in this environment, so llama.cpp/vLLM startup, model download and
real throughput are untested. What is tested: the configuration/pre-flight logic refuses what does not fit, the default
mode makes no connection to AIRAG, worker cells are inert in batch mode, the batch cell works against a real (fake)
inference server, and the inlined helper code is exactly the repository's current source.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import airag_batch as nb
import airag_runtime as rt
import pytest

from fixtures.fake_inference import make_fake_inference
from fixtures.servers import LiveServer

ROOT = Path(__file__).resolve().parents[2]
NOTEBOOKS = {p.parent.name: p for p in sorted((ROOT / "workers").glob("*/*.ipynb"))}


def cells(name: str, kind: str = "code") -> list[str]:
    return ["".join(c["source"]) for c in json.loads(NOTEBOOKS[name].read_text())["cells"] if c["cell_type"] == kind]


def find(name: str, needle: str, nth: int = 0) -> str:
    return [c for c in cells(name) if needle in c][nth]


def t4s(n: int) -> rt.Hardware:
    return rt.Hardware(gpus=[rt.Gpu("Tesla T4", 15360 * rt.MIB, 15100 * rt.MIB, "7.5") for _ in range(n)],
                       cpu_count=4, ram_b=29 * rt.GIB, disk_free_b=60 * rt.GIB)


def prepared(name: str, hw: rt.Hardware, **overrides: Any) -> dict[str, Any]:
    """Run the mode, configuration and runtime cells, then substitute the detected hardware."""
    ns: dict[str, Any] = {"__name__": "__main__"}   # as in a real notebook (dataclasses need the module)
    for needle in ("MODE selects", "CONFIGURATION: every setting", "Runtime helpers (hardware", "Batch job runner"):
        exec(compile(find(name, needle), f"{name}:{needle[:12]}", "exec"), ns)  # noqa: S102 - generated cells
    ns["detect_hardware"] = lambda: hw
    ns.update(overrides)
    return ns


def raises_named(exc_name: str, fn: Any, *args: Any, **kw: Any) -> Exception:
    """Each notebook inlines its own copy of the helper classes, so exception classes are compared by name."""
    with pytest.raises(Exception) as ei:
        fn(*args, **kw)
    assert type(ei.value).__name__ == exc_name, repr(ei.value)
    return ei.value


def preflight(name: str, hw: rt.Hardware, capsys: Any, **overrides: Any) -> dict[str, Any]:
    ns = prepared(name, hw, **overrides)
    exec(compile(find(name, "Pre-flight"), f"{name}:preflight", "exec"), ns)  # noqa: S102
    return ns


# --- structure ---------------------------------------------------------------------------------------------
def test_three_notebooks_with_the_expected_cell_order() -> None:
    assert set(NOTEBOOKS) == {"kaggle-gpu", "kaggle-tpu", "colab"}
    for name in NOTEBOOKS:
        order = [next(k for k in ("I_HAVE_REVIEWED", "MODE selects", "CONFIGURATION", "Runtime helpers (hardware",
                                  "Batch job runner", "Pre-flight", "def verify_model_file", "Download exactly",
                                  "Start the inference server", "Start vLLM", "smoke_test(", "Batch mode: run", "Always stop")
                      if k in c) for c in cells(name) if any(
            k in c for k in ("I_HAVE_REVIEWED", "MODE selects", "CONFIGURATION", "Runtime helpers (hardware",
                             "Batch job runner", "Pre-flight", "def verify_model_file", "Start the inference server",
                             "Start vLLM", "smoke_test(", "Batch mode: run", "Always stop"))]
        assert order[0] == "I_HAVE_REVIEWED" and order[1] == "MODE selects" and order[2] == "CONFIGURATION"
        assert order.index("Pre-flight") < order.index("def verify_model_file")      # refuse before any download
        assert order[-1] == "Always stop"


def test_defaults_are_the_safe_ones() -> None:
    for name in NOTEBOOKS:
        text = "\n".join(cells(name))
        assert 'MODE = "batch"' in text and "I_HAVE_REVIEWED_THE_TERMS = False" in text
        assert "ALLOW_SMALLER_FALLBACK = False" in text
        assert '"--max-jobs", str(MAX_JOBS)' in text and "MAX_SESSION_HOURS" in text
        assert not re.search(r"while True|keep_?alive|anti.?idle|setInterval", text, re.I)


def test_experimental_and_unverified_labelling() -> None:
    for name in NOTEBOOKS:
        prose = "\n".join(cells(name, "markdown"))
        assert "UNVERIFIED" in prose and "EXPERIMENTAL" in prose.upper()
    tpu = "\n".join(cells("kaggle-tpu", "markdown"))
    assert "nothing" in tpu.lower() and "has been run" in tpu
    assert "never run this notebook" in "\n".join(cells("kaggle-gpu", "markdown")) or "never run" in "\n".join(
        cells("kaggle-gpu", "markdown"))


def test_inlined_helpers_are_the_current_repository_source() -> None:
    for name in NOTEBOOKS:
        for needle, rel in (("Runtime helpers (hardware", "workers/common/airag_runtime.py"),
                            ("Batch job runner", "workers/common/airag_batch.py")):
            cell = find(name, needle)
            src = (ROOT / rel).read_text(encoding="utf-8")
            body = src.split("\nif __name__ == \"__main__\":", 1)[0].strip("\n")
            assert cell.endswith(body) and "SystemExit(main())" not in cell     # no entry point runs in a notebook
            assert hashlib.sha256(src.encode()).hexdigest()[:16] in cell.splitlines()[0]


# --- pre-flight behaviour ------------------------------------------------------------------------------------
def test_preflight_accepts_a_model_that_fits_and_prints_the_numbers(capsys: Any) -> None:
    ns = preflight("kaggle-gpu", t4s(2), capsys)
    out = capsys.readouterr().out
    assert ns["MODEL_KEY"] == "qwen2.5-coder-14b-q4" and "memory estimate:" in out and "KV cache" in out
    assert "licence Apache-2.0" in out


def test_preflight_refuses_a_model_that_does_not_fit_before_anything_is_downloaded(capsys: Any) -> None:
    err = raises_named("InsufficientMemory", preflight, "kaggle-gpu", t4s(1), capsys, MODEL_KEY="qwen2.5-coder-32b-q4")
    assert "does not fit" in str(err) and "qwen2.5-coder-14b-q4" in str(err) and "about 0 tokens" not in str(err)


def test_a_fallback_happens_only_when_allowed_and_is_announced(capsys: Any) -> None:
    ns = preflight("colab", t4s(1), capsys, MODEL_KEY="qwen2.5-coder-32b-q4", ALLOW_SMALLER_FALLBACK=True)
    out = capsys.readouterr().out
    assert ns["MODEL_KEY"] != "qwen2.5-coder-32b-q4" and "SUBSTITUTED" in out and "smaller model" in out


def test_mixture_of_experts_is_sized_by_total_parameters(capsys: Any) -> None:
    err = raises_named("InsufficientMemory", preflight, "colab", t4s(1), capsys, MODEL_KEY="qwen3-coder-30b-a3b-q4")
    assert "weights alone are too large" in str(err) or "does not fit" in str(err)      # ~19 GB despite 3.3B active


def test_no_accelerator_stops_the_notebook(capsys: Any) -> None:
    with pytest.raises(SystemExit, match="No GPU or TPU"):
        preflight("kaggle-gpu", rt.Hardware(cpu_count=4), capsys)


def test_tpu_preflight_is_per_chip_and_labelled(capsys: Any) -> None:
    hw = rt.Hardware(tpu={"markers": {}, "device_nodes": 8}, cpu_count=96, ram_b=300 * rt.GIB)
    ns = preflight("kaggle-tpu", hw, capsys)
    out = capsys.readouterr().out
    assert ns["MODEL_KEY"] == "qwen2.5-32b-bf16" and "each of 8 device" in out
    # four chips cannot hold the 61 GiB model plus per-chip overhead, whatever the aggregate memory looks like
    raises_named("InsufficientMemory", preflight, "kaggle-tpu", rt.Hardware(tpu={"markers": {}, "device_nodes": 4}),
                 capsys)


# --- worker cells are inert in batch mode ---------------------------------------------------------------------------------
def test_worker_cells_do_nothing_and_read_no_secret_in_batch_mode() -> None:
    for name in NOTEBOOKS:
        ns = prepared(name, t4s(1))
        called: list[str] = []
        ns["read_enrollment_token"] = lambda calls=called: calls.append("token") or "we_x"
        for needle in ("skipping the worker cells", "worker mode) Obtain the AIRAG worker client",
                       "batch mode: not starting a worker"):
            exec(compile(find(name, needle), "cell", "exec"), ns)  # noqa: S102
        assert called == [] and not Path("airag_worker.py").exists()


def test_worker_mode_requires_a_real_https_url_and_a_well_formed_token() -> None:
    for name in NOTEBOOKS:
        ns = prepared(name, t4s(1), MODE="worker")
        ns["read_enrollment_token"] = lambda: "we_abcdefghijklmnop"
        with pytest.raises(AssertionError, match="SERVER_URL"):          # the fictional example host is refused
            exec(compile(find(name, "skipping the worker cells"), "cell", "exec"), ns)  # noqa: S102
        ns["SERVER_URL"] = "http://airag.example.net"
        with pytest.raises(AssertionError, match="SERVER_URL"):
            exec(compile(find(name, "skipping the worker cells"), "cell", "exec"), ns)  # noqa: S102
        ns["read_enrollment_token"] = lambda: "not-a-token"
        ns["SERVER_URL"] = "https://airag.example.net"
        with pytest.raises(AssertionError, match="enrollment token"):
            exec(compile(find(name, "skipping the worker cells"), "cell", "exec"), ns)  # noqa: S102


def test_the_worker_run_cell_passes_the_bounds_and_hides_the_token() -> None:
    for name in NOTEBOOKS:
        cell = find(name, "batch mode: not starting a worker")
        assert '"--max-jobs", str(MAX_JOBS)' in cell and '"--max-session-hours"' in cell
        assert "ENROLLMENT_TOKEN" in cell and not re.search(r"print\([^)]*ENROLLMENT_TOKEN", cell)
        assert '"--inference-url", "http://127.0.0.1:8000/v1"' in cell


# --- the batch cell, executed against a real (fake) inference server ----------------------------------------------------------
def _job(tmp_path: Path, expires_in: float = 3600) -> Path:
    import time

    msgs = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hello"}]
    params = {"max_tokens": 32, "temperature": 0.0}
    job = {"format": nb.JOB_FORMAT, "job_id": "bj_" + "a" * 32, "created_at": time.time(),
           "expires_at": time.time() + expires_in, "classification": "public",
           "model": {"requested": "qwen-test", "params": params}, "input": {"messages": msgs},
           "input_digest": nb.input_digest(msgs, "qwen-test", params), "result_nonce": "n" * 32}
    p = tmp_path / "job.job.json"
    p.write_text(json.dumps(job))
    return p


def test_batch_cell_runs_a_job_and_writes_a_verifiable_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    job_path = _job(tmp_path)
    with LiveServer(make_fake_inference("qwen-test", tokens=5)) as inf:
        ns = prepared("kaggle-gpu", t4s(1), JOB_PATH=str(job_path), RESULT_PATH=str(tmp_path / "r.json"),
                      SERVED_NAME="qwen-test")
        src = find("kaggle-gpu", "Batch mode: run the ONE job").replace("http://127.0.0.1:8000/v1", inf.url + "/v1")
        exec(compile(src, "batch-cell", "exec"), ns)  # noqa: S102
    res = json.loads((tmp_path / "r.json").read_text())
    assert res["format"] == nb.RESULT_FORMAT and res["output"]["text"].startswith("tok0 tok1")
    assert res["result_digest"] == nb.result_digest(res["job_id"], res["input_digest"], res["nonce"], res["output"],
                                                     res["usage"])


def test_batch_cell_refuses_an_expired_job_and_does_not_write_a_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    ns = prepared("colab", t4s(1), JOB_PATH=str(_job(tmp_path, expires_in=-10)), RESULT_PATH=str(tmp_path / "r.json"),
                  SERVED_NAME="x")
    err = raises_named("BatchJobError", lambda: exec(compile(find("colab", "Batch mode: run the ONE job"),  # noqa: S102
                                                             "batch-cell", "exec"), ns))
    assert "expired" in str(err)
    assert not (tmp_path / "r.json").exists()


def test_shutdown_cell_is_safe_to_run_even_if_the_server_never_started(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                       capsys: Any) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "server.log").write_text("line\n" * 30)
    exec(compile(find("kaggle-gpu", "Always stop the inference server"), "shutdown", "exec"), {})  # noqa: S102
    assert "inference server stopped" in capsys.readouterr().out


def test_sys_path_is_not_polluted_by_notebook_execution() -> None:
    assert not any("kaggle-gpu" in p for p in sys.path)
