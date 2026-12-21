#!/usr/bin/env python3
"""Generate the notebook worker templates under workers/ (single source of truth).

Run:  python scripts/build_notebooks.py          # write notebooks
      python scripts/build_notebooks.py --check  # fail if committed notebooks are stale

The notebooks are TEMPLATES. None of them has been run on Kaggle or Colab hardware by the
project; every hardware/runtime-specific setting is marked UNVERIFIED.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def inline_module(relpath: str, title: str) -> str:
    """The text of a repository module as a notebook cell, so the notebook needs no extra download or trust step.

    The cell starts with the module's SHA-256; ``--check`` fails if a committed notebook differs from the current
    source (single source of truth: workers/common/*.py).
    """
    src = (ROOT / relpath).read_text(encoding="utf-8")
    digest = hashlib.sha256(src.encode()).hexdigest()
    # In a notebook ``__name__`` is "__main__": a command-line entry-point guard in the module would run main() and exit.
    body = src.split("\nif __name__ == \"__main__\":", 1)[0].rstrip("\n") + "\n"
    return f"# {title}: inlined from {relpath} (sha256 {digest[:16]}...). Read it; do not edit this cell.\n" + body


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": text.strip("\n").splitlines(keepends=True)}


def notebook(cells: list[dict], accelerator: str | None = None) -> dict:
    meta: dict = {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                  "language_info": {"name": "python"}}
    if accelerator:
        meta["accelerator_note"] = accelerator
    return {"cells": cells, "metadata": meta, "nbformat": 4, "nbformat_minor": 5}


# ---------------------------------------------------------------------------------------------
# Shared cells
# ---------------------------------------------------------------------------------------------
RULES = """
**Rules this notebook follows**

* You launch it manually and you stop it. It never creates accounts, solves CAPTCHAs, or works
  around quotas, idle timeouts or session limits.
* There is **no keepalive activity**. The worker exits after `IDLE_EXIT_MINUTES` without jobs and
  stops before `MAX_SESSION_HOURS`, below the platform's own limit.
* The inference server listens on `127.0.0.1` inside the session only. The worker makes
  **outbound HTTPS** requests to your AIRAG worker API; no inbound ports, tunnels or proxies are
  opened from the notebook.
* The enrollment token is read from the platform's secret store (or typed in), kept in memory,
  never printed, and is single-use and short-lived.
* Data you send here leaves your own hardware. In AIRAG, approve this worker pool only for the
  data classifications you accept on this platform (the example configuration approves `public`
  only).
"""

FETCH_CLIENT = r'''
# Obtain the AIRAG worker client (standard library only, ~450 lines; read it before use).
# Option A (preferred): attach workers/common/airag_worker.py as a private dataset and set the path.
# Option B: download it from a commit you pin, verified against the SHA-256 you computed locally:
#     sha256sum workers/common/airag_worker.py
import hashlib, os, urllib.request

WORKER_CLIENT_PATH = ""   # e.g. "/kaggle/input/<your-dataset>/airag_worker.py"
WORKER_CLIENT_URL = ""    # e.g. "https://raw.githubusercontent.com/<owner>/<repo>/<commit-sha>/workers/common/airag_worker.py"
WORKER_CLIENT_SHA256 = "" # required with WORKER_CLIENT_URL

if WORKER_CLIENT_PATH:
    data = open(WORKER_CLIENT_PATH, "rb").read()
elif WORKER_CLIENT_URL:
    if len(WORKER_CLIENT_SHA256) != 64:
        raise SystemExit("Set WORKER_CLIENT_SHA256 to the checksum of the file you reviewed.")
    with urllib.request.urlopen(WORKER_CLIENT_URL, timeout=60) as r:
        data = r.read()
else:
    raise SystemExit("Set WORKER_CLIENT_PATH or WORKER_CLIENT_URL.")
digest = hashlib.sha256(data).hexdigest()
if WORKER_CLIENT_SHA256 and digest != WORKER_CLIENT_SHA256:
    raise SystemExit(f"checksum mismatch: {digest}")
open("airag_worker.py", "wb").write(data)
print("worker client ready, sha256", digest)
'''

WAIT_READY = r'''
# Wait (bounded) until the local inference server answers. This is a one-time startup check.
import time, urllib.request, json

def wait_ready(url: str, proc, timeout_s: int = 1800) -> list[str]:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if proc.poll() is not None:
            raise SystemExit(f"inference server exited with code {proc.returncode}; see server.log")
        try:
            with urllib.request.urlopen(url + "/models", timeout=5) as r:
                ids = [m["id"] for m in json.load(r).get("data", [])]
                print("inference server ready:", ids)
                return ids
        except Exception:
            time.sleep(10)
    raise SystemExit("inference server did not become ready in time")
'''

RUN_WORKER = r'''
# Run the worker in the foreground. It deregisters and exits when idle or near the session
# limit; interrupt the cell to stop earlier. The inference server is stopped afterwards.
import os, sys, subprocess
env = dict(os.environ)
env["AIRAG_ENROLLMENT_TOKEN"] = ENROLLMENT_TOKEN  # passed only to the child process
try:
    subprocess.run([sys.executable, "airag_worker.py",
                    "--server-url", SERVER_URL,
                    "--inference-url", "http://127.0.0.1:8000/v1",
                    "--name", WORKER_NAME,
                    "--idle-exit-minutes", str(IDLE_EXIT_MINUTES),
                    "--max-session-hours", str(MAX_SESSION_HOURS),
                    "--max-jobs", str(MAX_JOBS)],
                   env=env, check=False)
finally:
    del env["AIRAG_ENROLLMENT_TOKEN"]
    server.terminate()
    try:
        server.wait(timeout=60)
    except subprocess.TimeoutExpired:
        server.kill()
    print("worker and inference server stopped")
'''


def secret_cell(platform: str) -> str:
    if platform == "kaggle":
        getter = '''
try:
    from kaggle_secrets import UserSecretsClient
    ENROLLMENT_TOKEN = UserSecretsClient().get_secret("AIRAG_ENROLLMENT_TOKEN")
except Exception:
    ENROLLMENT_TOKEN = getpass.getpass("AIRAG enrollment token: ")'''
    else:
        getter = '''
try:
    from google.colab import userdata
    ENROLLMENT_TOKEN = userdata.get("AIRAG_ENROLLMENT_TOKEN")
except Exception:
    ENROLLMENT_TOKEN = getpass.getpass("AIRAG enrollment token: ")'''
    return f'''
# Settings. SERVER_URL is your AIRAG *worker API* (HTTPS). Fictional example shown.
import getpass
SERVER_URL = "https://workers.example.invalid"
WORKER_NAME = "{platform}-session"
IDLE_EXIT_MINUTES = 20
MAX_SESSION_HOURS = 8.0   # keep below the platform's current session limit (check it; UNVERIFIED)
{getter.strip()}
assert ENROLLMENT_TOKEN and ENROLLMENT_TOKEN.startswith("we_"), "enrollment token missing or malformed"
assert SERVER_URL.startswith("https://") and "example.invalid" not in SERVER_URL, "set SERVER_URL"
'''


def gate(platform_terms: str) -> str:
    return f'''
# Read the platform's current terms and notebook rules first ({platform_terms}).
# Set this to True only after confirming that running an inference worker for your own
# application is permitted for your account and plan.
I_HAVE_REVIEWED_THE_TERMS = False
if not I_HAVE_REVIEWED_THE_TERMS:
    raise SystemExit("Review the platform terms, then set I_HAVE_REVIEWED_THE_TERMS = True.")
'''


# ---------------------------------------------------------------------------------------------

VERIFY_MODEL = '''
# Model supply chain: models are fetched by an exact Hub commit, and the file hash is checked when you set it.
import hashlib, re

def require_revision(rev):
    assert re.fullmatch(r"[0-9a-f]{40}", rev or ""), (
        "set HF_REVISION to the 40-character commit of the model repository you reviewed (not a branch name)")

def verify_model_file(path, expected_sha256):
    if not expected_sha256:
        print("WARNING: MODEL_SHA256 is empty: the file is trusted only because of the pinned revision")
        return
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 24), b""):
            h.update(block)
    assert h.hexdigest() == expected_sha256.lower(), "model file checksum mismatch: do not run it"
    print("model file checksum verified")
'''

# ---------------------------------------------------------------------------------------------------------------
# RC3: configuration / preflight / smoke test / bounded run (shared by all three notebooks)
# ---------------------------------------------------------------------------------------------------------------
MODE_CELL = """
# MODE selects how this session is used. Both modes are manual and bounded.
#   "batch"  (default) no connection to your AIRAG server at all: you upload one job file, run it, download one result
#            file, and import it by hand (docs/rc3/BATCH_WORKFLOW.md). Nothing here can reach your home network.
#   "worker" the notebook registers as a worker and polls your AIRAG worker API over HTTPS (outbound only). Whether the
#            platform permits this is UNVERIFIED (docs/rc3/PROVIDER_POLICY_REVIEW.md): use it only after you checked.
MODE = "batch"
assert MODE in ("batch", "worker"), "MODE must be 'batch' or 'worker'"
"""


def config_cell(platform: str, default_model: str, sources: str, ctx: int, accel: str) -> str:
    getter = ("from kaggle_secrets import UserSecretsClient\n"
              "        return UserSecretsClient().get_secret(\"AIRAG_ENROLLMENT_TOKEN\")"
              if platform == "kaggle" else
              "from google.colab import userdata\n        return userdata.get(\"AIRAG_ENROLLMENT_TOKEN\")")
    return f"""
# ===== CONFIGURATION: every setting is here; later cells only read these names =====
import getpass

MODEL_KEY = "{default_model}"      # a key of CATALOG (inlined in the next cell); nothing else is ever downloaded
CTX = {ctx}                        # context length in tokens; lower it if the memory check says the model is tight
KV_TYPE = "f16"                    # "f16" or "q8_0" (halves KV memory; llama.cpp only)
ALLOW_SMALLER_FALLBACK = False     # True: if MODEL_KEY does not fit, use ONE smaller catalogue model (announced, never silent)
ACCELERATOR = "{accel}"

# Where the weights come from. UNVERIFIED placeholders: confirm repository, file name, licence and commit yourself.
SOURCES = {sources}
HF_REVISION = ""                   # 40-hex commit of the model repository you reviewed (required)
MODEL_SHA256 = ""                  # SHA-256 of the (first) file you reviewed; recommended

# Bounds (a session ends; nothing keeps it alive)
MAX_SESSION_HOURS = 8.0            # keep below the platform's current session limit (UNVERIFIED: check it)
IDLE_EXIT_MINUTES = 20
MAX_JOBS = 20                      # worker mode: stop after this many claimed jobs

# Batch mode
JOB_PATH = "job.job.json"          # the file you exported from AIRAG and uploaded to this session
RESULT_PATH = "job.result.json"    # download this file and import it in AIRAG

# Worker mode (only read when MODE == "worker")
SERVER_URL = "https://workers.example.invalid"    # your AIRAG *worker API* (HTTPS); fictional example
WORKER_NAME = "{platform}-session"


def read_enrollment_token():
    try:
        {getter}
    except Exception:
        return getpass.getpass("AIRAG enrollment token: ")
"""


PREFLIGHT_CELL = """
# Pre-flight: detect the hardware, estimate memory and REFUSE (before downloading anything) if the model does not fit.
hw = detect_hardware()
print("hardware:", hw.summary())
if hw.accelerator == "cpu":
    raise SystemExit("No GPU or TPU detected. Change the notebook's accelerator setting and restart the session.")
spec, est, verdict = choose_model(MODEL_KEY, hw, CTX, kv_type=KV_TYPE, allow_smaller=ALLOW_SMALLER_FALLBACK)
print("model:", spec.display, f"({spec.quant}; {spec.total_params_b}B total parameters"
      + (f", {spec.active_params_b}B active per token" if spec.active_params_b else "") + f"; licence {spec.licence})")
print("memory estimate:", est.table())
for note in est.notes:
    print("  -", note)
print("verdict:", verdict)
if verdict.startswith("tight"):
    print("WARNING: little headroom. Lower CTX or set KV_TYPE = 'q8_0' if the server fails to start.")
if verdict.startswith("SUBSTITUTED"):
    print("NOTE: a smaller model than requested will be used, as you allowed.")
MODEL_KEY = spec.key
"""

DOWNLOAD_CELL = """
# Download exactly ONE model: pinned revision, disk check, checksum, then re-estimate from the real file's own header.
import os
from huggingface_hub import hf_hub_download
require_revision(HF_REVISION)
src = SOURCES[MODEL_KEY]
check_disk(".", spec.weights_gib * GIB)
path = hf_hub_download(src["hf_repo"], src["gguf_file"], revision=HF_REVISION)
verify_model_file(path, MODEL_SHA256)
header = read_gguf_header(path)
real = spec_from_gguf(header)
real_est = estimate_memory(real, CTX, devices=len(hw.gpus) or 1, kv_type=KV_TYPE)
print("file:", os.path.basename(path), f"{header['file_size'] / GIB:.1f} GiB;", f"{real.layers} layers, {real.kv_heads} KV heads")
print("estimate from the real file:", real_est.table())
verdict2, why2 = fit(real_est, [g.free_b for g in hw.gpus])
print("re-check:", verdict2, "-", why2)
if verdict2 == "no":
    raise SystemExit("The downloaded file does not fit this runtime: " + why2)
"""

SMOKE_CELL = """
# The worker/batch run starts only after the local model has produced real text.
res = smoke_test("http://127.0.0.1:8000/v1", SERVED_NAME, timeout_s=SMOKE_TIMEOUT_S)
print("smoke test passed:", res)
"""

BATCH_RUN_CELL = """
# Batch mode: run the ONE job file you uploaded, write the result file. No network access to AIRAG is involved.
import json
if MODE != "batch":
    print("MODE is not 'batch': skipping the batch run")
else:
    job = load_job(JOB_PATH)                       # refuses an expired, edited or foreign file
    print("job", job["job_id"], "classification", job["classification"], "model requested:", job["model"]["requested"])
    result = run_job(job, "http://127.0.0.1:8000/v1", model=SERVED_NAME)
    with open(RESULT_PATH, "w", encoding="utf-8") as fh:
        json.dump(result, fh)
    print("wrote", RESULT_PATH, "- download it and import it in AIRAG:", len(result["output"]["text"]), "characters")
"""

SHUTDOWN_CELL = """
# Always stop the inference server and show what happened (safe to run on its own at any time).
try:
    server.terminate()
    server.wait(timeout=60)
except Exception:
    try:
        server.kill()
    except Exception:
        pass
print("inference server stopped; last lines of server.log:")
print("".join(open("server.log", errors="replace").readlines()[-15:]))
"""

REGISTER_CELL = """
if MODE != "worker":
    print("MODE is 'batch': skipping the worker cells (nothing connects to AIRAG).")
else:
    ENROLLMENT_TOKEN = read_enrollment_token()      # from the platform secret store, kept in memory, never printed
    assert ENROLLMENT_TOKEN and ENROLLMENT_TOKEN.startswith("we_"), "enrollment token missing or malformed"
    assert SERVER_URL.startswith("https://") and "example.invalid" not in SERVER_URL, "set SERVER_URL"
"""


def _guard_fetch(cell: str) -> str:
    cell = cell.replace("# Obtain the AIRAG worker client", "# (worker mode) Obtain the AIRAG worker client", 1)
    cell = cell.replace('if WORKER_CLIENT_PATH:\n    data = open(WORKER_CLIENT_PATH, "rb").read()',
                        'MODE = globals().get("MODE", "worker")   # defined by the configuration cell; standalone runs act as worker mode\n'
                        'if MODE != "worker":\n    data = None\nelif WORKER_CLIENT_PATH:\n    data = open(WORKER_CLIENT_PATH, "rb").read()', 1)
    tail_old = ('digest = hashlib.sha256(data).hexdigest()\nif WORKER_CLIENT_SHA256 and digest != WORKER_CLIENT_SHA256:\n'
                '    raise SystemExit(f"checksum mismatch: {digest}")\nopen("airag_worker.py", "wb").write(data)\n'
                'print("worker client ready, sha256", digest)')
    tail_new = ('if data is not None:\n    digest = hashlib.sha256(data).hexdigest()\n'
                '    if WORKER_CLIENT_SHA256 and digest != WORKER_CLIENT_SHA256:\n'
                '        raise SystemExit(f"checksum mismatch: {digest}")\n'
                '    open("airag_worker.py", "wb").write(data)\n    print("worker client ready, sha256", digest)')
    assert tail_old in cell
    return cell.replace(tail_old, tail_new, 1)


def _guard_run(cell: str) -> str:
    body = "\n".join(("    " + ln if ln.strip() else ln) for ln in cell.strip("\n").splitlines())
    return 'if MODE != "worker":\n    print("batch mode: not starting a worker")\nelse:\n' + body + "\n"


def worker_cells() -> list[dict]:
    return [code(REGISTER_CELL), code(_guard_fetch(FETCH_CLIENT)), code(_guard_run(RUN_WORKER))]


def common_head(banner: str, terms: str, platform: str, default_model: str, sources: str, ctx: int,
                accel: str) -> list[dict]:
    return [
        md(banner),
        md(RULES),
        code(gate(terms)),
        code(MODE_CELL),
        code(config_cell(platform, default_model, sources, ctx, accel)),
        code(inline_module("workers/common/airag_runtime.py",
                           "Runtime helpers (hardware, memory estimate, GGUF header, smoke test)")),
        code(inline_module("workers/common/airag_batch.py", "Batch job runner")),
        code(PREFLIGHT_CELL),
        code(VERIFY_MODEL),
    ]


GPU_SOURCES = """{
    # UNVERIFIED candidates (public listings as remembered; the Hub could not be reached when this was written).
    # Large models are often published as several shards: all shards must be present for llama.cpp. This template
    # downloads ONE file; extend the download cell before using a split model.
    "qwen2.5-coder-1.5b-q4": {"hf_repo": "Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF", "gguf_file": "qwen2.5-coder-1.5b-instruct-q4_k_m.gguf"},
    "qwen2.5-coder-7b-q4": {"hf_repo": "Qwen/Qwen2.5-Coder-7B-Instruct-GGUF", "gguf_file": "qwen2.5-coder-7b-instruct-q4_k_m.gguf"},
    "qwen2.5-coder-14b-q4": {"hf_repo": "Qwen/Qwen2.5-Coder-14B-Instruct-GGUF", "gguf_file": "<file>-q4_k_m.gguf"},
    "qwen2.5-coder-32b-q4": {"hf_repo": "Qwen/Qwen2.5-Coder-32B-Instruct-GGUF", "gguf_file": "<first-shard>.gguf"},
    "qwen3-coder-30b-a3b-q4": {"hf_repo": "<org>/Qwen3-Coder-30B-A3B-Instruct-GGUF", "gguf_file": "<file>-Q4_K_M.gguf"},
    "deepseek-coder-v2-lite-q4": {"hf_repo": "<org>/DeepSeek-Coder-V2-Lite-Instruct-GGUF", "gguf_file": "<file>-Q4_K_M.gguf"},
}"""

LLAMA_INSTALL_CELL = """
# Build llama.cpp's server with CUDA from a tag you pinned (a build takes minutes of session time). Nothing is piped to a shell.
import subprocess, sys
LLAMA_CPP_REF = ""      # a llama.cpp release tag you verified; UNVERIFIED which tag works with this runtime's CUDA/driver
assert LLAMA_CPP_REF, "set LLAMA_CPP_REF"
CUDA_ARCH = max((g.compute_cap for g in hw.gpus if g.compute_cap), default="75").replace(".", "")
subprocess.run(["git", "clone", "--depth", "1", "--branch", LLAMA_CPP_REF,
                "https://github.com/ggml-org/llama.cpp", "llama.cpp"], check=True)
subprocess.run(["cmake", "-S", "llama.cpp", "-B", "llama.cpp/build", "-DGGML_CUDA=ON",
                f"-DCMAKE_CUDA_ARCHITECTURES={CUDA_ARCH}", "-DLLAMA_CURL=OFF"], check=True)
subprocess.run(["cmake", "--build", "llama.cpp/build", "--target", "llama-server", "-j", "4"], check=True)
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "huggingface_hub"], check=True)
"""

LLAMA_START_CELL = """
# Start the inference server on 127.0.0.1 only (session-local; nothing is exposed).
import subprocess
SERVED_NAME = "airag-model"
SMOKE_TIMEOUT_S = 1800
split = ",".join(["1"] * max(1, len(hw.gpus)))
cmd = ["llama.cpp/build/bin/llama-server", "-m", path, "--alias", SERVED_NAME,
       "--host", "127.0.0.1", "--port", "8000", "-c", str(CTX), "-ngl", "999", "--parallel", "1",
       "--cache-type-k", KV_TYPE, "--cache-type-v", KV_TYPE]
if len(hw.gpus) > 1:
    cmd += ["--split-mode", "layer", "--tensor-split", split]
server = subprocess.Popen(cmd, stdout=open("server.log", "w"), stderr=subprocess.STDOUT)
print("started inference server, pid", server.pid)
"""

TPU_SOURCES = """{
    # UNVERIFIED. bf16 safetensors from the Hub for vLLM's TPU backend.
    "qwen2.5-coder-7b-bf16": {"hf_repo": "Qwen/Qwen2.5-Coder-7B-Instruct"},
    "qwen2.5-coder-14b-bf16": {"hf_repo": "Qwen/Qwen2.5-Coder-14B-Instruct"},
    "qwen2.5-32b-bf16": {"hf_repo": "Qwen/Qwen2.5-32B-Instruct"},
}"""

TPU_INSTALL_CELL = """
# EXPERIMENTAL: install a vLLM TPU build you verified (package name, version and the TPU runtime it needs are UNVERIFIED).
import subprocess, sys
VLLM_TPU_PACKAGE = ""     # e.g. "<vllm TPU distribution>==<version>" from the current vLLM TPU installation docs
assert VLLM_TPU_PACKAGE, "set VLLM_TPU_PACKAGE after checking the current vLLM TPU installation docs"
subprocess.run([sys.executable, "-m", "pip", "install", "-q", VLLM_TPU_PACKAGE], check=True)
"""

TPU_START_CELL = """
# Start vLLM on 127.0.0.1 only. The FIRST request triggers XLA compilation (minutes): the smoke test waits for it and
# prints how long it took, so you can raise the AIRAG queue/job deadlines (job_queue_timeout_s, job_deadline_s) to match.
import subprocess, sys
require_revision(HF_REVISION)
SERVED_NAME = "airag-model"
SMOKE_TIMEOUT_S = 3600
chips = int((hw.tpu or {}).get("device_nodes") or 8)
server = subprocess.Popen([sys.executable, "-m", "vllm.entrypoints.openai.api_server",
                           "--model", SOURCES[MODEL_KEY]["hf_repo"], "--revision", HF_REVISION,
                           "--served-model-name", SERVED_NAME, "--host", "127.0.0.1", "--port", "8000",
                           "--tensor-parallel-size", str(chips), "--max-model-len", str(CTX),
                           "--disable-log-requests"], stdout=open("server.log", "w"), stderr=subprocess.STDOUT)
print("started inference server, pid", server.pid, "- compilation on first use can take many minutes")
"""


def _tail() -> list[dict]:
    return [code(SMOKE_CELL), code(BATCH_RUN_CELL), *worker_cells(), code(SHUTDOWN_CELL)]


def kaggle_gpu() -> dict:
    cells = common_head("""
# AIRAG notebook — Kaggle GPU — EXPERIMENTAL TEMPLATE, UNVERIFIED

Runs **one** coding model with llama.cpp inside this session and either (default) processes **one batch job file** you
carried here by hand, or (opt-in) connects to your AIRAG server as a worker. **The project has never run this notebook
on Kaggle hardware**: GPU allocation, quotas, package builds, throughput and the platform's rules for this use are all
**UNVERIFIED**; the official Kaggle pages could not be read (see `docs/rc3/PROVIDER_POLICY_REVIEW.md`).

What the notebook does for you: detects the GPUs, estimates memory *before* downloading, refuses a model that does not
fit, downloads exactly one pinned and checksummed file, re-checks the estimate from the file's own header, runs a local
smoke test, then runs a bounded job. Dual T4 (2 × 16 GB) was the intended target; check what you were actually given.
Dense and mixture-of-experts models are sized by **total** parameters, never by active ones.
""", "Kaggle Terms of Use and notebook/compute policies", "kaggle", "qwen2.5-coder-14b-q4", GPU_SOURCES, 8192,
                        "GPU (Kaggle: check the allocation you got)")
    cells += [code(LLAMA_INSTALL_CELL), code(DOWNLOAD_CELL), code(LLAMA_START_CELL),
              code(WAIT_READY + '\nwait_ready("http://127.0.0.1:8000/v1", server)\n'), *_tail()]
    return notebook(cells, accelerator="GPU (Kaggle: check the allocation you got)")


def colab() -> dict:
    cells = common_head("""
# AIRAG notebook — Google Colab — EXPERIMENTAL TEMPLATE, UNVERIFIED, POSSIBLY NOT PERMITTED

**Read this first.** Colab's terms restrict some uses of its compute, particularly on the free tier, and may not allow
using a notebook as a backend for another application. The official pages could not be read when this was written
(`docs/rc3/PROVIDER_POLICY_REVIEW.md`). The default **batch** mode involves no connection to your server, but it still
uses Colab's compute for inference: confirm your plan permits that. If in doubt, use a machine you control
(`workers/local/`). There is no keepalive code, and there will not be.

Runs one model on the GPU Colab gives you (often a single 15–16 GB T4, but check). Smaller fallbacks are in the catalogue.
""", "Colab Terms of Service, FAQ and your plan's usage limits", "colab", "qwen2.5-coder-7b-q4", GPU_SOURCES, 8192, "GPU")
    cells += [code(LLAMA_INSTALL_CELL), code(DOWNLOAD_CELL), code(LLAMA_START_CELL),
              code(WAIT_READY + '\nwait_ready("http://127.0.0.1:8000/v1", server)\n'), *_tail()]
    return notebook(cells, accelerator="GPU")


def kaggle_tpu() -> dict:
    cells = common_head("""
# AIRAG notebook — Kaggle TPU — EXPERIMENTAL, UNVERIFIED

**Experimental.** No TPU was available to the project, so *nothing* here has been run: the vLLM TPU package, its
version, the model's behaviour under XLA, compilation time and the platform's TPU allocation and rules are all
**UNVERIFIED** (official pages unreadable: `docs/rc3/PROVIDER_POLICY_REVIEW.md`). TPUs are not CUDA devices and do not run
GGUF/llama.cpp; this notebook uses bf16 weights with vLLM's TPU backend and tensor parallelism.

Memory is estimated **per chip**, not from aggregate HBM: weights are sharded across chips, KV heads only across
`min(chips, kv_heads)` (extra chips hold replicas), and XLA needs workspace of its own. The estimate refuses a model
that does not fit *before* anything is downloaded. If you cannot get a working runtime quickly, stop: a GPU notebook or a
local machine is the dependable route.
""", "Kaggle Terms of Use and TPU/compute policies", "kaggle", "qwen2.5-32b-bf16", TPU_SOURCES, 8192,
                        "TPU (experimental)")
    cells += [code(TPU_INSTALL_CELL), code(TPU_START_CELL),
              code(WAIT_READY + '\nwait_ready("http://127.0.0.1:8000/v1", server, timeout_s=3600)\n'), *_tail()]
    return notebook(cells, accelerator="TPU (experimental)")


TARGETS = {
    ROOT / "workers" / "kaggle-gpu" / "airag_worker_kaggle_gpu.ipynb": kaggle_gpu,
    ROOT / "workers" / "kaggle-tpu" / "airag_worker_kaggle_tpu.ipynb": kaggle_tpu,
    ROOT / "workers" / "colab" / "airag_worker_colab.ipynb": colab,
}


def render(fn) -> str:
    return json.dumps(fn(), indent=1, ensure_ascii=False) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="exit 1 if a committed notebook is stale")
    args = ap.parse_args()
    stale = []
    for path, fn in TARGETS.items():
        text = render(fn)
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                stale.append(str(path.relative_to(ROOT)))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            print("wrote", path.relative_to(ROOT))
    if stale:
        print("stale notebooks (run scripts/build_notebooks.py):", ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
