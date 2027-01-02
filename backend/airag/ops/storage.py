"""What the storage allows at this moment, and what the server does while it does not even allow a start.

SQLite needs a few kilobytes beside the database to open it. After an orderly stop these files are gone, so on a file system without a free byte a
healthy database cannot be opened, and the error looks like damage ("disk I/O error"). This module tells the two apart by asking the file system.

With nothing to run on, the server neither ends (whatever supervises it would start it again and again) nor pretends to work: it answers every request
with what is wrong, looks every few seconds whether that is still so, and goes on with the start when it is not.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import secrets
import signal
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import __version__, outcome
from ..aio import wait_for

if TYPE_CHECKING:
    from ..config import Settings
    from ..db import Database

log = logging.getLogger("airag.ops")

NOTHING = 1 << 20  # less than this is nothing: a single change can need it
ENOUGH = 8 << 20  # to try the start again
LOW = 2 << 30
PROBE = ".airag-probe-"


def room(data_dir: Path) -> tuple[int, int, bool]:
    """Free bytes, files that can still be made (a large number where nobody counts them), and whether the file system can only be read."""
    st = os.statvfs(data_dir)
    return st.f_bavail * st.f_frsize, st.f_favail if st.f_files else 1 << 40, bool(st.f_flag & os.ST_RDONLY)


def state(data_dir: Path) -> str:
    """ok | low | full | no_files | read_only | unreachable, as the file system says. It does not know of every quota."""
    try:
        free, files, only_read = room(data_dir)
    except OSError:
        return "unreachable"
    return "read_only" if only_read else "no_files" if files == 0 else "full" if free < NOTHING else "low" if free < LOW else "ok"


def writable(data_dir: Path, size: int = 4096) -> bool:
    """Whether a small file can be written at present. Finds what ``state`` cannot, such as a quota or a device that has failed."""
    where = data_dir / "tmp" if (data_dir / "tmp").is_dir() else data_dir
    probe = where / f"{PROBE}{secrets.token_hex(6)}"
    try:
        fd = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            return os.write(fd, b"\0" * size) == size
        finally:
            os.close(fd)
    except OSError:
        return False
    finally:
        with contextlib.suppress(OSError):
            os.unlink(probe)


def exhausted(data_dir: Path, exc: BaseException) -> str:
    """Why this error is the storage's and not the data's, in words; "" if it is not. Whatever is wrong with the data itself stays an error, and so does
    a file system that can only be read: that does not pass by itself, and the server says so and ends."""
    kind, now_ = outcome.storage_trouble(exc), state(data_dir)
    if kind not in (outcome.FULL, outcome.NOT_WRITABLE, outcome.DAMAGED) or now_ == "read_only":
        return ""
    if now_ == "no_files":
        return "is on a file system on which no more files can be made (its inodes are used up)"
    if now_ == "full":
        return "is on a file system that is full"
    return "is on a file system that takes no more data (full a moment ago, or a quota is used up)" if kind == outcome.FULL else ""


class Health:
    """What the health pages say. Each answer comes within a bounded time, whatever the storage does: the questions to it are asked in one thread of their
    own, one at a time, so that neither a busy thread pool nor a device that does not answer holds up more than that thread."""

    def __init__(self, db: Database, data_dir: Path, *, wait_s: float = 2.0, probe_every_s: float = 10.0) -> None:
        self.db = db
        self.data_dir = data_dir
        self.wait_s = wait_s
        self.probe_every_s = probe_every_s
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="airag-health")
        self._asked: dict[str, asyncio.Future[Any]] = {}
        self._probed: tuple[float, bool] = (float("-inf"), True)

    async def _ask(self, name: str, what: Any) -> Any:
        """``None``: no answer in time. The question stays asked, and whoever comes next waits for the same answer."""
        f = self._asked.get(name)
        if f is None or f.done() or f.get_loop() is not asyncio.get_running_loop():
            f = self._asked[name] = asyncio.get_running_loop().run_in_executor(self._pool, what)
            f.add_done_callback(lambda done: done.cancelled() or done.exception())  # nobody may be left to hear of it
        done, _ = await asyncio.wait({f}, timeout=self.wait_s)
        if not done:
            return None
        try:
            return f.result()
        except Exception:
            return False

    async def database(self) -> str:
        """ok | unreadable | no_answer. Only reads, so it does not wait for whoever writes."""
        found = await self._ask("database", self.db.readable)
        return "no_answer" if found is None else "ok" if found else "unreadable"

    async def storage(self) -> str:
        """As ``state``, and not_writable or no_answer."""
        found = await self._ask("storage", self._look)
        return "no_answer" if found is None else str(found) if found else "unreachable"

    def _look(self) -> str:
        said = state(self.data_dir)
        if said not in ("ok", "low"):
            return said
        at, could = self._probed
        if time.monotonic() - at >= self.probe_every_s or not could:
            could = writable(self.data_dir)
            self._probed = time.monotonic(), could
        return said if could else "not_writable"

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


# -- a server that cannot start ----------------------------------------------------------------------------------------
_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>AIRAG is waiting</title></head><body style="font-family:sans-serif;max-width:40em;margin:3em auto">
<h1>AIRAG is waiting for its storage</h1><p>{text}</p></body></html>"""


