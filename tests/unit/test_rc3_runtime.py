"""Hardware-independent notebook runtime helpers (``workers/common/airag_runtime.py``).

These tests cover arithmetic and parsing. They do NOT show that any model runs on a Kaggle/Colab GPU or TPU: no
accelerator was available. The KV-cache formula and the GGUF reader are additionally checked against a real GGUF file
and a real llama.cpp measurement (768 MiB at 4096 tokens) when that file is present (``test_real_gguf_*``).
"""

from __future__ import annotations

import os
import struct
from pathlib import Path

import airag_runtime as rt
import pytest

from fixtures.fake_inference import make_fake_inference, scripted
from fixtures.servers import LiveServer

MODEL_DIR = Path(os.environ.get("AIRAG_DEV_MODELS", str(Path.home() / "airag-dev-models")))   # outside the repository
REAL_GGUF = MODEL_DIR / "SmolLM2-1.7B-Instruct-Q4_K_M.gguf"
T4 = 15360 * rt.MIB  # an nvidia-smi "15360 MiB" T4


def t4s(n: int) -> rt.Hardware:
    return rt.Hardware(gpus=[rt.Gpu("Tesla T4", T4, T4 - 258 * rt.MIB, "7.5") for _ in range(n)], cpu_count=4,
                       ram_b=29 * rt.GIB, disk_free_b=50 * rt.GIB)


# --- KV cache and estimates ----------------------------------------------------------------------------------------
def test_kv_formula_matches_the_figure_a_real_llamacpp_run_reported() -> None:
    per_token = rt.kv_bytes_per_token(layers=24, kv_heads=32, head_dim=64)
    assert per_token * 4096 == 768 * rt.MIB      # llama_kv_cache: size = 768.00 MiB (4096 cells, 24 layers)
    assert per_token * 8192 == 1536 * rt.MIB     # ... 1536.00 MiB at 8192 cells
    assert rt.kv_bytes_per_token(24, 32, 64, "q8_0") < per_token / 1.8


def test_dual_t4_32b_dense_fits_a_modest_context_but_not_a_huge_one() -> None:
    hw = t4s(2)
    spec = rt.CATALOG["qwen2.5-coder-32b-q4"]
    ok = rt.estimate_memory(spec, 8192, devices=2)
    assert rt.fit(ok, [g.free_b for g in hw.gpus])[0] in ("fits", "tight")
    big = rt.estimate_memory(spec, 32768, devices=2)
    assert rt.fit(big, [g.free_b for g in hw.gpus])[0] == "no"
    assert big.kv_b == pytest.approx(rt.kv_bytes_per_token(64, 8, 128) * 32768)
    assert rt.fit(rt.estimate_memory(spec, 8192, devices=2), [])[0] == "no"          # nothing detected
    assert rt.fit(rt.estimate_memory(spec, 8192, devices=2), [T4])[0] == "no"        # plan needs two devices


def test_moe_models_are_sized_by_total_parameters_not_active_parameters() -> None:
    moe = rt.CATALOG["qwen3-coder-30b-a3b-q4"]
    assert moe.active_params_b == 3.3 and moe.total_params_b == 30.5
    est = rt.estimate_memory(moe, 4096, devices=1)
    assert est.weights_b == 18556689568                            # the size of the file: storage follows ALL experts
    assert rt.fit(est, [T4 - 258 * rt.MIB])[0] == "no"            # a 3B-active model still needs ~19 GB


def test_tpu_kv_heads_replicate_when_chips_exceed_kv_heads() -> None:
    eight_heads = rt.estimate_memory(rt.CATALOG["qwen2.5-coder-32b-q4"], 8192, devices=8, accelerator="tpu")
    assert eight_heads.kv_replication == 1.0
    four_heads = rt.estimate_memory(rt.CATALOG["qwen2.5-coder-7b-q4"], 8192, devices=8, accelerator="tpu")
    assert four_heads.kv_replication == 2.0                        # 8 chips, 4 KV heads: each head lives on 2 chips
    assert any("REPLICAS" in n for n in four_heads.notes)
    total = rt.kv_bytes_per_token(28, 4, 128) * 8192
    assert four_heads.per_device_b > total / 8                      # more per chip than naive "divide by 8"


