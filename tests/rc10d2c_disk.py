"""A small file system of its own in memory (needs mount namespaces for users; with AIRAG_DRILL_FS=ext4 and as root, one on a disk image), and the server and the commands of AIRAG on it.

For test_rc10d2c_small_disk.py and scripts/storage_drill.py. What is full here is really full: the errors come from the kernel and from SQLite."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from conftest import TEST_PASSWORD

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-c", "from airag.cli import main; import sys; sys.exit(main())"]


class Disk:
    """A file system of its own, and programs that run on it. Other programs of this computer do not see it."""

    def __init__(self, tmp: Path, options: str = "size=24m") -> None:
        self.orders = tmp / "orders"  # for the server of rc10d2c_server.py; not on the small file system
        self.orders.mkdir()
        self.tmp, self.mount = tmp, tmp / "small"
        self.mount.mkdir()
        self.data = self.mount / "data"
        make, alone = f"mount -t tmpfs -o {options} small {self.mount}", ["unshare", "-rm"]
        if os.environ.get("AIRAG_DRILL_FS") == "ext4" and "inodes" not in options:  # needs root and loop devices
            size = options.removeprefix("size=")
            make = f"truncate -s {size} {tmp}/image && mkfs.ext4 -q -m 0 {tmp}/image && mount -o loop {tmp}/image {self.mount} && rmdir {self.mount}/lost+found"
            alone = ["unshare", "-m"]
        self.holder = subprocess.Popen([*alone, "sh", "-c", f"{make} && mkdir {self.data} && echo there && exec sleep 900"],
                                       stdout=subprocess.PIPE, text=True)
        assert self.holder.stdout is not None and self.holder.stdout.readline() == "there\n"
        self.port, self.worker = (self._port() for _ in range(2))
        self.url = f"http://127.0.0.1:{self.port}"
        self.server: subprocess.Popen[bytes] | None = None
        self.log = tmp / "serve.log"

    @staticmethod
    def _port() -> int:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    def _inside(self, *args: str) -> list[str]:
        own = ["-U", "--preserve-credentials"] if self.holder.args[1] == "-rm" else []  # type: ignore[index]
        return ["nsenter", "-t", str(self.holder.pid), *own, "-m", *args]

    def env(self) -> dict[str, str]:
        return {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy") and not k.startswith("AIRAG_")} | {
            "AIRAG_DATA_DIR": str(self.data), "AIRAG_LOG_LEVEL": "WARNING", "AIRAG_LOG_JSON": "false", "AIRAG_STATIC_DIR": str(ROOT / "frontend" / "static"),
            "PYTHONPATH": str(ROOT / "backend"), "AIRAG_PORT": str(self.port), "AIRAG_WORKER_PORT": str(self.worker), "AIRAG_SEED_SIMULATED_PROVIDER": "true"}

    def airag(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.run(self._inside(*CLI, *args), env=self.env(), input=stdin, capture_output=True, text=True, timeout=90, check=False)

    def sh(self, script: str) -> str:
        r = subprocess.run(self._inside("sh", "-c", script), capture_output=True, text=True, timeout=60, check=False)
        assert r.returncode == 0, r.stderr
        return r.stdout

    def python(self, code: str) -> str:
        r = subprocess.run(self._inside(sys.executable, "-c", code), capture_output=True, text=True, timeout=60, check=False)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    def sql(self, statement: str) -> str:
        return self.python(f"import sqlite3; c = sqlite3.connect({str(self.data / 'airag.db')!r}); print(c.execute({statement!r}).fetchall()); c.commit()")

    def serve(self, *, obeys: bool = False) -> Disk:
        """``obeys``: the server of rc10d2c_server.py, which fails or ends at the step that ``order`` names."""
        start = [sys.executable, str(ROOT / "tests" / "rc10d2c_server.py"), str(self.orders)] if obeys else CLI
        with open(self.log, "ab") as out:
            self.server = subprocess.Popen(self._inside(*start, "serve"), env=self.env(), stdout=out, stderr=out)
        return self

    def order(self, do: str, *match: str, nth: int = 1, lasts: bool = False) -> None:
        """At the nth step that contains all of ``match``: ``kill`` (before it), ``kill after`` it, ``full``, ``io``, or ``hold`` it until ``free_hand``."""
        for name in ("held", "done"):
            (self.orders / name).unlink(missing_ok=True)
        part = self.orders / "part"
        part.write_text(json.dumps({"do": do, "match": match, "nth": nth, "lasts": lasts, "id": time.monotonic()}))
        part.replace(self.orders / "order")

    def free_hand(self) -> bool:
        """No order any more. Was the last one carried out?"""
        (self.orders / "order").unlink(missing_ok=True)
        return (self.orders / "done").exists()

    def ended(self) -> None:
        assert self.server is not None and self.server.wait(timeout=20) == -signal.SIGKILL

    def answers(self, path: str, status: int, seconds: float = 20) -> Any:
        """Waits until this page answers with this status. The server must not end meanwhile."""
        end, last = time.monotonic() + seconds, None
        while time.monotonic() < end:
            assert self.server is not None and self.server.poll() is None, self.log.read_text()[-2000:]
            try:
                last = httpx.get(self.url + path, timeout=5, trust_env=False)
                if last.status_code == status:
                    return last
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
        raise AssertionError(f"{path}: {last and last.status_code} instead of {status}\n{self.log.read_text()[-2000:]}")

    def stop(self, sig: int = signal.SIGTERM) -> int:
        assert self.server is not None
        self.server.send_signal(sig)
        return self.server.wait(timeout=30)

    def fill(self, leave: int = 0) -> None:
        """Until nothing fits any more, then ``leave`` bytes are given back. Each processor keeps a little room of this file system to itself."""
        self.python(f"""
import os
for cpu in sorted(os.sched_getaffinity(0)) * 2:
    os.sched_setaffinity(0, [cpu])
    fd = os.open({str(self.mount / 'ballast')!r}, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    for size in (1 << 16, 4096):
        try:
            while True:
                os.write(fd, bytes(size))
        except OSError:
            pass
os.ftruncate(fd, os.fstat(fd).st_size - {leave})
""")

    def free(self) -> None:
        self.sh(f"rm -f {self.mount}/ballast*")

    def left(self) -> int:
        st = os.statvfs(f"/proc/{self.holder.pid}/root{self.mount}")
        return st.f_bavail * st.f_frsize

    def close(self) -> None:
        for p in (self.server, self.holder):
            if p is not None and p.poll() is None:
                p.kill()
                p.wait()

    def user(self) -> None:
        r = self.airag("user", "create", "--admin", "alice", "--password-stdin", stdin=TEST_PASSWORD + "\n")
        assert r.returncode == 0, r.stderr
