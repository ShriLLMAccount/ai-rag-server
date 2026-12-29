"""Runtime helpers for AIRAG notebooks (Kaggle GPU/TPU, Colab, local boxes). Standard library only.

What is and is not verified:

* the **KV-cache formula** was checked against real llama.cpp runs (24 layers, 32 KV heads, head dim 64, 4096 tokens ->
  768 MiB reported by the server; 8192 tokens -> 1536 MiB);
* the numbers of catalogue entries with a ``source`` were read from the published files themselves on 2026-12-29 (size from
  the registry, architecture from the file's own header). Entries without one are from public model cards, from memory;
* download, checksum, build and start were run for real on a computer **without** an accelerator (docs/rc8/COLAB.md);
* the **per-GPU / per-chip overheads** are heuristics: no GPU or TPU was available to measure them, and nothing here was ever
  run on Kaggle or Colab.

An estimate that says "fits" is a prediction, not a guarantee. A model that does not fit by the estimate is refused before
anything is downloaded, and every number that was used is printed.
"""

from __future__ import annotations

import contextlib
import errno
import glob
import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import socket
import struct
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

GIB = 1024**3
MIB = 1024**2
KV_BYTES = {"f16": 2.0, "bf16": 2.0, "q8_0": 1.0625, "q4_0": 0.5625}  # bytes per element (ggml block sizes)


TPU_CHIP_B = 16 * GIB  # of a v5e chip, until the chips themselves are asked
CPU_LIMIT_GIB = 3.0    # larger models are not worth trying without an accelerator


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
    fmt: str = "gguf"                # "gguf" (llama.cpp: GPU or CPU) or "hf" (safetensors bf16: vLLM on TPU)
    # (repository, digest of its manifest) on Docker Hub, which needs no account. The digest pins the manifest, and that pins
    # every file. Without a source the notebook asks for one of your own (HF_REPO, HF_FILE, HF_REVISION).
    source: tuple[str, str] | None = None
    max_context: int = 0             # what the file says the model was made for; 0: not known


