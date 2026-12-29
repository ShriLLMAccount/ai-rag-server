"""The notebooks: their cells are EXECUTED here, with a scripted inference server and a small registry of our own.

This is not GPU/TPU validation: no accelerator exists in this environment, and nothing here was run on Kaggle or Colab. What is
tested: the order of the steps is enforced, nothing is downloaded or started before the checks have passed, the default mode
makes no connection to AIRAG, worker mode cannot start by accident, a whole batch run works, and the inlined helper code is
exactly the repository's current source. ``docs/rc8/COLAB.md`` describes the run with the real server and a real model.
"""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import re
import struct
import subprocess
import sys
import threading
import time
import types
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import airag_batch as nb
import airag_runtime as rt
import pytest

from fixtures.servers import free_port

ROOT = Path(__file__).resolve().parents[2]
NOTEBOOKS = {p.parent.name: p for p in sorted((ROOT / "workers").glob("*/*.ipynb"))}
GPU_NOTEBOOKS = ["kaggle-gpu", "colab"]
SERVER = ROOT / "tests" / "fixtures" / "fake_llama_server.py"
T4 = 15360 * rt.MIB


def cells(name: str, kind: str = "code") -> list[str]:
    return ["".join(c["source"]) for c in json.loads(NOTEBOOKS[name].read_text())["cells"] if c["cell_type"] == kind]


def t4s(n: int) -> rt.Hardware:
    return rt.Hardware(gpus=[rt.Gpu("Tesla T4", T4, T4 - 258 * rt.MIB, "7.5") for _ in range(n)], cpu_count=4, ram_b=29 * rt.GIB,
                       ram_free_b=26 * rt.GIB, disk_free_b=60 * rt.GIB)


CPU = rt.Hardware(cpu_count=4, ram_b=12 * rt.GIB, ram_free_b=11 * rt.GIB, disk_free_b=60 * rt.GIB)


# --- a registry with one small "model" ----------------------------------------------------------------------------------------
def gguf(layers: int = 24, kv: int = 32, heads: int = 32, emb: int = 2048) -> bytes:
    def s(x: str) -> bytes:
        return struct.pack("<Q", len(x)) + x.encode()

    kvs = [("general.architecture", 8, s("llama")), *((f"llama.{k}", 4, struct.pack("<I", v)) for k, v in (
        ("block_count", layers), ("attention.head_count", heads), ("attention.head_count_kv", kv), ("embedding_length", emb)))]
    return b"GGUF" + struct.pack("<IQQ", 3, 0, len(kvs)) + b"".join(s(k) + struct.pack("<I", t) + v for k, t, v in kvs) + b"\0" * 5000


