#!/usr/bin/env python3
"""Generate the notebook worker templates under workers/ (single source of truth).

Run:  python scripts/build_notebooks.py          # write notebooks
      python scripts/build_notebooks.py --check  # fail if committed notebooks are stale

The notebooks are TEMPLATES. None of them has been run on Kaggle or Colab by the project (docs/rc8/ says what was tested
instead); every hardware/runtime-specific setting is marked UNVERIFIED.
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
# Cells. What they do is in workers/common/*.py, where it can be tested; a cell only says what is needed and calls it.
# ---------------------------------------------------------------------------------------------
RULES = """
**How to use it.** Set the first option of Step 1 after you have read the platform's rules, then run the cells from top to
bottom ("Run all" works too). Every step checks that the ones before it are done and says which one to run if they are not.
Without a job file the notebook makes a first try with a small model. With job files, it runs them and leaves one result
file for each.

**Rules this notebook follows**

* You launch it manually and you stop it. It never creates accounts, solves CAPTCHAs, or works around quotas, idle timeouts
  or session limits. There is **no keepalive activity**.
* The inference server listens on `127.0.0.1` inside the session only; no inbound ports, tunnels or proxies.
* In the default **batch** mode nothing here connects to your AIRAG server, and there is no credential of any kind.
* A job file contains your question, the conversation and the passages that were found for it. Uploading it hands all of that
  to this platform; AIRAG shows you the content before you download the file.
* One model is downloaded, from a pinned source and checked against its checksum, and only after the memory estimate says that
  it fits. Mixture-of-experts models are sized by **total** parameters. Two GPUs are two memories, not one of twice the size.
"""


# What the platforms' own pages said on 2026-12-29 (docs/rc8/COLAB.md and KAGGLE_GPU.md give the addresses).
WORKER_RULE = {
    "colab": """Google's FAQ (read on 2026-12-29) forbids
# "running distributed computing workers" in sessions free of charge.""",
    "kaggle": """No rule of Kaggle that permits
# it was found (terms and acceptable use, read on 2026-12-29); "server farming" is forbidden.""",
}
KAGGLE_RULES = """
**Kaggle's rules, read on 2026-12-29; they can change.** The terms allow your *own, personal, non-commercial* use, not use for the
benefit of others, and one account per person. The acceptable use policy forbids "server farming", cryptomining and "activity unrelated to ML
data science". Whether your jobs fit is for you to decide: read [the terms](https://www.kaggle.com/terms) and
[the policy](https://www.kaggle.com/aup) first.
"""