SMOKE_MODEL = "smollm2-1.7b-q4"
CATALOG: dict[str, ModelSpec] = {m.key: m for m in [
    # Read from the published files on 2026-12-29.
    ModelSpec("smollm2-1.7b-q4", "SmolLM2-1.7B-Instruct", 1.7, None, 24, 32, 64, 1055609504 / GIB, "Q4_K_M", "Apache-2.0",
              "for the first try: shows that everything works, answers are weak", True, max_context=8192,
              source=("ai/smollm2", "sha256:20fce676b62947b18caacd168fb444affd4d6759ad9418a3d9107782bdc77d23")),
    ModelSpec("qwen3-4b-q4", "Qwen3-4B-Instruct-2507", 4.0, None, 36, 8, 128, 2497281120 / GIB, "Q4_K_M", "Apache-2.0",
              "small and general; fits any GPU of 6 GB", True, max_context=262144,
              source=("ai/qwen3", "sha256:8cd2927dc3a33531aa57f2479e2dcfb16e3bf53e31de561a612fcbc3cf6a6893")),
    ModelSpec("granite-4.2-8b-q4", "Granite 4.2 8B", 8.0, None, 40, 8, 128, 5347917952 / GIB, "Q4_K_M", "Apache-2.0",
              "one 16 GB GPU with a long context", True, max_context=131072,
              source=("ai/granite4.2", "sha256:43ac463eae5e6261ee2c22554f93de92fe0a90d77c0255cec92e2146ea627da2")),
    ModelSpec("gpt-oss-20b-q4", "gpt-oss-20b", 20.9, 3.6, 24, 8, 64, 11624759488 / GIB, "Q4_K_M", "Apache-2.0",
              "mixture of experts; nearly fills one 16 GB GPU, comfortable on two", True, max_context=131072,
              source=("ai/gpt-oss", "sha256:6af6d09c5570a0130ad68fb78027ab78fc1705742eedfcf27a0c52807862c55d")),
    ModelSpec("devstral-small-2-24b-q4", "Devstral-Small-2-24B-Instruct-2512", 24.0, None, 40, 8, 128, 14334446752 / GIB, "Q4_K_M",
              "Apache-2.0", "made for coding agents; dense: every weight is read for every token; needs two 16 GB GPUs", True,
              max_context=393216, source=("ai/devstral-small-2", "sha256:0bbe737e07eb41f42daa16904a4def8922884a22269801d2707c4c1cca711c20")),
    ModelSpec("qwen3-coder-30b-a3b-q4", "Qwen3-Coder-30B-A3B-Instruct", 30.5, 3.3, 48, 4, 128, 18556689568 / GIB, "Q4_K_M", "Apache-2.0",
              "mixture of experts: 3.3B parameters work on a token, but ALL 30.5B must be stored; needs two 16 GB GPUs", True,
              max_context=262144, source=("ai/qwen3-coder", "sha256:69e23c1bad6893adf5e80a41b14151d7cb8cdd0bb5498248ca91fb99dfabc68b")),
    # From public model cards, from memory. UNVERIFIED until you check; the notebook needs your own source for them.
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
    ModelSpec("qwen2.5-coder-32b-q4", "Qwen2.5-Coder-32B-Instruct", 32.8, None, 64, 8, 128, 19.9, "Q4_K_M",
              "Apache-2.0", "dense: all 32.8B parameters are used per token (slow on T4-class GPUs)"),
    # Unquantised, for vLLM on TPU (experimental). The first and the last two are of families that the project's own support
    # matrix lists as passing (vllm-tpu 0.35.0, read 2026-12-29); nothing is known about them on Kaggle.
    ModelSpec("qwen3-4b-bf16", "Qwen3-4B-Instruct-2507 (bf16)", 4.0, None, 36, 8, 128, 8044982000 / GIB, "bf16", "Apache-2.0",
              "for the first try on a TPU", True, "hf", max_context=262144,
              source=("ai/qwen3", "sha256:e0edd05f8d067831fc1b70064ab4aa254ba7817fe9da187040693cb2c8b39599")),
    ModelSpec("qwen3-30b-a3b-bf16", "Qwen3-30B-A3B-Instruct-2507 (bf16)", 30.5, 3.3, 48, 4, 128, 61066575656 / GIB, "bf16", "Apache-2.0",
              "mixture of experts; 4 KV heads on 8 chips means that each is held twice", False, "hf", max_context=262144,
              source=("ai/qwen3", "sha256:2e26017d594f5c589057822485ed43446b238d3161798c4daea5f5bf670c3c47")),
    ModelSpec("qwen3-32b-bf16", "Qwen3-32B (bf16)", 32.8, None, 64, 8, 128, 65524328560 / GIB, "bf16", "Apache-2.0",
              "general-purpose; 8 KV heads divide evenly over 8 chips", True, "hf", max_context=40960,
              source=("ai/qwen3", "sha256:220b62b1e1669bce2e9acf50f2f3202da292eb201721f41c94348f4e907cf90e")),
    ModelSpec("qwen2.5-coder-7b-bf16", "Qwen2.5-Coder-7B-Instruct (bf16)", 7.6, None, 28, 4, 128, 14.2, "bf16",
              "Apache-2.0", "", fmt="hf"),
    ModelSpec("qwen2.5-coder-14b-bf16", "Qwen2.5-Coder-14B-Instruct (bf16)", 14.8, None, 48, 8, 128, 27.6, "bf16",
              "Apache-2.0", "", fmt="hf"),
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
    ram_free_b: int = 0

    @property
    def memories(self) -> list[int]:
        """Free memory of every device that can hold a model. Two GPUs are two memories, never one of twice the size."""
        if self.tpu:
            return [int(b) for b in self.tpu.get("chip_bytes") or []] or [TPU_CHIP_B] * int(self.tpu.get("device_nodes") or 8)
        return [g.free_b for g in self.gpus] or ([int(self.ram_free_b * 0.8)] if self.ram_free_b else [])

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
                    accel_glob: str = "/dev/accel*", vfio_glob: str = "/dev/vfio/*") -> Hardware:
    """Best-effort detection. Any failure means "not detected", never an exception."""
    env = dict(os.environ) if env is None else env
    hw = Hardware(cpu_count=os.cpu_count() or 0)
    try:
        with open("/proc/meminfo", encoding="utf-8") as fh:
            sizes = {line.split(":")[0]: int(line.split()[1]) * 1024 for line in fh if line.startswith("Mem")}
        hw.ram_b, hw.ram_free_b = sizes.get("MemTotal", 0), sizes.get("MemAvailable", 0)
    except OSError:
        pass
    try:
        hw.disk_free_b = shutil.disk_usage(".").free
    except OSError:
        pass
    try:
        hw.gpus = parse_nvidia_smi(runner(["nvidia-smi", "--query-gpu=name,memory.total,memory.free,compute_cap",
                                           "--format=csv,noheader,nounits"]))
    except (OSError, subprocess.SubprocessError, ValueError):  # no GPU, or no driver for it
        hw.gpus = []
    markers = {k: env[k] for k in ("TPU_NAME", "COLAB_TPU_ADDR", "PJRT_DEVICE", "TPU_ACCELERATOR_TYPE") if env.get(k)}
    devices = sorted(glob.glob(accel_glob)) or [p for p in glob.glob(vfio_glob) if p.rsplit("/", 1)[-1].isdigit() and not hw.gpus]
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
    elif accelerator == "cpu":
        replication, kv_per_dev = 1.0, kv_total / devices
        overhead_dev = 0.5 * GIB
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
        if spec.max_context and c > spec.max_context:
            break
        if fit(estimate_memory(spec, c, devices=devices, kv_type=kv_type, accelerator=accelerator),
               device_free_b)[0] != "no":
            best = c
    return best


def choose_model(requested: str, hw: Hardware, ctx: int, *, devices: int | None = None, kv_type: str = "f16",
                 allow_smaller: bool = False, allow_cpu: bool = False) -> tuple[ModelSpec, Estimate, str]:
    """Return the requested model if it fits. If not, raise with the list of smaller models that WOULD fit.

    With ``allow_smaller=True`` exactly one model - the largest catalogue entry that fits - is substituted; the caller
    must announce it. Nothing is downloaded here and several large models are never fetched "to see what works".
    """
    if requested not in CATALOG:
        raise RuntimeCheckError(f"unknown model {requested!r}; choose one of: {', '.join(CATALOG)}")
    acc = hw.accelerator
    if acc == "cpu" and not allow_cpu:
        raise InsufficientMemory("no GPU or TPU was detected; choose an accelerator for this session, or allow the processor"
                                 " (slow, but enough to try everything with the smallest model)")
    free = hw.memories
    n = devices or len(free)
    spec = CATALOG[requested]
    if (spec.fmt == "hf") != (acc == "tpu"):
        raise RuntimeCheckError(f"{requested} is {'for TPUs' if spec.fmt == 'hf' else 'not for TPUs'}; this session has: {acc}. Choose one of: "
                                + ", ".join(m.key for m in CATALOG.values() if (m.fmt == "hf") == (acc == "tpu")))
    if spec.max_context and ctx > spec.max_context:
        raise RuntimeCheckError(f"{spec.display} was made for at most {spec.max_context} tokens, not for {ctx}")
    too_slow = acc == "cpu" and spec.weights_gib > CPU_LIMIT_GIB
    if too_slow and not allow_smaller:
        raise InsufficientMemory(f"{spec.display} on the processor alone would take hours. Choose a GPU for this session, or one of: "
                                 + ", ".join(m.key for m in CATALOG.values() if m.fmt == "gguf" and m.weights_gib <= CPU_LIMIT_GIB))
    est = estimate_memory(spec, ctx, devices=n, kv_type=kv_type, accelerator=acc)
    verdict, why = fit(est, free)
    if acc == "gpu" and n > 1 and devices is None:
        # One GPU is enough: what is not split needs no traffic between the two.
        one = estimate_memory(spec, ctx, devices=1, kv_type=kv_type)
        if fit(one, [max(free)])[0] == "fits":
            return spec, one, f"fits: {fit(one, [max(free)])[1]} (one GPU is enough)"
    if too_slow:
        verdict, why = "no", "on the processor alone it would take hours"
    if verdict != "no":
        return spec, est, f"{verdict}: {why}"
    smaller, others = [], []   # what can be fetched without further settings, and what needs a source of one's own
    for cand in sorted(CATALOG.values(), key=lambda m: -m.weights_gib):
        if cand.key == requested or cand.weights_gib >= spec.weights_gib or cand.fmt != spec.fmt \
                or acc == "cpu" and cand.weights_gib > CPU_LIMIT_GIB or cand.max_context and ctx > cand.max_context:
            continue
        if fit(estimate_memory(cand, ctx, devices=n, kv_type=kv_type, accelerator=acc), free)[0] != "no":
            (smaller if cand.source else others).append(cand)
    if not allow_smaller or not smaller:
        best = largest_context_that_fits(spec, free, devices=n, kv_type=kv_type, accelerator=acc)
        hint = (f"or lower the context (about {best} tokens would fit), or quantise the KV cache" if best
                else "no context length makes this model fit here: the weights alone are too large")
        raise InsufficientMemory(
            f"{spec.display} does not fit at context {ctx}: {why}. "
            + (f"Smaller models that would fit: {', '.join(m.key for m in smaller)}"
               + (f"; with a source of your own (HF_REPO ...): {', '.join(m.key for m in others)}" if others and spec.fmt == "gguf" else "") + f"; {hint}."
               if smaller or others and spec.fmt == "gguf"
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


def choose_context(wanted: int, needs: list[int], spec: ModelSpec) -> int:
    """The context length: what the settings say, else enough for the largest job, in steps of 4096, at least 8192."""
    if wanted:
        return int(wanted)
    ctx = max(8192, -(-max(needs, default=0) // 4096) * 4096)
    return min(ctx, spec.max_context) if spec.max_context else ctx


NO_INTERNET = "On Kaggle, internet access has to be switched on in the settings of the notebook"
REGISTRY, AUTH = "https://registry-1.docker.io/v2", "https://auth.docker.io/token"
_ACCEPT = "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"


class _NoCredentialsElsewhere(urllib.request.HTTPRedirectHandler):
    """The registry sends us to a storage host for the files. The token is for the registry alone."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            if not newurl.startswith("https://") and not req.full_url.startswith("http://127.0.0.1"):
                raise RuntimeCheckError("the registry redirected to an address without https")
            if urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
                new.remove_header("Authorization")
        return new


class ModelDownload:
    """Fetches the files of one catalogue entry. Every byte is checked against the digest in this file; what does not match is
    deleted. A download that broke off goes on where it stopped."""

    def __init__(self, repo: str, digest: str, *, registry: str = REGISTRY, auth: str = AUTH, log: Callable[[str], None] = print) -> None:
        self.repo, self.digest, self.registry, self.auth, self.log = repo, digest, registry, auth, log
        self._open = urllib.request.build_opener(_NoCredentialsElsewhere()).open

    def _get(self, path: str, **headers: str) -> Any:
        q = urllib.parse.urlencode({"service": "registry.docker.io", "scope": f"repository:{self.repo}:pull"})
        try:
            with self._open(f"{self.auth}?{q}", timeout=60) as r:
                token = json.load(r)["token"]  # valid for minutes, so each file gets a new one
            req = urllib.request.Request(f"{self.registry}/{self.repo}/{path}", headers={"Authorization": f"Bearer {token}", **headers})
            return self._open(req, timeout=120)
        except urllib.error.HTTPError as exc:
            more = {429: "too many downloads from this address; wait an hour, or give your own source (HF_REPO)",
                    404: "it is no longer published; choose another model or give your own source (HF_REPO)"}.get(exc.code, "")
            raise RuntimeCheckError(f"the model registry answered HTTP {exc.code}{': ' + more if more else ''}") from exc
        except OSError as exc:
            raise RuntimeCheckError(f"the model registry cannot be reached ({exc}). {NO_INTERNET}") from exc

    def files(self) -> list[tuple[str, str, int]]:
        """``(name, sha256, size)`` of what the model needs."""
        with self._get(f"manifests/{self.digest}", Accept=_ACCEPT) as r:
            raw = r.read(4 << 20)
        if "sha256:" + hashlib.sha256(raw).hexdigest() != self.digest:
            raise RuntimeCheckError("the registry sent another manifest than the pinned one")
        out = []
        for layer in json.loads(raw)["layers"]:
            name = str((layer.get("annotations") or {}).get("org.cncf.model.filepath") or "")
            if ".doc." in layer["mediaType"] or name.startswith("mmproj") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}", name):
                continue
            out.append((name, str(layer["digest"]), int(layer["size"])))
        if not out:
            raise RuntimeCheckError("the manifest names no model files")
        return out

    def fetch(self, folder: str) -> list[str]:
        os.makedirs(folder, exist_ok=True)
        files = self.files()
        have = sum(os.path.getsize(p) for n, _, _ in files for p in (f"{folder}/{n}", f"{folder}/{n}.part") if os.path.exists(p))
        check_disk(folder, sum(size for _, _, size in files) - have)
        return [self._fetch_one(f"{folder}/{name}", digest, size) for name, digest, size in files]

    def _fetch_one(self, path: str, digest: str, size: int) -> str:
        part = path + ".part"
        if os.path.exists(path):
            verify_file(path, digest)
            return path
        t0, said, attempt = time.monotonic(), 0.0, 0
        while (done := os.path.getsize(part) if os.path.exists(part) else 0) < size:
            if attempt >= 4:
                raise RuntimeCheckError(f"the download broke off again and again at {done / GIB:.2f} of {size / GIB:.2f} GiB. Run this cell"
                                        " again: it goes on from there")
            try:
                with self._get(f"blobs/{digest}", **({"Range": f"bytes={done}-"} if done else {})) as r, \
                        open(part, "ab" if r.status == 206 else "wb") as fh:
                    while block := r.read(1 << 22):
                        fh.write(block)
                        if time.monotonic() - said > 15:
                            said = time.monotonic()
                            self.log(f"  {os.path.basename(path)}: {fh.tell() / GIB:.1f} of {size / GIB:.1f} GiB")
            except (OSError, http.client.HTTPException) as exc:
                if getattr(exc, "errno", None) in (errno.ENOSPC, errno.EDQUOT):
                    raise RuntimeCheckError("the disk of this session is full. Delete files that you do not need, or choose a smaller"
                                            " model; the part that has arrived is kept") from exc
                self.log(f"  connection lost ({type(exc).__name__}); trying again")
                time.sleep(2 ** attempt)
            attempt = 0 if os.path.exists(part) and os.path.getsize(part) > done + size // 100 else attempt + 1
        verify_file(part, digest)
        os.replace(part, path)
        self.log(f"  {os.path.basename(path)}: {size / GIB:.2f} GiB in {time.monotonic() - t0:.0f} s, checksum right")
        return path


def verify_file(path: str, digest: str) -> None:
    """Deletes the file and raises if it is not the one that ``digest`` (``sha256:…``) names."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while block := fh.read(1 << 24):
            h.update(block)
    if h.hexdigest() != digest.removeprefix("sha256:").lower():
        os.remove(path)
        raise RuntimeCheckError(f"{os.path.basename(path)} is not the expected file (checksum mismatch, or the download is not"
                                " complete); it was deleted. Run this cell again")


def own_source(repo: str, file: str, revision: str, sha256: str, folder: str) -> str:
    """A file of your own choice from the Hugging Face Hub: one exact commit and one exact checksum, both of them required."""
    if not re.fullmatch(r"[0-9a-f]{40}", revision or ""):
        raise RuntimeCheckError("HF_REVISION must be the 40-character commit you looked at, not a name like 'main'")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", sha256 or ""):
        raise RuntimeCheckError("HF_SHA256 must be the SHA-256 of the file; the Hub shows it on the page of the file")
    if not repo or not file:
        raise RuntimeCheckError("this model has no built-in source: set HF_REPO and HF_FILE as well")
    from huggingface_hub import hf_hub_download  # part of the images of Kaggle and Colab

    path = str(hf_hub_download(repo, file, revision=revision, local_dir=folder))
    verify_file(path, sha256)
    return path


# The source of llama.cpp as published with llama-cpp-python 0.3.38 on PyPI (2026-11-23).
LLAMA_SOURCE = ("https://files.pythonhosted.org/packages/6c/50/e3eba8a25c3927659da15d80bdc3f5ce8692f4f7cda16eeabde5185e1164/"
                "llama_cpp_python-0.3.38.tar.gz", "0570c9736b5e2a239b651da18687238eeba7fc2369dcdfd8cbb009dc1321e23f")


def build_llama_server(folder: str, hw: Hardware, *, reuse: str = "", log: Callable[[str], None] = print) -> str:
    """Compile llama.cpp's server from one pinned source package, with CUDA if there is a GPU. Returns the program's path."""
    if reuse:
        if not os.path.isfile(reuse):
            raise RuntimeCheckError(f"LLAMA_SERVER: there is no file {reuse}. Leave it empty to compile the program")
        if not os.access(reuse, os.X_OK):   # attached data is read-only and has lost the permission to run
            os.makedirs(folder, exist_ok=True)
            reuse = shutil.copy(reuse, os.path.join(folder, "llama-server"))
            os.chmod(reuse, 0o700)
        try:
            subprocess.run([reuse, "--version"], check=True, capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeCheckError(f"LLAMA_SERVER: the program does not run here ({exc}). It may have been compiled for another kind of"
                                    " session. Leave LLAMA_SERVER empty to compile it") from exc
        return reuse
    program = os.path.join(folder, "build", "bin", "llama-server")
    if os.path.exists(program):
        return program
    if not shutil.which("cmake"):
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "cmake"], check=True)
    os.makedirs(folder, exist_ok=True)
    url, digest = LLAMA_SOURCE
    archive = os.path.join(folder, "source.tar.gz")
    if not os.path.exists(archive):
        try:
            with urllib.request.urlopen(url, timeout=120) as r, open(archive + ".part", "wb") as fh:
                shutil.copyfileobj(r, fh)
        except OSError as exc:
            raise RuntimeCheckError(f"the source of the inference server cannot be fetched ({exc}). {NO_INTERNET}") from exc
        os.replace(archive + ".part", archive)
    verify_file(archive, digest)
    with tarfile.open(archive) as tar:
        tar.extractall(folder, filter="data")
    src = glob.glob(os.path.join(folder, "llama_cpp_python-*", "vendor", "llama.cpp"))[0]
    flags = ["-DCMAKE_BUILD_TYPE=Release", "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_BUILD_EXAMPLES=OFF", "-DLLAMA_BUILD_APP=OFF",
             "-DBUILD_SHARED_LIBS=OFF", "-DGGML_NATIVE=OFF"]   # one file that also runs on another machine of this kind
    env = dict(os.environ)
    if hw.gpus:
        if not shutil.which("nvcc") and os.path.exists("/usr/local/cuda/bin/nvcc"):
            env |= {"CUDACXX": "/usr/local/cuda/bin/nvcc"}
        elif not shutil.which("nvcc"):
            raise RuntimeCheckError("there is a GPU, but no CUDA compiler (nvcc) in this session, so the server cannot be compiled for it."
                                    " Give the path of a finished llama-server program (LLAMA_SERVER)")
        caps = sorted({g.compute_cap.replace(".", "") for g in hw.gpus if g.compute_cap}) or ["75"]
        flags += ["-DGGML_CUDA=ON", f"-DCMAKE_CUDA_ARCHITECTURES={';'.join(caps)}"]
    log("compiling the inference server; this takes a while (" + ("with CUDA" if hw.gpus else "processor only") + ")")
    t0 = time.monotonic()
    with open(os.path.join(folder, "build.log"), "w") as out:
        for cmd in (["cmake", "-S", src, "-B", os.path.join(folder, "build"), *flags],
                    ["cmake", "--build", os.path.join(folder, "build"), "--target", "llama-server", "-j", str(os.cpu_count() or 2)]):
            proc = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, env=env)
            try:
                while proc.poll() is None:
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        proc.wait(timeout=60)
                        break
                    log(f"  {time.monotonic() - t0:.0f} s: {tail(out.name, 1).strip()[:120]}")
            finally:
                stop_server(proc)   # if the cell was interrupted
            if proc.returncode:
                raise RuntimeCheckError("the inference server could not be compiled; the end of the log:\n" + tail(out.name, 25))
    log(f"compiled in {time.monotonic() - t0:.0f} s: {program}")
    return program


# vLLM for TPU: the newest release on 2026-12-29. Its wheel is for Python 3.12 on x86-64, and it pins the JAX and TPU libraries.
VLLM_TPU = "vllm-tpu==0.35.0"


def install_vllm_tpu(folder: str, log: Callable[[str], None] = print) -> str:
    """Into an environment of its own, so that the libraries of the platform stay as they are. Returns its Python."""
    python = os.path.join(folder, "bin", "python")
    if not os.path.exists(python):
        log(f"installing {VLLM_TPU} (several GB)")
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "uv"], check=True)
        subprocess.run([sys.executable, "-m", "uv", "venv", "--python", "3.12", folder], check=True)
        subprocess.run([sys.executable, "-m", "uv", "pip", "install", "--python", python, VLLM_TPU], check=True)
    return python


_ASK_TPU = ("import jax, json; print('TPU=' + json.dumps([{'kind': d.device_kind, 'platform': d.platform,"
            " 'bytes': (d.memory_stats() or {}).get('bytes_limit')} for d in jax.local_devices()]))")


def ask_tpu(python: str, hw: Hardware, runner: Callable[[list[str]], str] | None = None) -> list[dict[str, Any]]:
    """What the chips say about themselves. In a process of its own that ends: only one process can use the TPU at a time."""
    run = runner or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=600, check=True).stdout)
    try:
        found = [line for line in run([python, "-c", _ASK_TPU]).splitlines() if line.startswith("TPU=")]
        chips = [d for d in json.loads(found[-1][4:]) if d.get("platform") == "tpu"]
    except (OSError, subprocess.SubprocessError, IndexError, ValueError) as exc:
        raise RuntimeCheckError(f"JAX could not be asked for the TPU ({type(exc).__name__}). Restart the session, and do not import"
                                " jax or torch_xla in the notebook itself") from exc
    if not chips:
        raise RuntimeCheckError("JAX finds no TPU in this session")
    hw.tpu = {**(hw.tpu or {}), "device_nodes": len(chips), "kind": str(chips[0].get("kind")),
              "chip_bytes": [int(d["bytes"]) for d in chips if isinstance(d.get("bytes"), int)]}
    return chips