class Registry:
    """Answers like Docker Hub: a token, a manifest, and files that a second host (another port) delivers."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.blobs = {"sha256:" + hashlib.sha256(b).hexdigest(): b for b in files.values()}
        layers = [{"mediaType": "application/vnd.cncf.model.weight.v1.raw", "digest": "sha256:" + hashlib.sha256(b).hexdigest(),
                   "size": len(b), "annotations": {"org.cncf.model.filepath": n}} for n, b in files.items()]
        self.manifest = json.dumps({"layers": layers}).encode()
        self.digest = "sha256:" + hashlib.sha256(self.manifest).hexdigest()
        self.seen: list[tuple[str, str, dict[str, str]]] = []
        self.cut = 0          # deliver only so many bytes, this many times
        self.cuts = 0
        self.status = 0       # answer everything but the token with this
        self.spoil = False    # deliver other bytes than asked for
        self.hub, self.store = self._serve("hub"), self._serve("store")

    def _serve(self, who: str) -> http.server.ThreadingHTTPServer:
        reg = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def do_GET(self) -> None:
                reg.seen.append((who, self.path, dict(self.headers)))
                if self.path.startswith("/token"):
                    return self.reply(200, b'{"token": "synthetic"}')
                if reg.status:
                    return self.reply(reg.status, b"{}")
                if "/manifests/" in self.path:
                    return self.reply(200, reg.manifest)
                digest = self.path.rsplit("/", 1)[-1]
                if who == "hub":
                    self.send_response(307)
                    self.send_header("Location", f"http://127.0.0.1:{reg.store.server_address[1]}/{digest}")
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                data = reg.blobs[digest]
                start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
                part = (b"x" * len(data) if reg.spoil else data)[start:]
                cut = reg.cut and reg.cuts > 0
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(part)))
                self.end_headers()
                if cut:
                    reg.cuts -= 1
                    self.wfile.write(part[:reg.cut])
                    self.wfile.flush()
                    self.connection.close()
                    return None
                self.wfile.write(part)
                return None

            def reply(self, status: int, data: bytes) -> None:
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv

    @property
    def options(self) -> dict[str, Any]:
        base = f"http://127.0.0.1:{self.hub.server_address[1]}"
        return {"registry": base + "/v2", "auth": base + "/token"}

    def close(self) -> None:
        for s in (self.hub, self.store):
            s.shutdown()
            s.server_close()


@pytest.fixture
def registry() -> Iterator[Registry]:
    r = Registry({"tiny.gguf": gguf()})
    yield r
    r.close()


# --- a notebook session ---------------------------------------------------------------------------------------------------------
class Notebook:
    """Runs the cells of a notebook in one namespace, as a kernel does, with folders of its own."""

    def __init__(self, name: str, tmp: Path, hw: rt.Hardware = CPU, registry: Registry | None = None) -> None:
        self.name, self.tmp, self.hw, self.registry = name, tmp, hw, registry
        self.jobs, self.out = tmp / "jobs", tmp / "out"
        self.jobs.mkdir(exist_ok=True)
        self.out.mkdir(exist_ok=True)
        self.url = f"http://127.0.0.1:{free_port()}/v1"
        self.ns: dict[str, Any] = {"__name__": "__main__"}
        self.uploads: list[Path] = []
        self.secrets: list[str] = []
        self.downloads: list[str] = []

    def source(self, step: str) -> str:
        found = [c for c in cells(self.name) if c.startswith(f"# Step {step}")]
        assert len(found) == 1, step
        return found[0]

    def run(self, step: str, **settings: Any) -> None:
        src = self.source(step)
        for k, v in settings.items():
            src, n = re.subn(rf"^{k} = [^#\n]*", lambda _, k=k, v=v: f"{k} = {v!r}  ", src, count=1, flags=re.M)
            assert n == 1, k
        src = src.replace('["/kaggle/input/**", "/kaggle/working"]', repr([f"{self.jobs}/**", str(self.out)])).replace(
            '["/content"]', repr([str(self.jobs)]))
        src = re.sub(r'"/kaggle/working"|"/content"', repr(str(self.out)), src).replace("http://127.0.0.1:8000/v1", self.url)
        src = src.replace('"/tmp/airag"', repr(str(self.tmp)))
        exec(compile(src, f"{self.name}:{step}", "exec"), self.ns)  # noqa: S102 - a cell this repository generates
        if step == "2 (1":
            self.ns["detect_hardware"] = lambda: self.hw
            if self.registry is not None:
                spec = rt.CATALOG["smollm2-1.7b-q4"].__dict__ | {"source": ("ai/tiny", self.registry.digest), "weights_gib": 1.0}
                self.ns["CATALOG"]["smollm2-1.7b-q4"] = self.ns["ModelSpec"](**spec)
                real, options = self.ns["ModelDownload"], self.registry.options
                self.ns["ModelDownload"] = lambda *a, **kw: real(*a, **kw, **options)

    def setup(self, **settings: Any) -> None:
        self.run("1", **{"I_HAVE_REVIEWED_THE_TERMS": True, "LLAMA_SERVER": str(SERVER), **settings})
        self.run("2 (1")
        self.run("2 (2")

    def start(self, **settings: Any) -> None:
        self.setup(**settings)
        for step in "3456":
            self.run(step)

    def add_job(self, job: dict[str, Any]) -> Path:
        p = self.jobs / f"{job['job_id']}.job.json"
        p.write_text(json.dumps(job))
        return p


@pytest.fixture
def session(tmp_path: Path, registry: Registry, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    opened: list[Notebook] = []

    def make(name: str, hw: rt.Hardware = CPU) -> Notebook:
        n = Notebook(name, tmp_path, hw, registry)
        opened.append(n)

        def upload() -> dict[str, bytes]:
            for p in n.uploads:
                (n.jobs / p.name).write_bytes(p.read_bytes())
            n.uploads = []
            return {}

        def secret(key: str) -> str:
            n.secrets.append(key)
            return "we_synthetic-token-1"

        colab = types.SimpleNamespace(files=types.SimpleNamespace(upload=upload, download=n.downloads.append),
                                      userdata=types.SimpleNamespace(get=secret))
        kaggle = types.SimpleNamespace(UserSecretsClient=lambda: types.SimpleNamespace(get_secret=secret))
        monkeypatch.setitem(sys.modules, "google", types.SimpleNamespace(colab=colab))
        monkeypatch.setitem(sys.modules, "google.colab", colab)
        monkeypatch.setitem(sys.modules, "kaggle_secrets", kaggle)
        return n

    yield make
    for n in opened:
        rt.stop_server(n.ns.get("SERVER"))


def make_job(jid: str = "a" * 32, *, model: str = "smollm2-1.7b", expires_in: float = 3600, text: str = "hello") -> dict[str, Any]:
    msgs = [{"role": "system", "content": "be brief"}, {"role": "user", "content": text}]
    params = {"max_tokens": 32, "temperature": 0.0}
    return {"format": nb.JOB_FORMAT, "job_id": "bj_" + jid, "created_at": time.time(), "expires_at": time.time() + expires_in,
            "classification": "public", "model": {"requested": model, "params": params}, "input": {"messages": msgs},
            "input_digest": nb.input_digest(msgs, model, params), "result_nonce": "n" * 32}


def refused(exc_name: str, match: str, fn: Any, *args: Any, **kw: Any) -> str:
    """Each notebook has its own copy of the helper classes, so exception classes are compared by name."""
    with pytest.raises((Exception, SystemExit)) as ei:
        fn(*args, **kw)
    assert type(ei.value).__name__ == exc_name, repr(ei.value)
    assert re.search(match, str(ei.value)), str(ei.value)
    return str(ei.value)


# --- structure ------------------------------------------------------------------------------------------------------------------
def test_three_notebooks_with_the_same_nine_steps() -> None:
    assert set(NOTEBOOKS) == {"kaggle-gpu", "kaggle-tpu", "colab"}
    for name in NOTEBOOKS:
        assert [c.split(" - ")[0].split(" (")[0] for c in cells(name)] == [f"# Step {n}" for n in (1, 2, 2, 3, 4, 5, 6, 7, 8, 9)]


def test_defaults_are_the_safe_ones() -> None:
    for name in NOTEBOOKS:
        text = "\n".join(cells(name))
        assert 'MODE = "batch"' in text and "I_HAVE_REVIEWED_THE_TERMS = False" in text
        for option in ("ALLOW_SMALLER_FALLBACK", "ALLOW_OTHER_MODEL", "I_FOUND_A_RULE_THAT_PERMITS_A_WORKER"):
            assert f"{option} = False" in text
        assert '"--max-jobs", str(st["max_jobs"])' in text and "MAX_SESSION_HOURS" in text
        assert not re.search(r"while True|keep_?alive|anti.?idle|setInterval", text, re.I)
        assert not re.search(r'get\("(MODE|mode)", "worker"\)', text)      # nowhere a default that switches worker mode on


def test_experimental_and_unverified_labelling() -> None:
    for name in NOTEBOOKS:
        prose = "\n".join(cells(name, "markdown"))
        assert "UNVERIFIED" in prose and "EXPERIMENTAL" in prose.upper()
    tpu = "\n".join(cells("kaggle-tpu", "markdown"))
    assert "nothing" in tpu.lower() and "has been run" in tpu
    for name in GPU_NOTEBOOKS:
        assert "never run this notebook" in "\n".join(cells(name, "markdown"))


def test_inlined_helpers_are_the_current_repository_source() -> None:
    for name in NOTEBOOKS:
        for needle, rel in (("# Step 2 (1", "workers/common/airag_runtime.py"), ("# Step 2 (2", "workers/common/airag_batch.py")):
            cell = next(c for c in cells(name) if c.startswith(needle))
            src = (ROOT / rel).read_text(encoding="utf-8")
            body = src.split("\nif __name__ == \"__main__\":", 1)[0].strip("\n")
            assert cell.endswith(body) and "SystemExit(main())" not in cell     # no entry point runs in a notebook
            assert hashlib.sha256(src.encode()).hexdigest()[:16] in cell.splitlines()[0]


# --- the order of the steps -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", list(NOTEBOOKS))
def test_a_cell_that_is_run_too_early_does_nothing_and_says_what_is_missing(name: str, session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*a: Any, **kw: Any) -> None:
        if a[0] == ["uname", "-p"]:                               # Python asks for the kind of processor
            raise OSError
        raise AssertionError(f"a cell that was run too early did something: {a}")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    for step in "34567":
        refused("SystemExit", "Run Step 1 first", session(name).run, step)
    n = session(name)
    for step in "89":                                             # these two are safe at any time
        n.run(step)
    assert n.secrets == []
    n.run("1", I_HAVE_REVIEWED_THE_TERMS=True)
    for step in "34567":
        refused("SystemExit", "Step 2", n.run, step)
    n.run("2 (1")
    n.run("2 (2")
    for step in "4567":
        refused("SystemExit", "Run Step 3 first", n.run, step)
    if name != "kaggle-tpu":
        n.run("3")
        for step, first in (("5", "Step 4"), ("6", "Step 4"), ("7", "Step 6")):
            refused("OutOfOrder", first, n.run, step)


def test_new_settings_make_everything_done_with_the_old_ones_invalid(session: Any) -> None:
    n = session("kaggle-gpu")
    n.start()
    n.run("1", I_HAVE_REVIEWED_THE_TERMS=True, CTX=4096)
    refused("OutOfOrder", "settings were changed", n.run, "7")
    n.run("3")
    refused("OutOfOrder", "Run Step 6 first", n.run, "7")      # the running server belongs to the old settings
    assert n.ns["SERVER"].poll() is not None                   # and does not occupy memory while the new ones are checked


@pytest.mark.parametrize("name", list(NOTEBOOKS))
def test_without_the_terms_nothing_else_runs(name: str, session: Any) -> None:
    n = session(name)
    refused("SystemExit", "terms", n.run, "1")
    refused("SystemExit", "Run Step 1 first", n.run, "3")


# --- a whole session ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", GPU_NOTEBOOKS)
def test_a_first_try_needs_no_job_and_no_setting(name: str, session: Any, capsys: Any) -> None:
    n = session(name)
    n.start()
    refused("SystemExit", "first try ends here, and everything worked", n.run, "7")
    n.run("9")
    out = capsys.readouterr().out
    assert "it works: {'text': 'one two three'" in out and "there is no GPU" in out
    assert n.ns["SERVER"] is None
    report = json.loads((n.out / "airag-notebook-report.json").read_text())
    assert report["facts"]["model"] == "smollm2-1.7b-q4" and report["jobs"] == []


@pytest.mark.parametrize("name", GPU_NOTEBOOKS)
def test_jobs_are_run_once_and_give_results_that_say_which_model_wrote_them(name: str, session: Any, capsys: Any) -> None:
    n = session(name)
    n.uploads = []
    first, bad = make_job("1" * 32, text="a private question"), make_job("2" * 32, expires_in=-5)
    n.add_job(first)
    n.add_job(bad)
    n.start()
    n.run("7")
    res = json.loads((n.out / f"{first['job_id']}.result.json").read_text())
    assert res["output"] == {"text": "one two three", "finish_reason": "stop", "model": "smollm2-1.7b-q4"}
    assert nb.has_result(str(n.out / f"{first['job_id']}.result.json"), first)
    assert not (n.out / f"{bad['job_id']}.result.json").exists() and "expired" in capsys.readouterr().out
    written = os.stat(n.out / f"{first['job_id']}.result.json").st_mtime_ns
    n.add_job(make_job("3" * 32))                                  # one more, with the server still running
    n.run("7")
    assert [r["state"] for r in n.ns["RESULTS"]] == ["already done", "failed", "done"]
    assert os.stat(n.out / f"{first['job_id']}.result.json").st_mtime_ns == written
    if name == "colab":
        assert [Path(p).name for p in n.downloads] == [f"bj_{'1' * 32}.result.json", f"bj_{'3' * 32}.result.json"]
    n.run("9")
    report = (n.out / "airag-notebook-report.json").read_text()
    assert "private question" not in report and "bj_" not in report and "one two" not in report


def test_colab_asks_for_the_job_file_when_there_is_none(session: Any, tmp_path: Path) -> None:
    n = session("colab")
    n.setup()
    (tmp_path / "from-airag.job (1).json").write_text(json.dumps(make_job("4" * 32)))    # as a browser may rename it
    n.uploads = [tmp_path / "from-airag.job (1).json"]
    n.run("3")
    assert len(n.ns["found"]) == 1


@pytest.mark.parametrize("how", ["broken", "garbage"])
def test_an_answer_that_is_not_whole_is_no_result(how: str, session: Any, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setenv("AIRAG_FAKE_ANSWER", how)
    n = session("kaggle-gpu")
    job = make_job()
    n.add_job(job)
    n.start()
    n.run("7")
    assert "FAILED" in capsys.readouterr().out and not list(n.out.glob("*.result.json"))
    assert (n.out / f"{job['job_id']}.partial.txt").read_text().startswith("one ")


def test_a_server_that_does_not_start_shows_its_own_words_and_leaves_nothing_running(session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIRAG_FAKE_ANSWER", "exit")
    n = session("kaggle-gpu")
    n.setup()
    for step in "345":
        n.run(step)
    refused("RuntimeCheckError", "this model cannot be loaded", n.run, "6")
    refused("OutOfOrder", "Run Step 6 first", n.run, "7")


def test_a_model_that_is_not_the_pinned_one_is_never_started(session: Any, registry: Registry) -> None:
    n = session("kaggle-gpu")
    n.setup()
    n.run("3")
    n.run("4")
    registry.spoil = True
    refused("RuntimeCheckError", "checksum mismatch", n.run, "5")
    assert not list(n.tmp.glob("models/**/*.gguf*"))
    refused("OutOfOrder", "Run Step 5 first", n.run, "6")


# --- which model ------------------------------------------------------------------------------------------------------------------
def test_the_job_decides_on_the_model_unless_a_setting_does(session: Any, capsys: Any) -> None:
    n = session("kaggle-gpu", t4s(2))
    n.add_job(make_job(model="Qwen3-Coder-30B-A3B-Instruct"))
    n.setup()
    n.run("3")
    assert n.ns["SESSION"].spec.key == "qwen3-coder-30b-a3b-q4" and n.ns["SESSION"].est.devices == 2
    n.run("1", I_HAVE_REVIEWED_THE_TERMS=True, MODEL="gpt-oss-20b-q4")
    refused("RuntimeCheckError", "asks for the model 'Qwen3-Coder.*ALLOW_OTHER_MODEL", n.run, "3")
    n.run("1", I_HAVE_REVIEWED_THE_TERMS=True, MODEL="gpt-oss-20b-q4", ALLOW_OTHER_MODEL=True)
    n.run("3")
    assert n.ns["SESSION"].spec.key == "gpt-oss-20b-q4"


def test_a_model_that_the_notebook_does_not_know_is_not_replaced_silently(session: Any) -> None:
    n = session("colab", t4s(1))
    n.add_job(make_job(model="some-other-model"))
    n.setup()
    refused("RuntimeCheckError", "does not know. Set MODEL", n.run, "3")
    n.add_job(make_job("9" * 32, model="qwen3-4b"))
    refused("RuntimeCheckError", "different models", n.run, "3")


def test_the_context_is_large_enough_for_the_largest_job(session: Any) -> None:
    n = session("kaggle-gpu", t4s(2))
    n.add_job(make_job(model="granite-4.2-8b", text="word " * 12_000))
    n.setup()
    n.run("3")
    assert n.ns["SESSION"].ctx == 20480                        # 60,000 characters / 3, in steps of 4096
    n.run("1", I_HAVE_REVIEWED_THE_TERMS=True, CTX=8192)
    refused("RuntimeCheckError", "needs about 20.* tokens", n.run, "3")


def test_a_model_that_does_not_fit_is_refused_before_anything_is_downloaded(session: Any, registry: Registry) -> None:
    n = session("kaggle-gpu", t4s(1))
    n.setup(MODEL="qwen3-coder-30b-a3b-q4")                    # 17 GiB although only 3.3B parameters work on a token
    said = refused("InsufficientMemory", "does not fit", n.run, "3")
    assert "granite-4.2-8b-q4" in said and "about 0 tokens" not in said
    refused("SystemExit", "Run Step 3 first", n.run, "5")
    assert registry.seen == []


def test_a_fallback_happens_only_when_allowed_and_is_announced(session: Any, capsys: Any) -> None:
    n = session("colab", t4s(1))
    n.setup(MODEL="qwen3-coder-30b-a3b-q4", ALLOW_SMALLER_FALLBACK=True)
    n.run("3")
    assert n.ns["SESSION"].spec.key == "gpt-oss-20b-q4" and "SUBSTITUTED" in capsys.readouterr().out


def test_without_a_gpu_only_a_small_model_is_run(session: Any) -> None:
    n = session("kaggle-gpu")
    n.setup(MODEL="granite-4.2-8b-q4")
    refused("InsufficientMemory", "would take hours.*smollm2-1.7b-q4", n.run, "3")
    n.run("1", I_HAVE_REVIEWED_THE_TERMS=True, ALLOW_CPU=False)
    refused("InsufficientMemory", "no GPU or TPU", n.run, "3")


def test_the_tpu_notebook_starts_small_and_counts_per_chip(session: Any, capsys: Any) -> None:
    pod = rt.Hardware(tpu={"markers": {}, "device_nodes": 8}, cpu_count=96, ram_b=300 * rt.GIB, disk_free_b=100 * rt.GIB)
    n = session("kaggle-tpu", pod)
    n.run("1", I_HAVE_REVIEWED_THE_TERMS=True)
    n.run("2 (1")
    n.run("2 (2")
    n.run("3")
    assert n.ns["SESSION"].spec.key == "qwen3-4b-bf16" and "each of 8 device" in capsys.readouterr().out
    # four chips cannot hold the 61 GiB model plus what each chip needs for itself, whatever the sum of their memory is
    n.hw = rt.Hardware(tpu={"markers": {}, "device_nodes": 4}, disk_free_b=100 * rt.GIB)
    n.run("1", I_HAVE_REVIEWED_THE_TERMS=True, MODEL="qwen3-32b-bf16")
    refused("InsufficientMemory", "does not fit", n.run, "3")
    n.hw = t4s(2)
    refused("RuntimeCheckError", "is for TPUs", n.run, "3")


# --- worker mode ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", list(NOTEBOOKS))
def test_the_worker_cell_is_inert_unless_worker_mode_was_chosen(name: str, session: Any) -> None:
    """RC7's download cell took a missing MODE for "worker", so running cells out of order switched worker mode on."""
    n = session(name)
    n.run("8")                                                     # nothing was run before it
    n.run("1", I_HAVE_REVIEWED_THE_TERMS=True)
    n.run("8")
    assert n.secrets == [] and not list(n.tmp.glob("**/airag_worker.py"))