def waiting_app(why: str) -> Any:
    """Answers everything with 503 and the reason. Nobody is signed in here, so it names neither folders nor sizes."""
    import json

    text = (f"AIRAG has not started, because its data {why}. That is no sign of damage. The person who looks after this server has to make"
            " room: see the log of the server. AIRAG then goes on by itself within a few seconds.")

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                await send({"type": f"{msg['type']}.complete"})
                if msg["type"] == "lifespan.shutdown":
                    return
        if scope["type"] != "http":
            return
        path, status, kind = scope["path"], 503, b"application/json"
        accepts = dict(scope.get("headers") or []).get(b"accept", b"")
        if path == "/livez":
            status, body = 200, json.dumps({"alive": True})
        elif path in ("/healthz", "/readyz"):
            body = json.dumps({"ok": False, "ready": False, "version": __version__, "database": "not_opened", "storage": "not_writable"})
        elif b"text/html" in accepts:
            kind, body = b"text/html; charset=utf-8", _PAGE.format(text=text)
        else:
            body = json.dumps({"detail": text, "outcome": outcome.REJECTED})
        data = body.encode()
        await send({"type": "http.response.start", "status": status, "headers": [
            (b"content-type", kind), (b"content-length", str(len(data)).encode()), (b"cache-control", b"no-store"), *([(b"retry-after", b"30")] if status == 503 else [])]})
        await send({"type": "http.response.body", "body": b"" if scope["method"] == "HEAD" else data})

    return app


def _short(free: int, files: int) -> bool:
    return free < ENOUGH or files < 16


def _may_try(data_dir: Path, before: tuple[int, int], since: float) -> bool:
    """There is room again. Where there was room by the numbers and it failed all the same (a quota), more of it, or some time."""
    try:
        free, files, only_read = room(data_dir)
    except OSError:
        return False
    if only_read or _short(free, files):
        return False
    return (_short(*before) or free >= before[0] + ENOUGH or time.monotonic() - since > 60) and writable(data_dir, 1 << 20)


def wait_for_room(settings: Settings, why: str, *, every_s: float = 3.0) -> bool:
    """Serve ``waiting_app`` until a start makes sense again. False: the server was told to stop."""
    import uvicorn

    from ..api.middleware import HostAllowlistMiddleware, SecurityHeadersMiddleware, effective_allowed_hosts

    app: Any = SecurityHeadersMiddleware(waiting_app(why), hsts=settings.secure_cookies)
    if (hosts := effective_allowed_hosts(settings.allowed_hosts, settings.public_base_url)) is not None:
        app = HostAllowlistMiddleware(app, allowed=hosts)
    try:
        before = room(settings.data_dir)[:2]
    except OSError:
        before = 0, 0
    log.error("the data in %s %s: the server cannot start and answers every request with that. This is no sign of a damaged database."
              " Make room outside of AIRAG, or with: airag backup prune (never removes the last complete backup). The start goes on by itself then",
              settings.data_dir, why)

    async def main() -> bool:
        server = uvicorn.Server(uvicorn.Config(app, host=settings.host, port=settings.port, log_config=None, server_header=False, date_header=False,
                                               timeout_graceful_shutdown=3))
        server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        told = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, told.set)
        serving = asyncio.create_task(server.serve())
        since, again = time.monotonic(), False
        while not (told.is_set() or serving.done() or again):
            with contextlib.suppress(TimeoutError):
                await wait_for(told.wait(), every_s)
            again = not told.is_set() and await asyncio.to_thread(_may_try, settings.data_dir, before, since)
        server.should_exit = True
        await serving
        return again

    return asyncio.run(main())