def server_command(program: str, model: str, spec: ModelSpec, hw: Hardware, ctx: int, *, devices: int = 1, kv_type: str = "f16",
                   name: str = "airag-model", port: int = 8000) -> list[str]:
    """The inference server for this session only: it listens on 127.0.0.1 and nowhere else."""
    here = ["--host", "127.0.0.1", "--port", str(port)]
    if spec.fmt == "hf":
        return [program, "-m", "vllm.entrypoints.openai.api_server", "--model", model, "--served-model-name", name, *here,
                "--tensor-parallel-size", str(len(hw.memories)), "--max-model-len", str(ctx), "--max-num-seqs", "1"]
    cmd = [program, "-m", model, "--alias", name, *here, "-c", str(ctx), "--parallel", "1", "--cache-type-k", kv_type, "--cache-type-v", kv_type,
           "--cache-ram", "512"]  # MiB of old prompts to keep; by default 8192, more than such a session can spare
    if hw.gpus:
        cmd += ["-ngl", "999"]
        cmd += ["--split-mode", "layer", "--tensor-split", ",".join(["1"] * devices)] if devices > 1 else [
            "--split-mode", "none", "--main-gpu", str(max(range(len(hw.gpus)), key=lambda i: hw.gpus[i].free_b))]
    return cmd


