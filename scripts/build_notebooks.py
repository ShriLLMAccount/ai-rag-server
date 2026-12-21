#!/usr/bin/env python3
"""Generate the notebook worker templates under workers/ (single source of truth).

Run:  python scripts/build_notebooks.py          # write notebooks
      python scripts/build_notebooks.py --check  # fail if committed notebooks are stale

The notebooks are TEMPLATES. None of them has been run on Kaggle or Colab hardware by the
project; every hardware/runtime-specific setting is marked UNVERIFIED.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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
                    "--max-session-hours", str(MAX_SESSION_HOURS)],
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

# Kaggle GPU (2x T4)
# ---------------------------------------------------------------------------------------------
def kaggle_gpu() -> dict:
    return notebook([
        md("""
# AIRAG worker — Kaggle GPU (2× T4) — TEMPLATE, UNVERIFIED

Serves one coding model from an OpenAI-compatible server inside this session and connects it to
your AIRAG server as a **worker pool** provider. Not run on Kaggle by the project: model ids,
package versions, memory settings and throughput are **unverified**.

| Option | Backend | Notes (unverified) |
|---|---|---|
| `qwen2.5-coder-32b-awq` | vLLM, tensor parallel 2, fp16 | AWQ 4-bit weights ≈ 19 GB across 2×16 GB; context limited to fit KV cache |
| `qwen3-coder-30b-a3b-gguf` | llama.cpp, split across both GPUs | MoE, ~3B active parameters; Q4 GGUF |
| `deepseek-coder-v2-lite-gguf` | llama.cpp | 16B MoE (~2.4B active); Q4/Q5 GGUF |