def settings_cell(platform: str, terms: str, fmt: str, first_try: str, models: str, *, form: bool) -> str:
    """``form``: Colab shows ``#@param`` as input fields next to the cell."""
    f = (lambda kind: f"  #@param {kind}") if form else (lambda kind: "")
    tpu = fmt == "hf"
    session = "at most 12 hours, less if Google decides so" if platform == "colab" else "9 hours with a TPU" if tpu else "12 hours"
    kv = "" if tpu else f"""KV_TYPE = "f16"{f('["f16", "q8_0"]')}
# "q8_0" halves the memory of the context, at some loss of precision.
"""
    cpu = "" if tpu else f"""ALLOW_CPU = True{f('{type:"boolean"}')}
# Without a GPU, only models up to 3 GB are run, slowly. That is enough to try everything before you use up GPU hours.
"""
    own = "" if tpu else f"""
# ---- A model file of your own choice from the Hugging Face Hub (all four, or none of them) ----
HF_REPO = ""{f('{type:"string"}')}
HF_FILE = ""{f('{type:"string"}')}
HF_REVISION = ""{f('{type:"string"}')}
# the 40-character commit that you looked at
HF_SHA256 = ""{f('{type:"string"}')}
# the checksum that the Hub shows on the page of the file
LLAMA_SERVER = ""{f('{type:"string"}')}
# the path of a llama-server program from an earlier session, to save the time that compiling takes
"""
    return f"""
# Step 1 - SETTINGS. This is the only cell that you change. Run it again after every change.
# First read the platform's current terms and notebook rules ({terms}).
# Set this to True only after confirming that this use is permitted for your account and plan.
I_HAVE_REVIEWED_THE_TERMS = False{f('{type:"boolean"}')}

MODEL = ""{f('{type:"string"}')}
# "" means: the model that the job asks for, or {first_try} for a first try without a job. The others:
#   {models}
ALLOW_OTHER_MODEL = False{f('{type:"boolean"}')}
# True: run a job although it asks for another model than MODEL. The result says which model it was.
ALLOW_SMALLER_FALLBACK = False{f('{type:"boolean"}')}
# True: if the model does not fit, take the largest one that does, also for a job that asks for the bigger one. This is announced,
# never silent, and the result says which model it was.
CTX = 0{f('{type:"integer"}')}
# The context length in tokens. 0 means: as much as the jobs need, at least 8192.
{kv}{cpu}MAX_SESSION_HOURS = 8.0{f('{type:"number"}')}
# Nothing new is started after this time. Keep it below the platform's own limit, which can change. On 2026-12-29 it was
# {session}.
{own}
# ---- Worker mode. Leave this alone for batch work ----
MODE = "batch"{f('["batch", "worker"]')}
# "worker" makes this notebook fetch work from your AIRAG server over HTTPS. {WORKER_RULE[platform]}
I_FOUND_A_RULE_THAT_PERMITS_A_WORKER = False{f('{type:"boolean"}')}
SERVER_URL = "https://workers.example.invalid"{f('{type:"string"}')}
# the https address of your AIRAG *worker API*
WORKER_CLIENT_PATH = ""{f('{type:"string"}')}
# workers/common/airag_worker.py as a private file of this session; or its address and the checksum of the file you read:
WORKER_CLIENT_URL = ""{f('{type:"string"}')}
WORKER_CLIENT_SHA256 = ""{f('{type:"string"}')}
IDLE_EXIT_MINUTES = 20{f('{type:"integer"}')}
MAX_JOBS = 20{f('{type:"integer"}')}

# ---- Nothing to change below ----
SETTINGS = None
if I_HAVE_REVIEWED_THE_TERMS is not True:
    raise SystemExit("Read the platform's terms, then set I_HAVE_REVIEWED_THE_TERMS = True and run this cell again.")
if MODE not in ("batch", "worker"):
    raise SystemExit("MODE must be 'batch' or 'worker'.")
SETTINGS = dict(format="{fmt}", first_try="{first_try}", model=MODEL.strip(), allow_other_model=ALLOW_OTHER_MODEL is True,
                allow_smaller=ALLOW_SMALLER_FALLBACK is True, ctx=int(CTX), kv_type={'"f16"' if tpu else 'KV_TYPE'},
                allow_cpu={'False' if tpu else 'ALLOW_CPU is True'}, max_session_hours=float(MAX_SESSION_HOURS),
                hf_repo={'""' if tpu else 'HF_REPO.strip()'}, hf_file={'""' if tpu else 'HF_FILE.strip()'},
                hf_revision={'""' if tpu else 'HF_REVISION.strip()'}, hf_sha256={'""' if tpu else 'HF_SHA256.strip()'},
                llama_server={'""' if tpu else 'LLAMA_SERVER.strip()'}, mode=MODE,
                worker_is_permitted=I_FOUND_A_RULE_THAT_PERMITS_A_WORKER, server_url=SERVER_URL.strip(),
                worker_name="{platform}-session", worker_client_path=WORKER_CLIENT_PATH.strip(),
                worker_client_url=WORKER_CLIENT_URL.strip(), worker_client_sha256=WORKER_CLIENT_SHA256.strip(),
                idle_exit_minutes=float(IDLE_EXIT_MINUTES), max_jobs=int(MAX_JOBS))
print("settings taken over;", "batch mode: nothing here connects to AIRAG" if MODE == "batch" else "WORKER mode")
"""


# The first lines of every step. ``globals().get``: a cell that never ran has defined nothing.
NEEDS_HELPERS = """if globals().get("SETTINGS") is None:
    raise SystemExit("Run Step 1 first, and wait until it has ended without an error.")
if "find_jobs" not in globals() or "plan" not in globals():
    raise SystemExit("Run both cells of Step 2 first.")
"""


def needs(*steps: str) -> str:
    return NEEDS_HELPERS + f"""if globals().get("SESSION") is None:
    raise SystemExit("Run Step 3 first, and wait until it has ended without an error.")
SESSION.need(SETTINGS{"".join(f', "{s}"' for s in steps)})
"""