def tail(path: str, lines: int = 15) -> str:
    try:
        with open(path, errors="replace") as fh:
            return "".join(fh.readlines()[-lines:])
    except OSError:
        return "(no log)"


def wait_ready(url: str, proc: Any, log_path: str, timeout_s: float = 1800, pause_s: float = 5.0) -> list[str]:
    """Wait until the server lists its model. Ends at once if the server does."""
    deadline, wait = time.monotonic() + timeout_s, 0.1
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeCheckError(f"the inference server ended with code {proc.returncode}; the end of its log:\n{tail(log_path, 25)}")
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            with urllib.request.urlopen(url + "/models", timeout=5) as r:
                return [m["id"] for m in json.load(r)["data"]]
        time.sleep(wait)
        wait = min(wait * 1.5, pause_s)
    raise RuntimeCheckError(f"the inference server was not ready within {timeout_s / 60:.0f} minutes; the end of its log:\n{tail(log_path, 25)}")


def stop_server(proc: Any) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=30)


# ---------------------------------------------------------------------------------------------------------------
# What was done so far: cells can be skipped or run in any order
# ---------------------------------------------------------------------------------------------------------------
# When this session began. A second run of the cell in the same session keeps the time of the first.
BEGAN: float = globals().get("BEGAN") or time.monotonic()


