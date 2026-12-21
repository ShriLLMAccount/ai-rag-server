"""Runtime helpers for AIRAG notebook workers (Kaggle GPU/TPU, Colab, local boxes). Standard library only.

Everything here is hardware-independent except ``detect_hardware`` (which reads ``nvidia-smi`` / TPU markers) and is
unit-tested without any GPU. What is and is not verified:

* the **KV-cache formula** was checked against a real llama.cpp run (24 layers, 32 KV heads, head dim 64, 4096
  tokens -> 768 MiB reported by the server; 8192 tokens -> 1536 MiB);
* the **GGUF header reader** was run against real GGUF files;
* the **model catalogue** architecture numbers and approximate file sizes are taken from public model cards as
  remembered by the author - check them against the file you actually download (``read_gguf_header`` recomputes the
  estimate from the real file);
* the **per-GPU / per-chip overheads** are heuristics: no GPU or TPU was available to measure them.

An estimate that says "fits" is a prediction, not a guarantee. The notebooks refuse to start a model that the estimate
says does not fit, never download several large alternatives, and print every number they used.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import struct
import subprocess
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

GIB = 1024**3
MIB = 1024**2
KV_BYTES = {"f16": 2.0, "bf16": 2.0, "q8_0": 1.0625, "q4_0": 0.5625}  # bytes per element (ggml block sizes)


class RuntimeCheckError(Exception):
    """A pre-flight check failed. The message says what to change; nothing has been downloaded or started."""


class InsufficientMemory(RuntimeCheckError):
    pass


# ---------------------------------------------------------------------------------------------------------------
# Model catalogue (explicit choice only; nothing is chosen or downloaded implicitly)
# ---------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ModelSpec:
    key: str
    display: str
    total_params_b: float            # ALL parameters: this is what must fit in memory
    active_params_b: float | None    # mixture-of-experts: parameters used per token (speed), NOT memory
    layers: int
    kv_heads: int
    head_dim: int
    weights_gib: float               # approximate size of the recommended quantised file (verify the real file)
    quant: str
    licence: str
    notes: str = ""
    verified: bool = False           # True only if the numbers were checked against the real file/config
    fmt: str = "gguf"                # "gguf" (llama.cpp: GPUs) or "hf" (safetensors bf16: vLLM on TPU)


# Architecture numbers: public model cards / config.json as remembered by the author. UNVERIFIED until you check.
CATALOG: dict[str, ModelSpec] = {m.key: m for m in [
    ModelSpec("qwen2.5-coder-1.5b-q4", "Qwen2.5-Coder-1.5B-Instruct", 1.5, None, 28, 2, 128, 1.1, "Q4_K_M",
              "Apache-2.0", "smoke-test size; fits any accelerator"),
    ModelSpec("qwen2.5-coder-7b-q4", "Qwen2.5-Coder-7B-Instruct", 7.6, None, 28, 4, 128, 4.7, "Q4_K_M",
              "Apache-2.0", "fits one 16 GB GPU with room for context"),
    ModelSpec("qwen2.5-coder-14b-q4", "Qwen2.5-Coder-14B-Instruct", 14.8, None, 48, 8, 128, 9.0, "Q4_K_M",
              "Apache-2.0", "fits one 16 GB GPU at modest context"),
    ModelSpec("deepseek-coder-v2-lite-q4", "DeepSeek-Coder-V2-Lite-Instruct", 15.7, 2.4, 27, 16, 192, 10.4,
              "Q4_K_M", "DeepSeek licence (check use restrictions)",
              "MoE: 2.4B active parameters but ALL 15.7B must be stored. Uses compressed latent attention; the"
              " estimate here is the conservative uncompressed one"),
    ModelSpec("qwen3-coder-30b-a3b-q4", "Qwen3-Coder-30B-A3B-Instruct", 30.5, 3.3, 48, 4, 128, 18.6, "Q4_K_M",
              "Apache-2.0", "MoE: 3.3B active parameters but ALL 30.5B must be stored (~18-19 GB at Q4)"),
    ModelSpec("qwen2.5-coder-32b-q4", "Qwen2.5-Coder-32B-Instruct", 32.8, None, 64, 8, 128, 19.9, "Q4_K_M",
              "Apache-2.0", "dense: all 32.8B parameters are used per token (slow on T4-class GPUs)"),
    # bf16 safetensors for vLLM on TPU (experimental). Size = parameters x 2 bytes.
    ModelSpec("qwen2.5-coder-7b-bf16", "Qwen2.5-Coder-7B-Instruct (bf16)", 7.6, None, 28, 4, 128, 14.2, "bf16",
              "Apache-2.0", "TPU smoke-test size", fmt="hf"),
    ModelSpec("qwen2.5-coder-14b-bf16", "Qwen2.5-Coder-14B-Instruct (bf16)", 14.8, None, 48, 8, 128, 27.6, "bf16",
              "Apache-2.0", "", fmt="hf"),
    ModelSpec("qwen2.5-32b-bf16", "Qwen2.5-32B-Instruct (bf16)", 32.8, None, 64, 8, 128, 61.1, "bf16",
              "Apache-2.0", "general-purpose 32B; 8 KV heads divide evenly over 8 chips", fmt="hf"),
]}


# ---------------------------------------------------------------------------------------------------------------
# Hardware
# ---------------------------------------------------------------------------------------------------------------
@dataclass
class Gpu:
    name: str
    total_b: int
    free_b: int
    compute_cap: str = ""


@dataclass
class Hardware:
    gpus: list[Gpu] = field(default_factory=list)
    tpu: dict[str, Any] | None = None
    cpu_count: int = 0
    ram_b: int = 0
    disk_free_b: int = 0

    @property
    def accelerator(self) -> str:
        return "tpu" if self.tpu else ("gpu" if self.gpus else "cpu")

    def summary(self) -> str:
        parts = [f"cpu={self.cpu_count} cores", f"ram={self.ram_b / GIB:.1f} GiB", f"disk_free={self.disk_free_b / GIB:.0f} GiB"]
        for i, g in enumerate(self.gpus):
            parts.append(f"gpu{i}={g.name} {g.total_b / GIB:.1f} GiB (free {g.free_b / GIB:.1f}, sm {g.compute_cap or '?'})")
        if self.tpu:
            parts.append(f"tpu={self.tpu}")
        return "; ".join(parts)


def _default_runner(cmd: list[str]) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=True).stdout


def parse_nvidia_smi(text: str) -> list[Gpu]:
    """Parse ``nvidia-smi --query-gpu=name,memory.total,memory.free,compute_cap --format=csv,noheader,nounits``."""
    gpus = []
    for line in text.strip().splitlines():
        cols = [c.strip() for c in line.split(",")]
        if len(cols) < 3:
            continue
        try:
            total, free = int(float(cols[1])) * MIB, int(float(cols[2])) * MIB
        except ValueError:
            continue
        gpus.append(Gpu(cols[0], total, free, cols[3] if len(cols) > 3 else ""))
    return gpus


def detect_hardware(runner: Callable[[list[str]], str] = _default_runner, env: dict[str, str] | None = None,
                    accel_glob: str = "/dev/accel*") -> Hardware:
    """Best-effort detection. Any failure means "not detected", never an exception."""
    env = dict(os.environ) if env is None else env
    hw = Hardware(cpu_count=os.cpu_count() or 0)
    try:
        for line in open("/proc/meminfo", encoding="utf-8"):
            if line.startswith("MemTotal:"):
                hw.ram_b = int(line.split()[1]) * 1024
                break
    except OSError:
        pass
    try:
        hw.disk_free_b = shutil.disk_usage(".").free
    except OSError:
        pass
    try:
        hw.gpus = parse_nvidia_smi(runner(["nvidia-smi", "--query-gpu=name,memory.total,memory.free,compute_cap",
                                           "--format=csv,noheader,nounits"]))
    except (OSError, subprocess.SubprocessError, ValueError):
        hw.gpus = []
    markers = {k: env[k] for k in ("TPU_NAME", "COLAB_TPU_ADDR", "PJRT_DEVICE", "TPU_ACCELERATOR_TYPE") if env.get(k)}
    devices = sorted(glob.glob(accel_glob))
    if markers or devices:
        hw.tpu = {"markers": markers, "device_nodes": len(devices)}
    return hw


# ---------------------------------------------------------------------------------------------------------------
# Memory estimation
# ---------------------------------------------------------------------------------------------------------------
def kv_bytes_per_token(layers: int, kv_heads: int, head_dim: int, kv_type: str = "f16") -> float:
    """K and V, every layer: ``2 * layers * kv_heads * head_dim * bytes``. Verified against a real llama.cpp run."""
    return 2 * layers * kv_heads * head_dim * KV_BYTES[kv_type]


@dataclass
class Estimate:
    weights_b: float
    kv_b: float
    overhead_b: float
    per_device_b: float
    devices: int
    kv_replication: float
    notes: list[str]

    @property
    def total_b(self) -> float:
        return self.weights_b + self.kv_b + self.overhead_b

    def table(self) -> str:
        return (f"weights {self.weights_b / GIB:.1f} GiB + KV cache {self.kv_b / GIB:.2f} GiB + runtime overhead "
                f"{self.overhead_b / GIB:.1f} GiB = {self.total_b / GIB:.1f} GiB total; about "
                f"{self.per_device_b / GIB:.1f} GiB on each of {self.devices} device(s)")


def estimate_memory(spec: ModelSpec | dict[str, Any], ctx: int, *, devices: int = 1, parallel: int = 1,
                    kv_type: str = "f16", accelerator: str = "gpu") -> Estimate:
    """Predict memory use. Sharding is explicit: KV heads cannot be split across more devices than there are heads
    (extra devices then each hold a replica), which is why 8 chips do not give 8x the KV room for an 8-head model."""
    s = spec if isinstance(spec, ModelSpec) else ModelSpec(**spec)
    devices = max(1, devices)
    weights = s.weights_gib * GIB
    kv_total = kv_bytes_per_token(s.layers, s.kv_heads, s.head_dim, kv_type) * ctx * max(1, parallel)
    notes = [f"KV cache {kv_bytes_per_token(s.layers, s.kv_heads, s.head_dim, kv_type) / 1024:.0f} KiB per token"]
    if accelerator == "tpu":
        shards = min(devices, s.kv_heads)
        replication = devices / shards if shards else 1.0
        kv_per_dev = kv_total / shards
        overhead_dev = 2.0 * GIB + 0.05 * weights / devices          # XLA workspace + compilation buffers (heuristic)
        notes.append("TPU: weights sharded over all chips; KV heads over min(chips, kv_heads)"
                     + (f"; chips beyond {s.kv_heads} KV heads hold REPLICAS (x{replication:.1f})" if replication > 1 else ""))
    else:
        replication = 1.0
        kv_per_dev = kv_total / devices                               # llama.cpp splits layers (and their KV) evenly
        overhead_dev = 1.0 * GIB + 0.03 * weights / devices           # CUDA context + compute buffers (heuristic)
    per_dev = weights / devices + kv_per_dev + overhead_dev
    notes.append("overheads are heuristics (no accelerator was available to measure them)")
    return Estimate(weights, kv_total, overhead_dev * devices, per_dev, devices, replication, notes)


def fit(est: Estimate, device_free_b: list[int], headroom: float = 0.92) -> tuple[str, str]:
    """('fits' | 'tight' | 'no', explanation) against the *free* memory of each device."""
    if not device_free_b:
        return "no", "no accelerator memory was detected"
    budget = min(device_free_b[:est.devices]) * headroom if len(device_free_b) >= est.devices else 0
    if budget <= 0:
        return "no", f"the plan needs {est.devices} device(s) but only {len(device_free_b)} were detected"
    if est.per_device_b > budget:
        return "no", (f"needs about {est.per_device_b / GIB:.1f} GiB per device but only {budget / GIB:.1f} GiB is"
                      " usable (92 % of the smallest device's free memory)")
    if est.per_device_b > 0.85 * budget:
        return "tight", f"needs {est.per_device_b / GIB:.1f} of {budget / GIB:.1f} GiB per device: little headroom"
    return "fits", f"needs {est.per_device_b / GIB:.1f} of {budget / GIB:.1f} GiB per device"


def largest_context_that_fits(spec: ModelSpec, device_free_b: list[int], *, devices: int, kv_type: str = "f16",
                              accelerator: str = "gpu", candidates: tuple[int, ...] = (2048, 4096, 8192, 16384,
                                                                                         32768, 65536, 131072)) -> int:
    best = 0
    for c in candidates:
        if fit(estimate_memory(spec, c, devices=devices, kv_type=kv_type, accelerator=accelerator),
               device_free_b)[0] != "no":
            best = c
    return best


def choose_model(requested: str, hw: Hardware, ctx: int, *, devices: int | None = None, kv_type: str = "f16",
                 allow_smaller: bool = False) -> tuple[ModelSpec, Estimate, str]:
    """Return the requested model if it fits. If not, raise with the list of smaller models that WOULD fit.

    With ``allow_smaller=True`` exactly one model - the largest catalogue entry that fits - is substituted; the caller
    must announce it. Nothing is downloaded here and several large models are never fetched "to see what works".
    """
    if requested not in CATALOG:
        raise RuntimeCheckError(f"unknown model {requested!r}; choose one of: {', '.join(CATALOG)}")
    acc = hw.accelerator
    if acc == "cpu":
        raise InsufficientMemory("no GPU or TPU was detected; this notebook needs an accelerator runtime")
    free = [g.free_b for g in hw.gpus] if acc == "gpu" else [16 * GIB] * int((hw.tpu or {}).get("device_nodes") or 8)
    n = devices or len(free)
    spec = CATALOG[requested]
    est = estimate_memory(spec, ctx, devices=n, kv_type=kv_type, accelerator=acc)
    verdict, why = fit(est, free)
    if verdict != "no":
        return spec, est, f"{verdict}: {why}"
    smaller = []
    for cand in sorted(CATALOG.values(), key=lambda m: -m.weights_gib):
        if cand.key == requested or cand.weights_gib >= spec.weights_gib or cand.fmt != spec.fmt:
            continue
        if fit(estimate_memory(cand, ctx, devices=n, kv_type=kv_type, accelerator=acc), free)[0] != "no":
            smaller.append(cand)
    if not allow_smaller or not smaller:
        best = largest_context_that_fits(spec, free, devices=n, kv_type=kv_type, accelerator=acc)
        hint = (f"or lower the context (about {best} tokens would fit), or quantise the KV cache" if best
                else "no context length makes this model fit here: the weights alone are too large")
        raise InsufficientMemory(
            f"{spec.display} does not fit at context {ctx}: {why}. "
            + (f"Smaller models that would fit: {', '.join(m.key for m in smaller)}; {hint}." if smaller
               else f"No smaller catalogue model fits this runtime; {hint}."))
    sub = smaller[0]
    est2 = estimate_memory(sub, ctx, devices=n, kv_type=kv_type, accelerator=acc)
    return sub, est2, f"SUBSTITUTED {sub.key} for {requested} (ALLOW_SMALLER_FALLBACK): {fit(est2, free)[1]}"


# ---------------------------------------------------------------------------------------------------------------
# GGUF header: read the real architecture numbers from the file you downloaded
# ---------------------------------------------------------------------------------------------------------------
_GGUF_SCALARS = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
_WANT = re.compile(r"^(general\.(architecture|name|file_type|size_label|license)|.*\.(block_count|context_length|"
                   r"embedding_length|head_count|head_count_kv|attention\.key_length|attention\.value_length|"
                   r"expert_count|expert_used_count))$")


def read_gguf_header(path: str, max_kv: int = 100_000) -> dict[str, Any]:
    """Minimal GGUF v2/v3 metadata reader (no tensors are read). Raises ``RuntimeCheckError`` on a malformed file."""
    out: dict[str, Any] = {"file_size": os.path.getsize(path)}
    with open(path, "rb") as fh:
        if fh.read(4) != b"GGUF":
            raise RuntimeCheckError("not a GGUF file (bad magic)")
        version, _tensors, kv_count = struct.unpack("<IQQ", fh.read(20))
        if version not in (2, 3) or kv_count > max_kv:
            raise RuntimeCheckError(f"unsupported or implausible GGUF header (version {version}, {kv_count} entries)")

        def read_str() -> str:
            (n,) = struct.unpack("<Q", fh.read(8))
            if n > 1 << 20:
                raise RuntimeCheckError("implausible string length in GGUF header")
            return fh.read(n).decode("utf-8", "replace")

        def read_value(t: int) -> Any:
            if t in _GGUF_SCALARS:
                fmt = _GGUF_SCALARS[t]
                return struct.unpack(fmt, fh.read(struct.calcsize(fmt)))[0]
            if t == 8:
                return read_str()
            if t == 9:
                (et,) = struct.unpack("<I", fh.read(4))
                (n,) = struct.unpack("<Q", fh.read(8))
                if n > 10_000_000:
                    raise RuntimeCheckError("implausible array length in GGUF header")
                if et in _GGUF_SCALARS:
                    fh.seek(n * struct.calcsize(_GGUF_SCALARS[et]), 1)
                    return None
                for _ in range(n):
                    read_value(et)
                return None
            raise RuntimeCheckError(f"unknown GGUF value type {t}")

        for _ in range(kv_count):
            key = read_str()
            (t,) = struct.unpack("<I", fh.read(4))
            val = read_value(t)
            if val is not None and _WANT.match(key):
                out[key] = val
    return out


def spec_from_gguf(header: dict[str, Any]) -> ModelSpec:
    """Build the numbers the estimate needs from the *real* file (architecture, layers, KV heads, head size, size)."""
    arch = str(header.get("general.architecture", ""))

    def g(suffix: str) -> Any:
        return header.get(f"{arch}.{suffix}")

    layers, heads = g("block_count"), g("attention.head_count")
    kv = g("attention.head_count_kv") or heads
    if isinstance(kv, list):  # some architectures store one value per layer
        kv = max(kv) if kv else None
    emb = g("embedding_length")
    head_dim = g("attention.key_length") or ((emb // heads) if emb and heads else None)
    if not all(isinstance(x, int) and x > 0 for x in (layers, kv, head_dim)):
        raise RuntimeCheckError("the GGUF file does not carry the architecture fields needed for an estimate")
    return ModelSpec(key="gguf-file", display=str(header.get("general.name", "gguf")), total_params_b=0.0,
                     active_params_b=None, layers=layers, kv_heads=kv, head_dim=head_dim,
                     weights_gib=header["file_size"] / GIB, quant=str(header.get("general.file_type", "?")),
                     licence=str(header.get("general.license", "unknown")), verified=True)


# ---------------------------------------------------------------------------------------------------------------
# Supply-chain checks
# ---------------------------------------------------------------------------------------------------------------
def check_disk(path: str, need_b: float, margin: float = 1.15) -> None:
    free = shutil.disk_usage(path).free
    if free < need_b * margin:
        raise RuntimeCheckError(f"not enough disk: need about {need_b * margin / GIB:.0f} GiB, {free / GIB:.0f} GiB free")


# ---------------------------------------------------------------------------------------------------------------
# Local smoke test (before any job is accepted)
# ---------------------------------------------------------------------------------------------------------------
def smoke_test(base_url: str, model: str, *, api_key: str = "", prompt: str = "Count from 1 to 5 using digits.",
               timeout_s: float = 600.0) -> dict[str, Any]:
    """One streamed request to the LOCAL server. Returns timings; raises ``RuntimeCheckError`` with the reason if the
    model produced no text. First-request compilation (TPU/XLA) can take minutes: ``timeout_s`` is deliberately long."""
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 32,
                       "temperature": 0, "stream": True}).encode()
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions", data=body, headers=headers)
    t0 = time.monotonic()
    first: float | None = None
    deltas, text = 0, ""
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                try:
                    delta = json.loads(line[5:])["choices"][0]["delta"].get("content") or ""
                except (ValueError, KeyError, IndexError, TypeError):
                    continue
                if delta:
                    first = first if first is not None else time.monotonic() - t0
                    deltas += 1
                    text += delta
    except OSError as exc:
        raise RuntimeCheckError(f"the local inference server did not answer the smoke test: {exc}") from exc
    if not text.strip():
        raise RuntimeCheckError("the local inference server answered but produced no text; do not register this worker")
    total = time.monotonic() - t0
    return {"text": text.strip()[:80], "events": deltas, "first_token_s": round(first or 0, 2),
            "total_s": round(total, 2), "approx_tokens_per_s": round(deltas / max(total - (first or 0), 1e-6), 1)}