T4 GPUs (compute capability 7.5) have no bfloat16 support; use fp16. Check that the vLLM version
you install still supports this GPU generation.
"""),
        md(RULES),
        code(gate("Kaggle Terms of Use and notebook/compute policies")),
        code(secret_cell("kaggle")),
        code('''
# Choose the model. All ids are UNVERIFIED placeholders taken from public model listings;
# confirm the repository names, licences and file names before running.
MODEL_OPTION = "qwen2.5-coder-32b-awq"

MODELS = {
    "qwen2.5-coder-32b-awq": {"backend": "vllm", "hf_repo": "Qwen/Qwen2.5-Coder-32B-Instruct-AWQ",
                              "served_name": "qwen2.5-coder-32b", "max_model_len": 8192},
    "qwen3-coder-30b-a3b-gguf": {"backend": "llamacpp", "hf_repo": "<org>/Qwen3-Coder-30B-A3B-Instruct-GGUF",
                                 "gguf_file": "<file>-Q4_K_M.gguf", "served_name": "qwen3-coder-30b-a3b",
                                 "ctx": 16384},
    "deepseek-coder-v2-lite-gguf": {"backend": "llamacpp", "hf_repo": "<org>/DeepSeek-Coder-V2-Lite-Instruct-GGUF",
                                    "gguf_file": "<file>-Q5_K_M.gguf", "served_name": "deepseek-coder-v2-lite",
                                    "ctx": 16384},
}
M = MODELS[MODEL_OPTION]
VLLM_VERSION = ""          # pin a version you have checked supports T4 (sm_75); UNVERIFIED
LLAMA_CPP_REF = ""         # pin a llama.cpp release tag; UNVERIFIED
HF_REVISION = ""           # 40-hex commit of the model repository you reviewed (required)
MODEL_SHA256 = ""          # optional but recommended for GGUF files: SHA-256 of the file you reviewed
print(M)
'''),
        code('''
# Install the inference backend (pinned versions are your responsibility; nothing is piped to a shell).
import subprocess, sys
if M["backend"] == "vllm":
    assert VLLM_VERSION, "set VLLM_VERSION"
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", f"vllm=={VLLM_VERSION}"], check=True)
else:
    assert LLAMA_CPP_REF, "set LLAMA_CPP_REF"
    subprocess.run(["git", "clone", "--depth", "1", "--branch", LLAMA_CPP_REF,
                    "https://github.com/ggml-org/llama.cpp", "llama.cpp"], check=True)
    subprocess.run(["cmake", "-S", "llama.cpp", "-B", "llama.cpp/build", "-DGGML_CUDA=ON",
                    "-DCMAKE_CUDA_ARCHITECTURES=75", "-DLLAMA_CURL=OFF"], check=True)
    subprocess.run(["cmake", "--build", "llama.cpp/build", "--target", "llama-server", "-j", "4"], check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "huggingface_hub"], check=True)
'''),
        code(VERIFY_MODEL),
        code('''
# Start the inference server on 127.0.0.1:8000 (session-local only).
import subprocess, sys
require_revision(HF_REVISION)
log = open("server.log", "w")
if M["backend"] == "vllm":
    cmd = [sys.executable, "-m", "vllm.entrypoints.openai.api_server",
           "--model", M["hf_repo"], "--revision", HF_REVISION, "--served-model-name", M["served_name"],
           "--host", "127.0.0.1", "--port", "8000",
           "--tensor-parallel-size", "2", "--dtype", "half", "--quantization", "awq",
           "--max-model-len", str(M["max_model_len"]), "--gpu-memory-utilization", "0.92",
           "--disable-log-requests"]
else:
    from huggingface_hub import hf_hub_download
    path = hf_hub_download(M["hf_repo"], M["gguf_file"], revision=HF_REVISION)
    verify_model_file(path, MODEL_SHA256)
    cmd = ["llama.cpp/build/bin/llama-server", "-m", path, "--alias", M["served_name"],
           "--host", "127.0.0.1", "--port", "8000", "-c", str(M["ctx"]),
           "-ngl", "999", "--split-mode", "layer", "--tensor-split", "1,1", "--parallel", "1"]
server = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
print("started inference server, pid", server.pid)
'''),
        code(WAIT_READY + '\nwait_ready("http://127.0.0.1:8000/v1", server)\n'),
        code(FETCH_CLIENT),
        code(RUN_WORKER),
    ], accelerator="GPU T4 x2")


# ---------------------------------------------------------------------------------------------
# Kaggle TPU (v5e-8)
# ---------------------------------------------------------------------------------------------
def kaggle_tpu() -> dict:
    return notebook([
        md("""
# AIRAG worker — Kaggle TPU v5e-8 — TEMPLATE, UNVERIFIED

Serves **Qwen2.5-32B-Instruct** with vLLM's TPU backend (tensor parallel across 8 chips,
bfloat16 ≈ 64 GB of weights in 128 GB of HBM) and connects it to AIRAG as a worker pool.
Not run on a TPU by the project. The TPU build of vLLM, its package name and the first-request
compilation time are **unverified**; expect long warm-up while graphs compile.
"""),
        md(RULES),
        code(gate("Kaggle Terms of Use and TPU/compute policies")),
        code(secret_cell("kaggle")),
        code('''
HF_REPO = "Qwen/Qwen2.5-32B-Instruct"       # UNVERIFIED: confirm the repository and licence
SERVED_NAME = "qwen2.5-32b"
MAX_MODEL_LEN = 8192
VLLM_TPU_PACKAGE = ""   # the vLLM TPU distribution and version you verified, e.g. "vllm-tpu==<version>"
HF_REVISION = ""        # 40-hex commit of the model repository you reviewed (required)
'''),
        code(VERIFY_MODEL),
        code('''
import subprocess, sys
assert VLLM_TPU_PACKAGE, "set VLLM_TPU_PACKAGE after checking the current vLLM TPU installation docs"
subprocess.run([sys.executable, "-m", "pip", "install", "-q", VLLM_TPU_PACKAGE], check=True)
'''),
        code('''
import subprocess, sys
require_revision(HF_REVISION)
log = open("server.log", "w")
server = subprocess.Popen([sys.executable, "-m", "vllm.entrypoints.openai.api_server",
                           "--model", HF_REPO, "--revision", HF_REVISION, "--served-model-name", SERVED_NAME,
                           "--host", "127.0.0.1", "--port", "8000",
                           "--tensor-parallel-size", "8", "--max-model-len", str(MAX_MODEL_LEN),
                           "--disable-log-requests"], stdout=log, stderr=subprocess.STDOUT)
print("started inference server, pid", server.pid)
'''),
        code(WAIT_READY + '\nwait_ready("http://127.0.0.1:8000/v1", server, timeout_s=3600)\n'),
        code(FETCH_CLIENT),
        code(RUN_WORKER),
    ], accelerator="TPU v5e-8")


# ---------------------------------------------------------------------------------------------
# Colab
# ---------------------------------------------------------------------------------------------
def colab() -> dict:
    return notebook([
        md("""