class OutOfOrder(RuntimeError):
    """A cell was run before the ones it depends on. Nothing was done."""


class Session:
    """Every cell says what it needs and what it has done. New settings are a new dictionary, which makes all that was done with
    the old ones invalid, so nothing goes on with a model or a job that is no longer the chosen one."""

    STEPS = {"check": "Step 3", "program": "Step 4", "model": "Step 5", "server": "Step 6"}

    def __init__(self, settings: dict[str, Any], hw: Hardware, spec: ModelSpec, ctx: int, est: Estimate) -> None:
        self.settings, self.hw, self.spec, self.ctx, self.est = settings, hw, spec, ctx, est
        self.done: dict[str, float] = {}
        self.facts: dict[str, Any] = {"platform": platform.platform(), "python": platform.python_version(), "model": spec.key,
                                      "context": ctx, "predicted": est.table()}
        self.started = time.monotonic()
        self.stands_for: str | None = None  # the model that was asked for, if a smaller one was taken for it

    def need(self, settings: dict[str, Any] | None, *steps: str) -> None:
        if settings is not self.settings:
            raise OutOfOrder("The settings were changed after they were checked. Run Step 3 and the steps after it again.")
        for s in steps:
            if s not in self.done:
                raise OutOfOrder(f"Run {self.STEPS[s]} first, and wait until it has ended without an error.")

    def finish(self, step: str, **facts: Any) -> None:
        order = list(self.STEPS)
        for s in order[order.index(step) + 1:]:   # was done with an earlier result of this step
            self.done.pop(s, None)
        self.done[step] = time.monotonic() - self.started
        self.facts |= facts

    def left_s(self) -> float:
        return float(self.settings["max_session_hours"]) * 3600 - (time.monotonic() - BEGAN)

    @property
    def ran(self) -> str:
        """The model that a result names. A file of your own choice is named as such, whatever MODEL says."""
        return f"{self.settings['hf_repo']}/{self.settings['hf_file']}" if self.settings["hf_repo"] else self.spec.key

    def refuses(self, asks_for: str, tokens: int) -> str:
        """Why a job cannot be run with the model that was started, or nothing."""
        known = match_model(asks_for, self.spec.fmt)
        if known not in (self.spec.key, self.stands_for) and not self.settings["allow_other_model"]:
            return (f"it asks for the model {asks_for!r}, and this session runs {self.spec.key!r}. Set MODEL to the right one, or"
                    " ALLOW_OTHER_MODEL = True (the result then says which model it was)")
        if self.spec.max_context and tokens > self.spec.max_context:
            return (f"it needs about {tokens} tokens, and {self.spec.display} was made for at most {self.spec.max_context}. Choose another"
                    " MODEL, or export the job again with fewer documents or a shorter answer")
        if tokens > self.ctx:
            return f"it needs about {tokens} tokens, and the server was started with {self.ctx}. Set CTX and run Step 3 again"
        return ""

    def report(self, jobs: list[dict[str, Any]]) -> dict[str, Any]:
        """For your own notes or a bug report: hardware, versions, times. No prompt, no answer, no job id, no address."""
        return {"format": "airag-notebook-report/1", "hardware": self.hw.summary(), "facts": self.facts,
                "seconds_until": {k: round(v) for k, v in self.done.items()},
                "jobs": [{k: j[k] for k in ("state", "seconds", "finish_reason", "usage") if k in j} for j in jobs]}