@pytest.mark.parametrize("name", GPU_NOTEBOOKS)
def test_worker_mode_checks_everything_before_it_reads_the_token(name: str, session: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client = ROOT / "workers" / "common" / "airag_worker.py"
    good = {"MODE": "worker", "I_FOUND_A_RULE_THAT_PERMITS_A_WORKER": True, "SERVER_URL": "https://airag.example.net",
            "WORKER_CLIENT_PATH": str(client), "MAX_SESSION_HOURS": 2.0}
    n = session(name)
    n.setup(**good)
    refused("SystemExit", "Run Step 3 first", n.run, "8")
    for change, why in (({"I_FOUND_A_RULE_THAT_PERMITS_A_WORKER": False}, "stays off until"),
                        ({"SERVER_URL": "https://workers.example.invalid"}, "SERVER_URL"),
                        ({"SERVER_URL": "http://airag.example.net"}, "SERVER_URL"),
                        ({"SERVER_URL": "https://someone@airag.example.net"}, "SERVER_URL"),
                        ({"MAX_JOBS": 0}, "MAX_JOBS"),
                        ({"WORKER_CLIENT_PATH": ""}, "WORKER_CLIENT_PATH"),
                        ({"WORKER_CLIENT_PATH": "", "WORKER_CLIENT_URL": client.as_uri(), "WORKER_CLIENT_SHA256": "0" * 64}, "WORKER_CLIENT_URL"),
                        ({"WORKER_CLIENT_SHA256": "0" * 64}, "not the one that you read")):
        n.start(**{**good, **change})
        refused("RuntimeCheckError", why, n.run, "8")
    assert n.secrets == []
    n.start(**good)
    calls: list[tuple[list[str], dict[str, str]]] = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, env, check: calls.append((cmd, env)) or types.SimpleNamespace(returncode=0))
    n.run("8")
    (cmd, env), = calls
    assert n.secrets == ["AIRAG_ENROLLMENT_TOKEN"] and env["AIRAG_ENROLLMENT_TOKEN"] == "we_synthetic-token-1"
    assert "we_synthetic-token-1" not in cmd and "token" not in n.ns                   # not in the process list, not kept
    assert cmd[cmd.index("--max-jobs") + 1] == "20" and 0 < float(cmd[cmd.index("--max-session-hours") + 1]) <= 2.0
    assert n.ns["SERVER"].poll() is not None
    refused("SystemExit", "MODE is not 'batch'", n.run, "7")