# AIRAG worker — Google Colab — TEMPLATE, UNVERIFIED, POSSIBLY NOT PERMITTED

**Read this first.** Colab's terms restrict some uses of its compute, particularly on the free
tier, and may not allow using a notebook as a backend for another application. The project could
not verify the current terms. **Do not run this unless you have confirmed that your Colab plan
permits it.** If in doubt, use a machine you control (see `workers/local/`).

This template serves a smaller GGUF coding model with llama.cpp on a single GPU.
"""),
        md(RULES),
        code(gate("Colab Terms of Service, FAQ and your plan's usage limits")),
        code(secret_cell("colab")),
        code('''
HF_REPO = "<org>/<model>-GGUF"     # UNVERIFIED placeholder: a coding model that fits your GPU
GGUF_FILE = "<file>-Q4_K_M.gguf"
SERVED_NAME = "colab-coder"
CTX = 8192
LLAMA_CPP_REF = ""                 # pin a llama.cpp release tag
HF_REVISION = ""                   # 40-hex commit of the model repository you reviewed (required)
MODEL_SHA256 = ""                  # optional but recommended: SHA-256 of the GGUF file you reviewed
'''),
        code(VERIFY_MODEL),
        code('''
import subprocess, sys
assert LLAMA_CPP_REF, "set LLAMA_CPP_REF"
subprocess.run(["git", "clone", "--depth", "1", "--branch", LLAMA_CPP_REF,
                "https://github.com/ggml-org/llama.cpp", "llama.cpp"], check=True)
subprocess.run(["cmake", "-S", "llama.cpp", "-B", "llama.cpp/build", "-DGGML_CUDA=ON", "-DLLAMA_CURL=OFF"], check=True)
subprocess.run(["cmake", "--build", "llama.cpp/build", "--target", "llama-server", "-j", "4"], check=True)
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "huggingface_hub"], check=True)
'''),
        code('''
import subprocess
from huggingface_hub import hf_hub_download
require_revision(HF_REVISION)
path = hf_hub_download(HF_REPO, GGUF_FILE, revision=HF_REVISION)
verify_model_file(path, MODEL_SHA256)
log = open("server.log", "w")
server = subprocess.Popen(["llama.cpp/build/bin/llama-server", "-m", path, "--alias", SERVED_NAME,
                           "--host", "127.0.0.1", "--port", "8000", "-c", str(CTX), "-ngl", "999",
                           "--parallel", "1"], stdout=log, stderr=subprocess.STDOUT)
print("started inference server, pid", server.pid)
'''),
        code(WAIT_READY + '\nwait_ready("http://127.0.0.1:8000/v1", server)\n'),
        code(FETCH_CLIENT.replace("/kaggle/input/<your-dataset>/airag_worker.py",
                                  "/content/drive/MyDrive/<folder>/airag_worker.py")),
        code(RUN_WORKER),
    ], accelerator="GPU")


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