def test_aggregate_memory_alone_is_not_the_test() -> None:
    """128 GiB of aggregate HBM does not mean a 70 GiB weight set fits: per-chip memory decides."""
    spec = rt.ModelSpec("big", "big", 70, None, 80, 8, 128, 70.0, "bf16", "x")
    est = rt.estimate_memory(spec, 4096, devices=8, accelerator="tpu")
    assert rt.fit(est, [16 * rt.GIB] * 8)[0] in ("fits", "tight")   # 70/8 = 8.75 GiB per chip + KV + XLA overhead
    est1 = rt.estimate_memory(spec, 4096, devices=2, accelerator="tpu")
    assert rt.fit(est1, [16 * rt.GIB] * 2)[0] == "no"               # two chips of the same pod do not


# --- model selection --------------------------------------------------------------------------------------------------
def test_choose_model_refuses_what_does_not_fit_and_names_alternatives() -> None:
    with pytest.raises(rt.InsufficientMemory) as ei:
        rt.choose_model("qwen2.5-coder-32b-q4", t4s(1), 8192)
    msg = str(ei.value)
    assert "does not fit" in msg and "qwen2.5-coder-7b-q4" in msg
    assert "weights alone are too large" in msg and "about 0 tokens" not in msg
    # a model whose weights fit but whose long context does not gets a concrete context suggestion instead
    with pytest.raises(rt.InsufficientMemory, match=r"lower the context \(about \d+ tokens would fit\)"):
        rt.choose_model("qwen2.5-coder-14b-q4", t4s(1), 131072)


def test_choose_model_substitutes_exactly_one_smaller_model_only_when_allowed() -> None:
    spec, est, note = rt.choose_model("qwen2.5-coder-32b-q4", t4s(1), 8192, allow_smaller=True)
    assert spec.weights_gib < rt.CATALOG["qwen2.5-coder-32b-q4"].weights_gib
    assert note.startswith("SUBSTITUTED") and spec.key in note
    # the largest one that fits was chosen, not the smallest
    larger = [m for m in rt.CATALOG.values() if m.fmt == "gguf" and spec.weights_gib < m.weights_gib < 19]
    assert larger and all(rt.fit(rt.estimate_memory(m, 8192), t4s(1).memories)[0] == "no" for m in larger)
    assert est.devices == 1


def test_choose_model_input_validation() -> None:
    with pytest.raises(rt.RuntimeCheckError, match="unknown model"):
        rt.choose_model("no-such-model", t4s(1), 4096)
    with pytest.raises(rt.InsufficientMemory, match="no GPU or TPU"):
        rt.choose_model("qwen2.5-coder-7b-q4", rt.Hardware(cpu_count=4), 4096)
    spec, _, note = rt.choose_model("qwen2.5-coder-14b-q4", t4s(1), 4096)
    assert spec.key == "qwen2.5-coder-14b-q4" and note.split(":")[0] in ("fits", "tight")


def test_largest_context_search_is_monotonic() -> None:
    spec = rt.CATALOG["qwen2.5-coder-14b-q4"]
    free = [T4 - 258 * rt.MIB]
    best = rt.largest_context_that_fits(spec, free, devices=1)
    assert best >= 4096
    assert rt.fit(rt.estimate_memory(spec, best, devices=1), free)[0] != "no"
    larger = [c for c in (2048, 4096, 8192, 16384, 32768, 65536, 131072) if c > best]
    if larger:
        assert rt.fit(rt.estimate_memory(spec, larger[0], devices=1), free)[0] == "no"


# --- hardware detection ---------------------------------------------------------------------------------------------------
def test_nvidia_smi_parsing_and_missing_driver() -> None:
    out = "Tesla T4, 15360, 15102, 7.5\nTesla T4, 15360, 15102, 7.5\n"
    g = rt.parse_nvidia_smi(out)
    assert len(g) == 2 and g[0].total_b == 15360 * rt.MIB and g[0].compute_cap == "7.5"
    assert rt.parse_nvidia_smi("garbage\n,,\nname, x, y\n") == []

    def missing(cmd: list[str]) -> str:
        raise FileNotFoundError("nvidia-smi")

    hw = rt.detect_hardware(runner=missing, env={}, accel_glob="/nonexistent/accel*")
    assert hw.accelerator == "cpu" and hw.gpus == [] and hw.tpu is None
    hw = rt.detect_hardware(runner=lambda c: out, env={}, accel_glob="/nonexistent/accel*")
    assert hw.accelerator == "gpu" and "Tesla T4" in hw.summary()


def test_tpu_markers_are_detected_without_importing_any_tpu_library(tmp_path: Path) -> None:
    (tmp_path / "accel0").write_text("")
    hw = rt.detect_hardware(runner=lambda c: (_ for _ in ()).throw(FileNotFoundError()),
                            env={"PJRT_DEVICE": "TPU"}, accel_glob=str(tmp_path / "accel*"))
    assert hw.accelerator == "tpu" and hw.tpu["markers"] == {"PJRT_DEVICE": "TPU"} and hw.tpu["device_nodes"] == 1


