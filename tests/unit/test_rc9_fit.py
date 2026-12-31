"""RC9: which model fits which machine. EVIDENCE LEVEL: arithmetic. Nothing here, and nothing in the project, was ever run on a GPU or a TPU."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import airag_fit as fit
import airag_runtime as rt
import pytest

GIB = rt.GIB


def on(machine: str, model: str, context: int = 8192, **kw: Any) -> dict[str, Any]:
    _, kind, free = fit.machine(machine)
    return fit.judge(rt.CATALOG[model], kind, free, context, on=machine, **kw)


def test_two_gpus_are_two_memories_and_not_one_of_twice_the_size() -> None:
    """24 GiB of weights and context would fit into 30 GiB, and into 15 + 15 only if each half fits with what every card needs for itself."""
    pooled, split = on("gpu:29.4", "qwen2.5-coder-32b-q4", 32768), on("t4x2", "qwen2.5-coder-32b-q4", 32768)
    assert pooled["class"] == "marginal" or pooled["class"] == "unsupported"
    assert split["class"] == "unsupported" and split["needs_gib"]["per_device"] > 13.5
    assert on("t4x2", "devstral-small-2-24b-q4")["devices"] == 2 and on("t4", "devstral-small-2-24b-q4")["class"] == "unsupported"
    assert on("t4x2", "qwen3-4b-q4")["devices"] == 1  # one is enough, and then nothing travels between them


def test_the_smaller_of_two_gpus_decides_when_both_are_needed() -> None:
    assert on("gpu:24,24", "qwen2.5-coder-32b-q4")["class"] == "compatible"
    assert on("gpu:24,8", "qwen2.5-coder-32b-q4")["class"] == "unsupported"


def test_all_parameters_need_memory_and_not_only_the_active_ones() -> None:
    r = on("t4", "qwen3-coder-30b-a3b-q4")
    assert r["active_parameters_b"] == 3.3 and r["class"] == "unsupported" and r["needs_gib"]["weights"] > 17


def test_context_answers_at_the_same_time_and_what_lies_beside_need_memory() -> None:
    one = on("t4", "granite-4.2-8b-q4")
    assert on("t4", "granite-4.2-8b-q4", parallel=4)["needs_gib"]["kv_cache"] == pytest.approx(4 * one["needs_gib"]["kv_cache"], abs=0.05)
    assert one["class"] == "compatible" and on("t4", "granite-4.2-8b-q4", beside_b=9 * GIB)["class"] == "unsupported"
    assert on("t4", "granite-4.2-8b-q4", 65536)["class"] == "unsupported" and on("t4", "granite-4.2-8b-q4", 65536, kv_type="q4_0")["class"] == "compatible"


def test_more_context_than_the_model_was_made_for_and_the_wrong_format_are_refused() -> None:
    assert "at most 8192" in on("t4", "smollm2-1.7b-q4", 16384)["why"]
    assert on("tpu-v5e-8", "qwen3-4b-q4")["class"] == on("t4x2", "qwen3-4b-bf16")["class"] == "unsupported"
    assert on("tpu-v5e-8", "qwen3-32b-bf16")["class"] == "compatible"


def test_no_gpu_or_tpu_result_is_called_verified_or_measured() -> None:
    for machine in (*fit.KNOWN, "gpu:80"):
        assert {on(machine, m)["class"] for m in rt.CATALOG} <= {"compatible", "marginal", "unsupported"}
    assert on("ram:16", "smollm2-1.7b-q4")["class"] == "verified" and on("ram:16", "granite-4.2-8b-q4")["class"] == "marginal"


def test_what_is_not_known_is_unknown() -> None:
    assert fit.judge(rt.CATALOG["qwen3-4b-q4"], "gpu", [], 8192)["class"] == "unknown"
    assert fit.judge(replace(rt.CATALOG["qwen3-4b-q4"], layers=0), "gpu", [16 * GIB], 8192)["class"] == "unknown"


def test_the_command_prints_a_table_or_json_and_takes_own_measurements(tmp_path: Path, capsys: Any) -> None:
    own = tmp_path / "mine.json"
    own.write_text(json.dumps([{"model": "qwen3-4b-q4", "on": "t4x2", "result": "3.9 GiB, 41 tokens per second"}]))
    assert fit.main(["--on", "t4x2", "--model", "qwen3-4b-q4", "--measured", str(own), "--json"]) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["models"][0]["class"] == "measured" and "41 tokens" in r["models"][0]["why"] and len(r["free_gib"]) == 2
    assert fit.main(["--on", "t4", "--model", "qwen3-4b-q4", "--measured", str(own)]) == 0 and "measured " not in capsys.readouterr().out.split("Calculated")[0]
    assert fit.main([]) == 0 and "this computer" in capsys.readouterr().out
    assert fit.main(["--model", "nothing.gguf"]) == 2 and "error" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        fit.main(["--on", "gpu:much"])
