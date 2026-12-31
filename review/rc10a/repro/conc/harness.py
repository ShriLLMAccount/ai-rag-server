"""Common parts of the real-process checks: starts ``airag serve`` from the source under AIRAG_SRC on random ports with its own temporary data
directory, starts fake_openai.py beside it, creates a user, and can kill -9 / SIGTERM / restart the server.

AIRAG_SRC: root of the source to examine (default: the repository that this file lies in, found upwards). Nothing outside of this computer is contacted.
"""
import json, os, signal, socket, sqlite3, subprocess, sys, tempfile, threading, time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent


def src() -> Path:
    if os.environ.get("AIRAG_SRC"):
        return Path(os.environ["AIRAG_SRC"]).resolve()
    return next((p for p in HERE.parents if (p / "backend" / "airag").is_dir()), HERE.parents[2])


SRC = src()
PASSWORD = "correct-horse-battery-staple"  # synthetic
FAILED = []


def check(ok: bool, name: str, detail: object = "") -> bool:
    print(f"{'PASS  ' if ok else 'DEFECT'} {name}" + (f"  [{detail}]" if detail != "" else ""), flush=True)
    if not ok:
        FAILED.append(name)
    return bool(ok)


def info(*a: object) -> None:
    print("      ", *a, flush=True)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class World:
    def __init__(self, **env: str) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="rc10a-conc-"))
        self.data = self.tmp / "data"
        self.extra = {k: str(v) for k, v in env.items()}
        self.fport = free_port()
        self.flog = self.tmp / "requests.jsonl"
        self.flog.touch()
        self.fake = subprocess.Popen([sys.executable, str(HERE / "fake_openai.py"), str(self.fport), str(self.flog)], stdout=subprocess.DEVNULL)
        self.f = httpx.Client(base_url=f"http://127.0.0.1:{self.fport}", timeout=60, trust_env=False)
        self._until(lambda: self.f.get("/count").status_code == 200, 20, "fake server")
        self.server = None
        r = self.cli("user", "create", "--admin", "--password-stdin", "alice", stdin=PASSWORD + "\n")
        assert r.returncode == 0, r.stderr
        self.starts = 0

    def env(self) -> dict:
        e = {k: v for k, v in os.environ.items() if not k.startswith("AIRAG_") and "proxy" not in k.lower()}
        return {**e, "PYTHONPATH": str(SRC / "backend"), "AIRAG_DATA_DIR": str(self.data), "AIRAG_LOG_JSON": "false", "PYTHONDONTWRITEBYTECODE": "1",
                "CLOUD_TO": f"http://127.0.0.1:{self.fport}", "AIRAG_API_RATE_PER_MINUTE": "100000", **self.extra}

    def cli(self, *a: str, stdin: str = "") -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(HERE / "launch_cloud.py"), *a], env=self.env(), input=stdin, text=True, capture_output=True, timeout=100)

    @staticmethod
    def _until(f, s: float, what: str) -> float:
        t0 = time.monotonic()
        while time.monotonic() - t0 < s:
            try:
                if f():
                    return time.monotonic() - t0
            except Exception:  # noqa: S110
                pass
            time.sleep(0.02)
        raise RuntimeError(f"not in time: {what}")

    until = _until

    def start(self) -> float:
        self.starts += 1
        self.port, wport = free_port(), free_port()
        self.log = self.tmp / f"server{self.starts}.log"
        self.server = subprocess.Popen([sys.executable, str(HERE / "launch_cloud.py"), "serve"],
                                       env={**self.env(), "AIRAG_PORT": str(self.port), "AIRAG_WORKER_PORT": str(wport)}, stdout=self.log.open("w"), stderr=subprocess.STDOUT)
        self.url = f"http://127.0.0.1:{self.port}"
        t = self._until(lambda: httpx.get(self.url + "/healthz", trust_env=False).status_code == 200, 40, "server\n" + self.log.read_text())
        self.c = self.client()
        return t

    def client(self) -> httpx.Client:
        c = httpx.Client(base_url=self.url, timeout=120, trust_env=False, limits=httpx.Limits(max_connections=100, max_keepalive_connections=0))
        r = c.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
        r.raise_for_status()
        c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        return c

    def kill9(self) -> None:
        self.server.send_signal(signal.SIGKILL)
        self.server.wait(10)

    def term(self, timeout: float = 60) -> float:
        t0 = time.monotonic()
        self.server.send_signal(signal.SIGTERM)
        self.server.wait(timeout)
        return time.monotonic() - t0

    def provider(self, pid: str = "fake", locality: str = "local", **config) -> dict:
        url = f"http://127.0.0.1:{self.fport}/v1" if locality != "cloud" else "https://cloud.example.invalid/v1"
        config = {"models": [{"id": "m", "context_length": 32000}], "trust_env_proxy": False, "max_retries": 0, "max_concurrency": 8, **config}
        if locality == "cloud":
            config = {"keyless": True, "may_cost": True, "prices": {"m": {"prompt": 1, "completion": 1}}, **config}
        r = self.c.put(f"/api/providers/{pid}", json={"id": pid, "kind": "openai_compatible", "display_name": pid, "locality": locality, "base_url": url,
                                                      "approved_classifications": ["public", "private"], "config": config})
        assert r.status_code == 200, r.text
        return r.json()

    def control(self, **kw) -> None:
        self.f.post("/control", json=kw).raise_for_status()

    def count(self) -> dict:
        return self.f.get("/count").json()

    def wait_requests(self, n: int, what: str = "chat", timeout: float = 30) -> dict:
        return self.f.get("/wait", params={"n": n, "what": what, "timeout": timeout}, timeout=timeout + 10).json()

    def conversation(self, provider: str = "fake", **kw) -> str:
        r = self.c.post("/api/conversations", json={"provider_id": provider, "model": "m", **kw})
        assert r.status_code == 200, r.text
        return r.json()["id"]

    def project(self, name: str = "P", files: dict | None = None, **kw) -> str:
        pid = self.c.post("/api/projects", json={"name": name, "classification": "public", **kw}).json()["id"]
        for n, t in (files or {}).items():
            self.upload(pid, n, t).raise_for_status()
        return pid

    def upload(self, pid: str, name: str, text: str | bytes) -> httpx.Response:
        return self.c.post("/api/files", files={"file": (name, text.encode() if isinstance(text, str) else text)}, data={"project_id": pid, "kind": "document"})

    def sql(self, q: str, *a) -> list:
        db = sqlite3.connect(f"file:{self.data / 'airag.db'}?mode=ro", uri=True, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in db.execute(q, a)]
        finally:
            db.close()

    def bg(self, f, *a, **kw):
        """Run in a thread; .result after .join()."""
        t = threading.Thread(daemon=True, target=lambda: setattr(t, "result", self._safe(f, *a, **kw)))
        t.result = None
        t.start()
        return t

    @staticmethod
    def _safe(f, *a, **kw):
        try:
            return f(*a, **kw)
        except Exception as exc:
            return exc

    def close(self) -> None:
        for p in (self.server, self.fake):
            if p is not None and p.poll() is None:
                p.kill()
                p.wait()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *e) -> None:
        if e[0] is not None and getattr(self, "log", None):
            print(self.log.read_text()[-3000:])
        self.close()