def test_sys_path_is_not_polluted_by_notebook_execution() -> None:
    assert not any("kaggle-gpu" in p for p in sys.path)


# --- the download itself --------------------------------------------------------------------------------------------------------------
def test_a_download_that_breaks_off_goes_on_where_it_stopped(registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rt.time, "sleep", lambda s: None)
    registry.cut, registry.cuts = 1000, 2
    path, = rt.ModelDownload("ai/tiny", registry.digest, **registry.options).fetch(str(tmp_path))
    assert Path(path).read_bytes() == gguf()
    assert [h.get("Range") for who, _, h in registry.seen if who == "store"] == [None, "bytes=1000-", "bytes=2000-"]
    before = len(registry.seen)
    rt.ModelDownload("ai/tiny", registry.digest, **registry.options).fetch(str(tmp_path))      # is there: only the manifest is read
    assert not [s for s in registry.seen[before:] if s[0] == "store"]


def test_the_registry_token_does_not_reach_the_storage_host(registry: Registry, tmp_path: Path) -> None:
    rt.ModelDownload("ai/tiny", registry.digest, **registry.options).fetch(str(tmp_path))
    assert all("Authorization" in h for who, p, h in registry.seen if who == "hub" and not p.startswith("/token"))
    assert [h for who, _, h in registry.seen if who == "store"] and all("Authorization" not in h for who, _, h in registry.seen if who == "store")