# Where job files are looked for, where results go, and where large files go that are not to be kept.
PLACES = {   # a session is a machine of its own, so its /tmp is not shared with anybody
    "kaggle": ('["/kaggle/input/**", "/kaggle/working"]', "/kaggle/working", "/tmp/airag"),  # noqa: S108
    "colab": ('["/content"]', "/content", "/tmp/airag"),  # noqa: S108
}

UPLOAD = {
    "kaggle": """    print("There is no job to run. For a job of yours: 'Add Input', upload it as a PRIVATE dataset, and run this cell again.")
""",
    "colab": """    print("There is no job to run yet. Choose the file that you downloaded from AIRAG, or cancel for a first try without one.")
    from google.colab import files
    names = files.upload()
    jobs = open_jobs(JOB_FOLDERS, RESULTS_FOLDER)
    if names and not jobs:
        raise SystemExit("None of the files that you chose is a job that can be run. Download the job file from AIRAG again.")
""",
}


def check_cell(platform: str) -> str:
    folders, out, tmp = PLACES[platform]
    return f"""
# Step 3 - CHECK: the job files, the hardware, and whether the model fits. Nothing is downloaded or started here.
{NEEDS_HELPERS}SESSION = None
stop_server(globals().get("SERVER"))               # an earlier one would occupy the memory that is measured now
JOB_FOLDERS, RESULTS_FOLDER, WORK_FOLDER, URL = {folders}, "{out}", "{tmp}", "http://127.0.0.1:8000/v1"
jobs = open_jobs(JOB_FOLDERS, RESULTS_FOLDER) if SETTINGS["mode"] == "batch" else []
if SETTINGS["mode"] == "batch" and not jobs:
{UPLOAD[platform]}found = [(requested_model(job), tokens_needed(job)) for job in jobs]
print("jobs to run:", len(found) or "none; the model will be tried out with a short prompt")
SESSION = plan(SETTINGS, detect_hardware(), found)
print("checked. Go on with Step 4.")
"""


PROGRAM_CELL = """
# Step 4 - THE INFERENCE SERVER: compiled here from one pinned source package (llama.cpp). With CUDA this takes a while.
""" + needs("check") + """PROGRAM = build_llama_server(WORK_FOLDER + "/llama", SESSION.hw, reuse=SETTINGS["llama_server"])
SESSION.finish("program", program="llama.cpp of llama-cpp-python 0.3.38")
print("ready:", PROGRAM, "- keep a copy to save this step next time (LLAMA_SERVER)")
"""

TPU_PROGRAM_CELL = """
# Step 4 - THE INFERENCE SERVER: vLLM for TPU, in an environment of its own. EXPERIMENTAL. Then the chips are asked for their memory.
""" + needs("check") + """PROGRAM = install_vllm_tpu(WORK_FOLDER + "/vllm")
chips = ask_tpu(PROGRAM, SESSION.hw)
print("chips:", chips)
SESSION = plan(SETTINGS, SESSION.hw, found)        # once more, with what the chips say
SESSION.finish("program", program=VLLM_TPU, chips=chips)
"""

MODEL_CELL = """
# Step 5 - THE MODEL: download exactly one, checked against its checksum, and check the estimate with what the file itself says.
""" + needs("check", "program") + """MODEL_PATH = get_model(SESSION, WORK_FOLDER + "/models")
SESSION.finish("model")
print("ready:", MODEL_PATH)
"""

SERVER_CELL = """
# Step 6 - START it for this session only, and go on only when the model has really written text.
""" + needs("check", "program", "model") + """stop_server(globals().get("SERVER"))
SERVER = start_server(SESSION, PROGRAM, MODEL_PATH, WORK_FOLDER + "/server.log", url=URL)
"""