def match_model(name: str, fmt: str = "gguf") -> str:
    """The catalogue key that a model name of AIRAG means, or nothing. The size of the numbers (``-q4``) may be left out."""
    n = name.strip().lower().rsplit("/", 1)[-1]
    for m in CATALOG.values():
        if m.fmt == fmt and n and n in (m.key, m.key.rsplit("-", 1)[0], m.display.lower(), m.display.lower().split(" (")[0]):
            return m.key
    return ""


def plan(settings: dict[str, Any], hw: Hardware, jobs: list[tuple[str, int]], log: Callable[[str], None] = print) -> Session:
    """Step 3: decide on ONE model and a context length, and refuse before anything is downloaded. ``jobs``: for each job the
    model that it asks for and the tokens that it needs."""
    fmt = settings["format"]
    log(f"hardware: {hw.summary()}")
    asked = sorted({name for name, _ in jobs})
    known = {name: match_model(name, fmt) for name in asked}
    key = settings["model"]
    if not key:
        if len(set(known.values())) > 1:
            raise RuntimeCheckError(f"the jobs ask for different models ({', '.join(asked)}), and one session runs one. Upload only"
                                    " those for one model")
        key = known[asked[0]] if asked else settings["first_try"]
        if not key:
            raise RuntimeCheckError(f"the job asks for {asked[0]!r}, which this notebook does not know. Set MODEL to one of: "
                                    + ", ".join(m.key for m in CATALOG.values() if m.fmt == fmt)
                                    + "; and ALLOW_OTHER_MODEL = True, because it is another one")
    if key not in CATALOG:
        raise RuntimeCheckError(f"unknown model {key!r}; choose one of: {', '.join(m.key for m in CATALOG.values() if m.fmt == fmt)}")
    if not CATALOG[key].source and not settings["hf_repo"]:
        raise RuntimeCheckError(f"there is no built-in source for {key}. "
                                + ("Set HF_REPO, HF_FILE, HF_REVISION and HF_SHA256, or choose" if fmt == "gguf" else "Choose") + " one of: " + ", ".join(m.key for m in CATALOG.values() if m.fmt == fmt and m.source))
    ctx = choose_context(settings["ctx"], [t for _, t in jobs], CATALOG[key])
    spec, est, verdict = choose_model(key, hw, ctx, kv_type=settings["kv_type"], allow_smaller=settings["allow_smaller"] and not settings["hf_repo"],
                                      allow_cpu=settings["allow_cpu"])
    log(f"model: {spec.display} ({spec.quant}; {spec.total_params_b}B parameters in all"
        + (f", {spec.active_params_b}B work on one token" if spec.active_params_b else "") + f"; licence {spec.licence})")
    log(f"context: {ctx} tokens")
    log(f"memory estimate: {est.table()}")
    for note in est.notes:
        log(f"  - {note}")
    log(f"verdict: {verdict}")
    log(f"to download: {spec.weights_gib:.1f} GiB")
    if verdict.startswith("tight"):
        log("WARNING: little headroom. If the server does not start, set a smaller CTX or KV_TYPE = 'q8_0'.")
    if hw.accelerator == "cpu":
        log("WARNING: there is no GPU, so the processor does the work: good for a first try, slow for anything else.")
    session = Session(settings, hw, spec, ctx, est)
    if spec.key != key:  # permitted by ALLOW_SMALLER_FALLBACK; the results name the model that ran
        session.stands_for = key
    for name, tokens in jobs:
        if why := session.refuses(name, tokens):
            raise RuntimeCheckError("a job cannot be run: " + why)
    session.finish("check")
    return session