def test_a_registry_that_refuses_or_lies_is_explained(registry: Registry, tmp_path: Path) -> None:
    get = rt.ModelDownload("ai/tiny", registry.digest, **registry.options)
    for status, why in ((429, "too many downloads"), (404, "no longer published"), (500, "HTTP 500")):
        registry.status = status
        with pytest.raises(rt.RuntimeCheckError, match=why):
            get.fetch(str(tmp_path))
    registry.status, registry.manifest = 0, registry.manifest + b" "
    with pytest.raises(rt.RuntimeCheckError, match="another manifest"):
        get.fetch(str(tmp_path))
    assert not list(tmp_path.glob("*.gguf*"))


def test_file_names_from_the_registry_cannot_leave_the_folder(tmp_path: Path) -> None:
    r = Registry({"../evil.gguf": b"x", "/etc/evil": b"y", "mmproj-F16.gguf": b"z", "ok.gguf": gguf()})
    try:
        assert [Path(p).name for p in rt.ModelDownload("ai/tiny", r.digest, **r.options).fetch(str(tmp_path / "m"))] == ["ok.gguf"]
    finally:
        r.close()
    assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == ["ok.gguf"]


def test_a_source_of_your_own_needs_an_exact_commit_and_checksum(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    good = tmp_path / "m.gguf"
    good.write_bytes(gguf())
    digest = hashlib.sha256(gguf()).hexdigest()
    hub = types.SimpleNamespace(hf_hub_download=lambda repo, file, revision, local_dir: str(good))
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    for rev in ("", "main", "v1.0", "A" * 40, "a" * 39):
        with pytest.raises(rt.RuntimeCheckError, match="HF_REVISION"):
            rt.own_source("o/r", "m.gguf", rev, digest, str(tmp_path))
    with pytest.raises(rt.RuntimeCheckError, match="HF_SHA256"):
        rt.own_source("o/r", "m.gguf", "a" * 40, "", str(tmp_path))
    assert rt.own_source("o/r", "m.gguf", "a" * 40, digest.upper(), str(tmp_path)) == str(good)
    with pytest.raises(rt.RuntimeCheckError, match="checksum mismatch"):
        rt.own_source("o/r", "m.gguf", "a" * 40, "0" * 64, str(tmp_path))
    assert not good.exists()


# --- starting on accelerators: the commands only ----------------------------------------------------------------------------------------
def test_the_server_command_for_one_and_two_gpus_and_for_a_tpu() -> None:
    small, big = rt.CATALOG["granite-4.2-8b-q4"], rt.CATALOG["qwen3-coder-30b-a3b-q4"]
    hw = t4s(2)
    hw.gpus[1].free_b += rt.MIB
    one = rt.server_command("llama-server", "m.gguf", small, hw, 8192)
    assert one[one.index("--split-mode") + 1] == "none" and one[one.index("--main-gpu") + 1] == "1"     # the emptier one
    two = rt.server_command("llama-server", "m.gguf", big, hw, 8192, devices=2)
    assert two[two.index("--tensor-split") + 1] == "1,1" and "--main-gpu" not in two
    assert "-ngl" not in rt.server_command("llama-server", "m.gguf", small, CPU, 4096)
    # By default the server keeps up to 8 GiB of old prompts in main memory; Colab gives a session about 12.
    assert one[one.index("--cache-ram") + 1] == two[two.index("--cache-ram") + 1] == "512"
    tpu = rt.server_command("python", "folder", rt.CATALOG["qwen3-4b-bf16"], rt.Hardware(tpu={"device_nodes": 8}), 8192)
    assert tpu[tpu.index("--tensor-parallel-size") + 1] == "8"
    for cmd in (one, two, tpu):
        assert cmd[cmd.index("--host") + 1] == "127.0.0.1"


def test_a_model_that_one_gpu_holds_is_not_split(session: Any) -> None:
    _, est, why = rt.choose_model("granite-4.2-8b-q4", t4s(2), 8192)
    assert est.devices == 1 and "one GPU is enough" in why
    assert rt.choose_model("devstral-small-2-24b-q4", t4s(2), 8192)[1].devices == 2


def test_the_chips_are_asked_in_a_process_of_their_own() -> None:
    hw = rt.Hardware(tpu={"device_nodes": 1})
    chips = [{"kind": "TPU v5 lite", "platform": "tpu", "bytes": 15 * rt.GIB}] * 8
    asked: list[list[str]] = []
    rt.ask_tpu("/v/bin/python", hw, lambda cmd: asked.append(cmd) or "a warning\nTPU=" + json.dumps(chips) + "\n")
    assert asked[0][:2] == ["/v/bin/python", "-c"] and hw.memories == [15 * rt.GIB] * 8
    for answer in ("", "TPU=[]", "TPU=" + json.dumps([{"kind": "cpu", "platform": "cpu"}]), "TPU={"):
        with pytest.raises(rt.RuntimeCheckError):
            rt.ask_tpu("python", rt.Hardware(tpu={}), lambda cmd, a=answer: a)