class Latency:
    """Asks /healthz one after the other in a thread, on a connection of its own, and keeps every time."""

    def __init__(self, url: str, path: str = "/healthz") -> None:
        self.url, self.path, self.ms, self.stop = url, path, [], False

    def __enter__(self):
        def run():
            with httpx.Client(base_url=self.url, timeout=60, trust_env=False) as c:
                while not self.stop:
                    t0 = time.perf_counter()
                    try:
                        c.get(self.path)
                    except httpx.HTTPError:
                        pass
                    self.ms.append((time.perf_counter() - t0) * 1000)
                    time.sleep(0.01)
        self.t = threading.Thread(target=run, daemon=True)
        self.t.start()
        return self

    def __exit__(self, *e) -> None:
        self.stop = True
        self.t.join(70)

    def text(self) -> str:
        x = sorted(self.ms)
        return f"n={len(x)} p50={x[len(x) // 2]:.0f} p95={x[int(len(x) * .95)]:.0f} max={x[-1]:.0f} ms" if x else "no samples"


def done() -> None:
    print(f"--- {len(FAILED)} defect line(s)" + (": " + "; ".join(FAILED) if FAILED else ""), flush=True)
    sys.exit(0)


__all__ = ["World", "Latency", "check", "info", "done", "SRC", "json", "time", "FAILED"]