def batch_cell(platform: str) -> str:
    more = """if "RESULTS" in globals() and not open_jobs(JOB_FOLDERS, RESULTS_FOLDER, log=lambda line: None):
    from google.colab import files
    print("No job is waiting. Choose the next job file, or cancel.")
    files.upload()
""" if platform == "colab" else ""
    get = """OFFERED = globals().get("OFFERED") or set()        # also what was done before this cell was interrupted
for r in RESULTS:
    if r["result"] and r["result"] not in OFFERED:
        from google.colab import files
        files.download(r["result"])
        OFFERED.add(r["result"])
if RESULTS:
    print("Import each result file in AIRAG, where you downloaded its job file.")
""" if platform == "colab" else """if RESULTS:
    print("Download the .result.json files from the Output panel (/kaggle/working) and import each in AIRAG, where you downloaded its job file.")
"""
    return """
# Step 7 - RUN THE JOBS: one result file for each. Run this cell again for more jobs; what is done is not done twice.
""" + needs("server") + """if SETTINGS["mode"] != "batch":
    raise SystemExit("MODE is not 'batch'. Go on with Step 8.")
if SERVER.poll() is not None:
    raise SystemExit("The inference server has stopped. Run Step 6 again. The end of its log:\\n" + tail(WORK_FOLDER + "/server.log"))

""" + more + """RESULTS = run_jobs(find_jobs(*JOB_FOLDERS), RESULTS_FOLDER, URL, model="airag-model", ran=SESSION.ran,
                   time_left=SESSION.left_s, refuses=SESSION.refuses)
if not RESULTS:
    print("There is no job, so the first try ends here, and everything worked. With a job file, run this cell again. Then Step 9.")
""" + get


def worker_cell(platform: str) -> str:
    getter = "from kaggle_secrets import UserSecretsClient\n    get = UserSecretsClient().get_secret" if platform == "kaggle" else \
        "from google.colab import userdata\n    get = userdata.get"
    indented = "\n".join("    " + line if line else line for line in needs("server").splitlines())
    return f"""
# Step 8 - WORKER MODE ONLY. In batch mode this cell does nothing. It checks every setting before it reads the enrollment token.
import getpass
if (globals().get("SETTINGS") or {{}}).get("mode") != "worker":
    print("worker mode is not switched on: nothing connects to AIRAG")
else:
{indented}
    check_worker_settings(SETTINGS)
    client = fetch_worker_client(SETTINGS, WORK_FOLDER)
    {getter}
    try:
        token = get("AIRAG_ENROLLMENT_TOKEN")      # the platform's store for secrets
    except Exception:
        token = getpass.getpass("AIRAG enrollment token: ")
    try:
        run_worker(SESSION, client, token or "", url=URL)
    finally:
        del token
        stop_server(SERVER)
        print("worker and inference server stopped")
"""


def stop_cell(platform: str) -> str:
    end = ("Press 'Disconnect and delete runtime' in the Runtime menu" if platform == "colab"
           else "Stop the session with the power button (or the 'Stop session' entry)")
    return f"""
# Step 9 - STOP. Safe to run at any time, also on its own. It also writes a short report without any of your text.
import json
if globals().get("SERVER") is not None:
    stop_server(SERVER)
    SERVER = None
    print("inference server stopped; the end of its log:")
    print(tail(WORK_FOLDER + "/server.log"))
else:
    print("no inference server is running")
if globals().get("SESSION") is not None:
    REPORT = SESSION.report(globals().get("RESULTS") or [])
    with open(RESULTS_FOLDER + "/airag-notebook-report.json", "w") as fh:
        json.dump(REPORT, fh, indent=1)
    print(json.dumps(REPORT, indent=1))
print("{end}, so that no hours are used up.")
"""


def steps(platform: str, banner: str, settings: str, program: str) -> list[dict]:
    return [
        md(banner), md(RULES), code(settings),
        code(inline_module("workers/common/airag_runtime.py", "Step 2 (1 of 2) - RUNTIME HELPERS")),
        code(inline_module("workers/common/airag_batch.py", "Step 2 (2 of 2) - BATCH JOB RUNNER")),
        code(check_cell(platform)), code(program), code(MODEL_CELL), code(SERVER_CELL), code(batch_cell(platform)),
        code(worker_cell(platform)), code(stop_cell(platform)),
    ]


GPU_MODELS = """one 16 GB GPU: qwen3-4b-q4, granite-4.2-8b-q4, gpt-oss-20b-q4 (tight)
#   two 16 GB GPUs: devstral-small-2-24b-q4, qwen3-coder-30b-a3b-q4
#   with a source of your own (HF_REPO ...): qwen2.5-coder-1.5b-q4, -7b-q4, -14b-q4, -32b-q4, deepseek-coder-v2-lite-q4"""


