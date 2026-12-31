"""Demonstrates an existing defect: after an orderly stop the server does not start on a disk without free space, and says "disk I/O error",
which sounds like a broken disk; the runbook says "The application starts all the same, so that you can look at what takes the space".
Needs root:   AIRAG_SRC=<repo> unshare -m python start_on_full_disk.py
"""

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from dbcommon import PASSWORD, SRC, done, note, verdict
from storage_full import fill


def port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(data: Path, kill: bool = False) -> tuple[bool, str]:
    p, w = port(), port()
    env = {**os.environ, "PYTHONPATH": str(SRC / "backend"), "AIRAG_DATA_DIR": str(data), "AIRAG_LOG_JSON": "false", "AIRAG_PORT": str(p), "AIRAG_WORKER_PORT": str(w)}
    proc = subprocess.Popen([sys.executable, "-m", "airag.cli", "serve"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    up = False
    end = time.monotonic() + 20
    while time.monotonic() < end and proc.poll() is None and not up:
        try:
            up = urllib.request.urlopen(f"http://127.0.0.1:{p}/healthz", timeout=2).status == 200  # noqa: S310
        except OSError:
            time.sleep(0.2)
    if proc.poll() is None:
        proc.kill() if kill else proc.terminate()
    out = proc.communicate(timeout=40)[0]
    return up, " | ".join(x for x in out.splitlines() if "rror" in x or "free" in x)[-300:]


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="airag-dbcheck-") as d:
        data = Path(d) / "data"
        data.mkdir()
        subprocess.run(["mount", "-t", "tmpfs", "-o", "size=32m", "none", str(data)], check=True)
        try:
            env = {**os.environ, "PYTHONPATH": str(SRC / "backend"), "AIRAG_DATA_DIR": str(data)}
            subprocess.run([sys.executable, "-m", "airag.cli", "user", "create", "--admin", "alice", "--password-stdin"], input=PASSWORD, text=True, env=env, check=True, capture_output=True)
            note(f"with room: {serve(data)[0]}")
            for title, leave, kill in (("an orderly stop", 0, False), ("a kill", 0, True), ("an orderly stop, 1 MB free", 1 << 20, False)):
                (data / "tmp" / "ballast").unlink(missing_ok=True)
                serve(data, kill)
                fill(data, leave)
                up, said = serve(data)
                verdict(up or "full" in said or "free" in said, f"start after {title}: {'starts' if up else 'does not start'}; it says: {said}")
        finally:
            subprocess.run(["umount", str(data)], check=False)
    done()


if __name__ == "__main__":
    main()