def get_model(session: Session, folder: str, log: Callable[[str], None] = print) -> str:
    """Step 5: fetch the one planned model, and check the estimate again with what the files themselves say."""
    spec, st, free = session.spec, session.settings, session.hw.memories
    if st["hf_repo"]:
        if spec.fmt == "hf":
            raise RuntimeCheckError("a source of your own is possible for GGUF files only")
        os.makedirs(folder, exist_ok=True)
        check_disk(folder, spec.weights_gib * GIB)
        files = [own_source(st["hf_repo"], st["hf_file"], st["hf_revision"], st["hf_sha256"], folder)]
    elif spec.source:
        folder = os.path.join(folder, spec.key)
        files = ModelDownload(*spec.source, log=log).fetch(folder)
    else:
        raise RuntimeCheckError(f"there is no source for {spec.key}")
    if spec.fmt == "hf":
        with open(os.path.join(folder, "config.json"), encoding="utf-8") as fh:
            c = json.load(fh)
        real = ModelSpec(spec.key, spec.display, spec.total_params_b, spec.active_params_b, int(c["num_hidden_layers"]),
                         int(c.get("num_key_value_heads") or c["num_attention_heads"]),
                         int(c.get("head_dim") or c["hidden_size"] // c["num_attention_heads"]), spec.weights_gib, spec.quant, spec.licence)
        if int(c["num_attention_heads"]) % len(free):
            raise RuntimeCheckError(f"{c['num_attention_heads']} attention heads cannot be divided over {len(free)} chips; choose another model")
        path = folder
    else:
        path = files[0]
        real = spec_from_gguf(read_gguf_header(path))
    est = estimate_memory(real, session.ctx, devices=session.est.devices, kv_type=st["kv_type"], accelerator=session.hw.accelerator)
    verdict, why = fit(est, sorted(free, reverse=True))
    log(f"read from the files: {real.layers} layers, {real.kv_heads} KV heads; estimate {est.table()}; {verdict}: {why}")
    if verdict == "no":
        raise InsufficientMemory(f"the downloaded model does not fit: {why}")
    return path


def start_server(session: Session, program: str, model: str, log_path: str, *, url: str, name: str = "airag-model",
                 log: Callable[[str], None] = print) -> Any:
    """Step 6: start the inference server and return only when it has really written text."""
    cmd = server_command(program, model, session.spec, session.hw, session.ctx, devices=session.est.devices,
                         kv_type=session.settings["kv_type"], name=name, port=urllib.parse.urlsplit(url).port or 8000)
    t0 = time.monotonic()
    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", urllib.parse.urlsplit(url).port or 8000), timeout=2):
        raise RuntimeCheckError(f"another program already answers at {url}. Restart the session, and begin with Step 1")
    with open(log_path, "w") as out:
        proc = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT)
    try:
        log("starting the inference server" + (": compiling for the TPU can take many minutes" if session.spec.fmt == "hf" else ""))
        wait_ready(url, proc, log_path, timeout_s=min(3600, max(60, session.left_s())))
        res = smoke_test(url, name, timeout_s=min(1800, max(60, session.left_s())))
        if proc.poll() is not None:
            raise RuntimeCheckError(f"another program answers at {url}, and the new server ended. Restart the session; the end of its"
                                    f" log:\n{tail(log_path, 25)}")
    except BaseException:
        stop_server(proc)   # nothing half-started stays behind and keeps the memory
        raise
    session.finish("server", start_seconds=round(time.monotonic() - t0), smoke_test={k: v for k, v in res.items() if k != "text"})
    log(f"it works: {res}")
    return proc


def check_worker_settings(settings: dict[str, Any]) -> None:
    """Everything that worker mode needs, before a token is read or a file is fetched."""
    if settings.get("mode") != "worker":
        raise RuntimeCheckError("MODE is not 'worker'")
    if settings.get("worker_is_permitted") is not True:
        raise RuntimeCheckError("worker mode stays off until you have found a rule of this platform that permits it (Colab forbids it in"
                                " sessions free of charge), and have set"
                                " I_FOUND_A_RULE_THAT_PERMITS_A_WORKER = True")
    url = urllib.parse.urlsplit(str(settings.get("server_url") or ""))
    if url.scheme != "https" or not url.hostname or url.hostname.endswith(".invalid") or url.username or url.password:
        raise RuntimeCheckError("SERVER_URL must be the https address of your AIRAG worker API")
    if not (float(settings["idle_exit_minutes"]) > 0 and float(settings["max_session_hours"]) > 0 and int(settings["max_jobs"]) > 0):
        raise RuntimeCheckError("IDLE_EXIT_MINUTES, MAX_SESSION_HOURS and MAX_JOBS must be above zero: a session has to end")
    if not settings.get("worker_client_path") and not (str(settings.get("worker_client_url") or "").startswith("https://")
                                                       and re.fullmatch(r"[0-9a-fA-F]{64}", settings.get("worker_client_sha256") or "")):
        raise RuntimeCheckError("set WORKER_CLIENT_PATH, or WORKER_CLIENT_URL together with WORKER_CLIENT_SHA256")


def fetch_worker_client(settings: dict[str, Any], folder: str) -> str:
    """The worker program: from a file that you attached, or from an address with the checksum of the file that you read."""
    if settings["worker_client_path"]:
        with open(settings["worker_client_path"], "rb") as fh:
            data = fh.read()
    else:
        with urllib.request.urlopen(settings["worker_client_url"], timeout=60) as r:
            data = r.read(1 << 20)
    digest, wanted = hashlib.sha256(data).hexdigest(), (settings["worker_client_sha256"] or "").lower()
    if wanted and digest != wanted:
        raise RuntimeCheckError(f"the worker program is not the one that you read: its checksum is {digest}")
    path = os.path.join(folder, "airag_worker.py")
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def run_worker(session: Session, client: str, token: str, *, url: str) -> int:
    """In the foreground, with bounds. The token goes to the child process alone and is never printed."""
    st = session.settings
    if not token.startswith("we_"):
        raise RuntimeCheckError("the enrollment token is missing or malformed")
    hours = max(0.05, session.left_s() / 3600)
    return subprocess.run([sys.executable, client, "--server-url", st["server_url"], "--inference-url", url, "--name", st["worker_name"],
                           "--idle-exit-minutes", str(st["idle_exit_minutes"]), "--max-session-hours", f"{hours:.2f}",
                           "--max-jobs", str(st["max_jobs"])], env={**os.environ, "AIRAG_ENROLLMENT_TOKEN": token}, check=False).returncode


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
    deltas, text, thought, complete = 0, "", False, False
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                if line.endswith("[DONE]"):
                    complete = True
                    break
                try:
                    choice = (json.loads(line[5:]).get("choices") or [{}])[0]
                    delta = choice.get("delta") or {}
                    piece = delta.get("content") or ""
                except (ValueError, AttributeError, TypeError) as exc:
                    raise RuntimeCheckError("the local inference server sent something that cannot be read") from exc
                complete = complete or bool(choice.get("finish_reason"))
                thought = thought or bool(delta.get("reasoning_content") or delta.get("reasoning"))
                if piece:
                    first = first if first is not None else time.monotonic() - t0
                    deltas += 1
                    text += piece
    except OSError as exc:
        raise RuntimeCheckError(f"the local inference server did not answer the smoke test: {exc}") from exc
    if not text.strip() and not (thought and complete):
        raise RuntimeCheckError("the local inference server answered but produced no text; do not use this model")
    if not complete:
        raise RuntimeCheckError("the local inference server broke off in the middle of its answer")
    total = time.monotonic() - t0
    return {"text": text.strip()[:80] or "(the model was still thinking)", "events": deltas, "first_token_s": round(first or 0, 2),
            "total_s": round(total, 2), "approx_tokens_per_s": round(deltas / max(total - (first or 0), 1e-6), 1)}