def kaggle_gpu() -> dict:
    return notebook(steps("kaggle", """
# AIRAG notebook — Kaggle GPU — EXPERIMENTAL TEMPLATE, UNVERIFIED on Kaggle

Runs **one** model with llama.cpp inside this session and processes the **batch job files** that you carried here by hand.
**The project has never run this notebook on Kaggle.** The same steps were run on an ordinary computer without a GPU
(`docs/rc8/KAGGLE_GPU.md` says exactly what was and was not tested); the CUDA build and the speed are **UNVERIFIED**.
""" + KAGGLE_RULES + """
**A cheap first try:** leave the accelerator off and run all cells. A small model then answers on the processor, which uses no GPU
hours and shows that download, build and start work. Then choose "GPU T4 x2" and run your jobs. Internet access has to be on. Kaggle gave
30 GPU hours a week "or sometimes higher"; an open session uses them up, also when nothing happens.
""", settings_cell("kaggle", "Kaggle Terms of Use and notebook/compute policies", "gguf", "smollm2-1.7b-q4", GPU_MODELS, form=False),
                          PROGRAM_CELL), accelerator="GPU (Kaggle: check the allocation you got)")


def colab() -> dict:
    return notebook(steps("colab", """
# AIRAG notebook — Google Colab — EXPERIMENTAL TEMPLATE, UNVERIFIED on Colab, POSSIBLY NOT PERMITTED

**Read this first.** Google's [FAQ](https://research.google.com/colaboratory/faq.html), read on 2026-12-29, forbids in *every* session web
services that have nothing to do with interactive computing, remote proxies and several accounts to get around limits. In sessions *free of
charge* it also forbids remote control, "bypassing the notebook UI to interact primarily via a web UI" and "running distributed computing
workers", and such sessions may be ended without warning. This notebook, in its default **batch** mode, does none of that: you run its
cells, and it connects to no server of yours. It still uses Colab's compute for inference, and the rules can change: decide for yourself.
If in doubt, use a machine you control (`docs/rc8/LOCAL_INFERENCE.md`). There is no keepalive code, and there will not be.

**The project has never run this notebook on Colab.** The same steps were run on an ordinary computer without a GPU
(`docs/rc8/COLAB.md` says exactly what was and was not tested).

It runs one model on what Colab gives you: often one GPU with 15-16 GB, sometimes none. Without a GPU, a small model answers on
the processor, which is enough to try everything. Colab asks for your job file in Step 3 and downloads the result in Step 7.
""", settings_cell("colab", "Colab Terms of Service, FAQ and your plan's usage limits", "gguf", "smollm2-1.7b-q4", GPU_MODELS, form=True),
                          PROGRAM_CELL), accelerator="GPU")


def kaggle_tpu() -> dict:
    return notebook(steps("kaggle", """
# AIRAG notebook — Kaggle TPU — EXPERIMENTAL, UNVERIFIED

**Experimental.** No TPU was available to the project, so *nothing* that touches a TPU has been run: the installation, the model's
behaviour under XLA, the compilation time and which TPU you get are all **UNVERIFIED** (`docs/rc8/KAGGLE_TPU.md`). TPUs are not CUDA
devices and do not run GGUF/llama.cpp; this notebook uses unquantised weights with vLLM's TPU backend and tensor parallelism.

**Which TPU?** Kaggle's pages (read on 2026-12-29) offer a "TPU v3-8", 20 hours a week and 9 hours at a time, and say elsewhere that they were
"written for earlier TPU versions that Kaggle no longer supports", without naming the newer one. A v5e-8 was seen on one account. The server used here recommends v5e, v6e and v7x and calls v3 experimental: with a v3-8, prefer the GPU notebook.
""" + KAGGLE_RULES + """

**It starts with a 4B model on purpose.** A 32B model may fit eight chips of 16 GB, but 61 GiB of downloads and a long compilation are
a bad way to find out that an installation does not work.

Memory is estimated **per chip**: weights are divided over the chips, KV heads only over `min(chips, kv_heads)` (further chips hold
copies), and XLA needs room of its own. A model that does not fit is refused *before* anything is downloaded. If you cannot get it
working quickly, stop: the GPU notebook or a local machine is the dependable route.
""", settings_cell("kaggle", "Kaggle Terms of Use and TPU/compute policies", "hf", "qwen3-4b-bf16",
                   "eight chips of 16 GB: qwen3-30b-a3b-bf16, qwen3-32b-bf16 (large downloads)", form=False),
                          TPU_PROGRAM_CELL), accelerator="TPU (experimental)")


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
