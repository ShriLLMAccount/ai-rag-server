#!/usr/bin/env python3
"""Which model fits which machine? Calculates; downloads, starts and contacts nothing. Standard library only.

    python workers/common/airag_fit.py                                  # this computer, all models of the catalogue
    python workers/common/airag_fit.py --on t4x2 --context 32768        # Kaggle's two GPUs: two memories of 15 GiB, not one of 30
    python workers/common/airag_fit.py --on gpu:24,24 --model model.gguf # a machine you think about, and a file you have (its header is read)
    python workers/common/airag_fit.py --on ram:16 --beside 1.5 --parallel 2

Every answer names what it rests on:

  measured     you measured this model on this hardware (--measured, a file you keep)
  verified     a real run of the project confirmed that this model works on this KIND of hardware; the numbers are still calculated
  compatible   calculated: fits with room
  marginal     calculated: fits barely, or would be too slow to be pleasant
  unsupported  calculated: does not fit, or the format is for other hardware
  unknown      something needed for the calculation is not known

``--beside`` is what else lies in the same memory: an embedding model, a reranking model, the part of a model that reads pictures, a draft model, the application
itself. What platforms give changes; look at what you really got (``--on this`` in the notebook), and at the first start of the server, which prints the real numbers.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import airag_runtime as rt

GIB = rt.GIB
T4 = 15360 * rt.MIB - 300 * rt.MIB  # what a card of "16 GB" says it has, less what the driver keeps
KNOWN = {"t4": ("one Tesla T4 (often what Colab gives, never promised)", "gpu", [T4]), "t4x2": ("two Tesla T4 (Kaggle)", "gpu", [T4, T4]),
         "tpu-v5e-8": ("TPU v5e with eight chips (Kaggle)", "tpu", [rt.TPU_CHIP_B] * 8)}
# (model, kind of hardware): what was really run. Nothing was ever run by the project on a GPU or a TPU.
VERIFIED = {("smollm2-1.7b-q4", "cpu"): "ran with llama.cpp on four cores of an x86-64 server (docs/rc8/COLAB.md, docs/rc9/EVALUATION_RESULTS.md)"}


def machine(name: str) -> tuple[str, str, list[int]]:
    """Description, kind and the free memory of each device."""
    if name in KNOWN:
        return KNOWN[name]
    kind, _, sizes = name.partition(":")
    try:
        found = [int(float(x) * GIB) for x in sizes.split(",") if x]
    except ValueError:
        found = []
    if kind == "gpu" and found:
        return f"{len(found)} GPU with {sizes} GiB free", "gpu", found
    if kind == "ram" and len(found) == 1:
        return f"a computer with {sizes} GiB of memory and no accelerator", "cpu", [int(found[0] * 0.8)]
    if name != "this":
        raise SystemExit(f"error: --on is this, {', '.join(KNOWN)}, gpu:<GiB>,<GiB> or ram:<GiB>")
    hw = rt.detect_hardware()
    return "this computer: " + hw.summary(), hw.accelerator, hw.memories


def judge(spec: rt.ModelSpec, kind: str, free: list[int], context: int, *, parallel: int = 1, kv_type: str = "f16", beside_b: float = 0.0,
          measured: dict[tuple[str, str], str] | None = None, on: str = "") -> dict[str, Any]:
    """One model on one machine. ``free``: per device; what lies beside is taken from the first one, where it would be loaded."""
    out: dict[str, Any] = {"model": spec.key, "name": spec.display, "total_parameters_b": spec.total_params_b or None, "active_parameters_b": spec.active_params_b, "quantisation": spec.quant,
                           "context": context, "parallel": parallel}

    def says(cls: str, why: str, **more: Any) -> dict[str, Any]:
        return out | {"class": cls, "why": why, **more}

    if own := (measured or {}).get((spec.key, on)):
        return says("measured", own)
    if not free:
        return says("unknown", "the memory of this machine is not known")
    if not (spec.layers and spec.kv_heads and spec.head_dim and spec.weights_gib):
        return says("unknown", "layers, heads or size of the model are not known; use its GGUF file")
    if (spec.fmt == "hf") != (kind == "tpu"):
        return says("unsupported", "this file is for TPUs (vLLM)" if spec.fmt == "hf" else "a TPU does not run GGUF files")
    if spec.max_context and context > spec.max_context:
        return says("unsupported", f"made for at most {spec.max_context} tokens")
    usable = [free[0] - int(beside_b), *free[1:]]
    best: tuple[str, str, Any] = ("no", "", None)
    # One device first: what is not split needs no traffic between two. Then all of them; layers are the smallest thing that can be split.
    for devices in ([1, len(usable)] if kind == "gpu" and len(usable) > 1 else [len(usable)]):
        est = rt.estimate_memory(spec, context, devices=devices, parallel=parallel, kv_type=kv_type, accelerator=kind)
        if devices > 1 and kind == "gpu":
            est = replace(est, per_device_b=est.per_device_b + (est.weights_b + est.kv_b) / spec.layers, notes=[*est.notes, "one layer more on one of the GPUs"])
        verdict, why = rt.fit(est, sorted(usable, reverse=True)[:devices])
        best = (verdict, why, est)
        if verdict == "fits":
            break
    verdict, why, est = best
    numbers = {"needs_gib": {"weights": round(est.weights_b / GIB, 2), "kv_cache": round(est.kv_b / GIB, 2), "overhead": round(est.overhead_b / GIB, 2), "beside": round(beside_b / GIB, 2),
                             "per_device": round(est.per_device_b / GIB, 2)}, "devices": est.devices}
    if not spec.verified:
        why += "; the numbers of this model are from its public description, not from the file"
    if verdict == "no":
        return says("unsupported", why, **numbers)
    if kind == "cpu" and spec.weights_gib > rt.CPU_LIMIT_GIB:
        return says("marginal", f"{why}, but slow without an accelerator", **numbers)
    if verdict == "tight":
        return says("marginal", why, **numbers)
    if ran := VERIFIED.get((spec.key, kind)):
        return says("verified", f"{ran}; {why}", **numbers)
    return says("compatible", why, **numbers)


def own_measurements(path: str) -> dict[tuple[str, str], str]:
    """``[{"model": "qwen3-4b-q4", "on": "t4x2", "result": "3.9 GiB on one GPU, 41 tokens per second, 2027-01-05"}]``"""
    if not path:
        return {}
    return {(str(m["model"]), str(m["on"])): f"your measurement: {m['result']}" for m in json.loads(Path(path).read_text(encoding="utf-8"))}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0], epilog="See the beginning of this file for what the classes mean.")
    p.add_argument("--on", default="this", help=f"this, {', '.join(KNOWN)}, gpu:<GiB free>,<GiB free>, ram:<GiB>")
    p.add_argument("--model", default="all", help="all, a name of the catalogue, or a GGUF file")
    p.add_argument("--context", type=int, default=8192)
    p.add_argument("--parallel", type=int, default=1, help="answers at the same time; each needs its own context")
    p.add_argument("--kv", choices=list(rt.KV_BYTES), default="f16", help="how exactly the context is kept")
    p.add_argument("--beside", type=float, default=0.0, help="GiB for whatever else is in the same memory")
    p.add_argument("--measured", default="", help="JSON file with your own measurements")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if a.context < 1 or a.parallel < 1 or a.beside < 0:
        p.error("context and parallel are at least 1, beside is not negative")
    title, kind, free = machine(a.on)
    try:
        if a.model == "all":
            specs = [m for m in rt.CATALOG.values() if (m.fmt == "hf") == (kind == "tpu")]
        elif a.model in rt.CATALOG:
            specs = [rt.CATALOG[a.model]]
        else:
            specs = [rt.spec_from_gguf(rt.read_gguf_header(a.model))]
        measured = own_measurements(a.measured)
    except (OSError, rt.RuntimeCheckError, ValueError, KeyError, TypeError) as exc:
        print(f"error: {exc}. Names: {', '.join(rt.CATALOG)}", file=sys.stderr)
        return 2
    found = [judge(s, kind, free, a.context, parallel=a.parallel, kv_type=a.kv, beside_b=a.beside * GIB, measured=measured, on=a.on) for s in specs]
    if a.json:
        print(json.dumps({"machine": title, "kind": kind, "free_gib": [round(b / GIB, 2) for b in free], "models": found}, indent=2))
        return 0
    print(f"{title}\nusable: {', '.join(f'{b / GIB:.1f} GiB' for b in free) or 'not known'}; context {a.context}, {a.parallel} at a time\n")
    for r in found:
        size = f"{r['total_parameters_b'] or '?'}B" + (f" ({r['active_parameters_b']}B active)" if r["active_parameters_b"] else "")
        print(f"{r['class']:12} {r['model']:26} {size:20} {r['why']}")
    print("\nCalculated, unless it says measured or verified. A model that fits can still be too slow or too weak: try it under Evaluation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