# --- GGUF header ---------------------------------------------------------------------------------------------------------------
def _gguf(path: Path, kvs: list[tuple[str, int, bytes]], version: int = 3) -> Path:
    def s(x: str) -> bytes:
        b = x.encode()
        return struct.pack("<Q", len(b)) + b

    body = b"".join(s(k) + struct.pack("<I", t) + v for k, t, v in kvs)
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", version, 0, len(kvs)) + body)
    return path


def _u32(n: int) -> bytes:
    return struct.pack("<I", n)


def _str(x: str) -> bytes:
    b = x.encode()
    return struct.pack("<Q", len(b)) + b


def test_gguf_header_reader_and_spec(tmp_path: Path) -> None:
    arr_str = _u32(8) + struct.pack("<Q", 3) + _str("a") + _str("bb") + _str("ccc")   # tokenizer-like string array
    arr_int = _u32(5) + struct.pack("<Q", 4) + struct.pack("<4i", 1, 2, 3, 4)
    f = _gguf(tmp_path / "m.gguf", [
        ("general.architecture", 8, _str("llama")), ("general.name", 8, _str("Tiny")),
        ("tokenizer.ggml.tokens", 9, arr_str), ("some.ints", 9, arr_int),
        ("llama.block_count", 4, _u32(24)), ("llama.attention.head_count", 4, _u32(32)),
        ("llama.attention.head_count_kv", 4, _u32(8)), ("llama.embedding_length", 4, _u32(2048)),
        ("llama.context_length", 4, _u32(8192)), ("general.file_type", 4, _u32(15)),
    ])
    h = rt.read_gguf_header(str(f))
    assert h["general.architecture"] == "llama" and h["llama.block_count"] == 24 and h["file_size"] == f.stat().st_size
    spec = rt.spec_from_gguf(h)
    assert (spec.layers, spec.kv_heads, spec.head_dim) == (24, 8, 64) and spec.verified


def test_gguf_reader_rejects_malformed_and_hostile_files(tmp_path: Path) -> None:
    bad = tmp_path / "bad.gguf"
    bad.write_bytes(b"NOPE" + b"\x00" * 64)
    with pytest.raises(rt.RuntimeCheckError, match="magic"):
        rt.read_gguf_header(str(bad))
    with pytest.raises(rt.RuntimeCheckError, match="implausible"):
        rt.read_gguf_header(str(_gguf(tmp_path / "many.gguf", [("a", 4, _u32(1))]) ), max_kv=0)
    huge_str = _gguf(tmp_path / "s.gguf", [("general.name", 8, struct.pack("<Q", 1 << 40))])
    with pytest.raises(rt.RuntimeCheckError, match="implausible"):
        rt.read_gguf_header(str(huge_str))
    huge_arr = _gguf(tmp_path / "a.gguf", [("x", 9, _u32(4) + struct.pack("<Q", 1 << 40))])
    with pytest.raises(rt.RuntimeCheckError, match="implausible"):
        rt.read_gguf_header(str(huge_arr))
    with pytest.raises(rt.RuntimeCheckError, match="architecture"):
        rt.spec_from_gguf(rt.read_gguf_header(str(_gguf(tmp_path / "n.gguf", [("general.name", 8, _str("x"))]))))
    trunc = tmp_path / "t.gguf"
    trunc.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, 5))
    with pytest.raises((rt.RuntimeCheckError, struct.error)):
        rt.read_gguf_header(str(trunc))


@pytest.mark.skipif(not REAL_GGUF.exists(), reason="the real development model is not present (see docs/rc3)")
def test_real_gguf_header_gives_the_architecture_llamacpp_reported() -> None:
    spec = rt.spec_from_gguf(rt.read_gguf_header(str(REAL_GGUF)))
    assert (spec.layers, spec.kv_heads, spec.head_dim) == (24, 32, 64)
    assert rt.estimate_memory(spec, 4096, devices=1).kv_b == 768 * rt.MIB     # the figure the server printed


# --- disk pre-flight -------------------------------------------------------------------------------------------------------
def test_disk_check(tmp_path: Path) -> None:
    rt.check_disk(str(tmp_path), 1024)
    with pytest.raises(rt.RuntimeCheckError, match="disk"):
        rt.check_disk(str(tmp_path), 10**18)


