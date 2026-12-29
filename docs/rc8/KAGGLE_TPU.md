# Kaggle TPU notebook (experimental)

`workers/kaggle-tpu/airag_worker_kaggle_tpu.ipynb`. **Nothing that touches a TPU was ever executed.** What is tested is arithmetic, the order of the
steps, and the commands that would be run; simulated hardware proves nothing about a real TPU.

## What is known, and from where

| Statement | Source | Status |
|---|---|---|
| vLLM for TPU is published as `vllm-tpu`; newest release 0.35.0 (2026-12-14); its wheel is for Python 3.12 on x86-64 | PyPI, 2026-12-29 | read |
| it pins `tpu-inference` 0.35.0, which pins `jax` 0.11.2, `libtpu` 0.0.48 and `torch` 2.12.1 | PyPI metadata | read |
| v5e, v6e and v7x are the *recommended* TPU generations; v3, v4 and v5p are *experimental* | README of `tpu-inference` | read |
| Kaggle offers a "TPU v3-8" (four chips, eight cores, 128 GB together), 96 processor cores, 330 GB of memory | [Kaggle: TPU](https://www.kaggle.com/docs/tpu), [notebooks](https://www.kaggle.com/docs/notebooks), 2026-12-29 | read |
| The page about TPUs says of itself that it was "written for earlier TPU versions that Kaggle no longer supports", and names no newer one | the same | read; the pages disagree |
| 20 hours a week, at most 9 at a time | the same | read |
| Qwen3-4B, Qwen3-32B and Qwen3-30B-A3B pass its unit, correctness and performance tests in the *release* matrix. In the *nightly* matrix Qwen3-32B currently fails | same | read; says nothing about v5e in particular |
| a v5e-8 has eight chips with 16 GB each | assumed; the notebook asks the chips themselves in Step 4 and checks again | **not verified** |
| Kaggle offers a v5e-8 | seen on one account; Kaggle's pages do not name it | **not verified** |

**Look first which TPU you get.** The pages and the account do not agree. The notebook asks the chips in Step 4 and plans with what they
say. With a v3-8 prefer the GPU notebook: the inference server calls that generation experimental. The rules of use are the same as for GPUs:
[KAGGLE_GPU.md](KAGGLE_GPU.md#what-kaggles-pages-say).

## Why it does not start with a 32B model

By the estimate, `qwen3-32b-bf16` fits on eight chips (10.3 of 14.7 GiB each at 8192 tokens). But it means 61 GiB of downloads before the first sign of
whether the installation works at all, and a disk that holds them, which is unknown. The default is therefore `qwen3-4b-bf16` (7.5 GiB, 3.1 GiB per
chip). It has 8 KV heads and 32 attention heads, which divide evenly over eight chips. Once that has answered, `MODEL = "qwen3-32b-bf16"` or
`"qwen3-30b-a3b-bf16"` is one setting away.

## What is different from the GPU notebook

* TPUs do not run llama.cpp or GGUF files. The weights are unquantised (`bfloat16`).
* Everything is counted per chip: weights are divided over the chips; KV heads only over `min(chips, KV heads)`, and further chips hold copies;
  XLA needs memory of its own (a rough guess of 2 GiB per chip).
* vLLM is installed into an environment of its own, so that the libraries of the platform stay as they are.
* Only one process can use the TPU. The chips are asked in a process that ends before the server starts. Do not import `jax` in the notebook.
* The first start compiles the model, which can take many minutes. The time is measured and is in the report of Step 9.
* The server takes one request at a time (`--max-num-seqs 1`), which also keeps the number of compiled variants small.

* Only the three models named above can be used. The notebook of the version before took any model of the catalogue with a revision that you
  entered, for example `qwen2.5-coder-7b-bf16`; those have no pinned source with checksums here, and are refused.

## If it does not work

Stop the session, keep the report of Step 9 and the end of the log, and use the GPU notebook. That is the dependable route.