def test_model_formats_are_not_mixed_when_suggesting_alternatives() -> None:
    tpu = rt.Hardware(tpu={"markers": {}, "device_nodes": 2})
    with pytest.raises(rt.InsufficientMemory) as ei:
        rt.choose_model("qwen3-32b-bf16", tpu, 4096, devices=2)
    assert "-q4" not in str(ei.value)                    # GGUF models are not suggested for a vLLM/TPU runtime


# --- smoke test -------------------------------------------------------------------------------------------------------------------
def test_smoke_test_against_a_loopback_openai_server() -> None:
    with LiveServer(make_fake_inference("fake-coder", tokens=8)) as srv:
        res = rt.smoke_test(srv.url + "/v1", "fake-coder", timeout_s=30)
    assert res["events"] == 8 and res["text"].startswith("tok0") and res["total_s"] >= 0


def test_smoke_test_refuses_an_unusable_server() -> None:
    with LiveServer(make_fake_inference("fake-coder", fail=True)) as srv, pytest.raises(rt.RuntimeCheckError):
        rt.smoke_test(srv.url + "/v1", "fake-coder", timeout_s=30)
    with LiveServer(make_fake_inference("fake-coder", tokens=0)) as srv, pytest.raises(rt.RuntimeCheckError,
                                                                                    match="no text"):
        rt.smoke_test(srv.url + "/v1", "fake-coder", timeout_s=30)
    with pytest.raises(rt.RuntimeCheckError, match="did not answer"):
        rt.smoke_test("http://127.0.0.1:9/v1", "m", timeout_s=3)


@pytest.mark.parametrize(("lines", "why"), [
    (['{"choices":[{"delta":{"content":"one"}}]}'], "broke off"),
    (['{"choices":[{"delta":{"content":"one"}}]}', '{"choices":[{"del'], "cannot be read"),
    (['{"choices":[{"delta":{"reasoning_content":"hm"}}]}'], "no text"),
])
def test_smoke_test_does_not_pass_a_server_that_breaks_off(lines: list[str], why: str) -> None:
    with LiveServer(scripted(lines)) as srv, pytest.raises(rt.RuntimeCheckError, match=why):
        rt.smoke_test(srv.url + "/v1", "m", timeout_s=30)


def test_smoke_test_accepts_a_model_that_is_still_thinking() -> None:
    with LiveServer(scripted(['{"choices":[{"delta":{"reasoning_content":"hm"},"finish_reason":"length"}]}', "[DONE]"])) as srv:
        assert "thinking" in rt.smoke_test(srv.url + "/v1", "m", timeout_s=30)["text"]


# --- the catalogue --------------------------------------------------------------------------------------------------------------------
def test_the_catalogue_is_consistent() -> None:
    for key, m in rt.CATALOG.items():
        assert key == m.key and m.fmt == ("hf" if key.endswith("-bf16") else "gguf")
        if m.source:
            assert m.source[0].startswith("ai/") and len(m.source[1]) == 71 and m.max_context
    assert rt.CATALOG[rt.SMOKE_MODEL].source and rt.CATALOG[rt.SMOKE_MODEL].weights_gib < rt.CPU_LIMIT_GIB
    for fmt in ("gguf", "hf"):
        assert min((m for m in rt.CATALOG.values() if m.fmt == fmt and m.source), key=lambda m: m.weights_gib).weights_gib < 8


def test_names_of_the_same_model_are_recognised() -> None:
    for name in ("qwen3-coder-30b-a3b", "Qwen3-Coder-30B-A3B-Instruct", "Qwen/Qwen3-Coder-30B-A3B-Instruct", "qwen3-coder-30b-a3b-q4"):
        assert rt.match_model(name) == "qwen3-coder-30b-a3b-q4"
    assert rt.match_model("qwen3-4b", "hf") == "qwen3-4b-bf16" and rt.match_model("qwen3-4b") == "qwen3-4b-q4"
    for name in ("", "qwen3", "qwen3-coder", "q4", "gpt-4o", "qwen3-32b"):
        assert rt.match_model(name) == ""


def test_a_context_that_the_model_was_not_made_for_is_refused() -> None:
    with pytest.raises(rt.RuntimeCheckError, match="at most 8192"):
        rt.choose_model("smollm2-1.7b-q4", t4s(1), 16384)
    assert rt.choose_context(0, [100_000], rt.CATALOG["smollm2-1.7b-q4"]) == 8192
    assert rt.choose_context(0, [], rt.CATALOG["gpt-oss-20b-q4"]) == 8192 and rt.choose_context(4096, [9000], rt.CATALOG["gpt-oss-20b-q4"]) == 4096
