"""Measures what the deletion and the search of RC10D.2A cost. For comparison it also runs with the version before.

    python tests/rc10d2a_measure.py <empty directory> [workspace files] [uploads]

Through the interface in this process, with the built-in embedder; invented texts. ``other writer waits`` is the longest time that a second
connection waited for the write lock during the step, so it is the longest transaction with everything around it.
"""

from __future__ import annotations

import contextlib
import json
import random
import resource
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from statistics import median
from typing import Any

sys.path[:0] = [str(Path(__file__).resolve().parent)]

from fastapi.testclient import TestClient  # noqa: E402

from airag.api.app import create_app  # noqa: E402
from airag.core.context import build_context  # noqa: E402
from conftest import TEST_PASSWORD, login, make_settings  # noqa: E402
from rc10d2a_tools import index, new_backup, ok, project, search, upload, write  # noqa: E402

RANDOM = random.Random(7)
WORDS = ["".join(RANDOM.choices("abcdefghiklmnoprstuvw", k=RANDOM.randint(4, 10))) for _ in range(6000)]


def body(name: str) -> str:
    return f"# {name}\n\n" + "\n\n".join(" ".join(RANDOM.choices(WORDS, k=120)) + "." for _ in range(8)) + "\n"


class Lock:
    """Asks for the write lock again and again."""

    def __init__(self, db_file: Path) -> None:
        self.file, self.longest, self.end = db_file, 0.0, threading.Event()

    def __enter__(self) -> Lock:
        self.thread = threading.Thread(target=self.ask)
        self.thread.start()
        return self

    def ask(self) -> None:
        conn = sqlite3.connect(self.file, isolation_level=None, timeout=60)
        while not self.end.wait(0.002):
            t = time.perf_counter()
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("ROLLBACK")
            self.longest = max(self.longest, time.perf_counter() - t)
        conn.close()

    def __exit__(self, *_: Any) -> None:
        self.end.set()
        self.thread.join()


def peak() -> int:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)


def main(base: Path, files: int, uploads: int) -> None:
    settings = make_settings(base, api_rate_per_minute=1_000_000)
    ctx = build_context(settings)
    ctx.auth.create_user("alice", TEST_PASSWORD, is_admin=True)
    out: dict[str, Any] = {"files": files, "uploads": uploads, "sqlite": sqlite3.sqlite_version}
    db = settings.data_dir / "airag.db"

    @contextlib.contextmanager
    def step(name: str) -> Iterator[None]:
        with Lock(db) as lock:
            t = time.perf_counter()
            yield
            out[name] = {"ms": round((time.perf_counter() - t) * 1000, 1), "other writer waits ms": round(lock.longest * 1000, 1)}
        out[name]["peak MB so far"] = peak()

    def each(name: str, todo: list[Callable[[], Any]]) -> None:
        took = []
        with Lock(db) as lock:
            for f in todo:
                t = time.perf_counter()
                f()
                took.append((time.perf_counter() - t) * 1000)
        out[name] = {"n": len(took), "median ms": round(median(took), 1), "max ms": round(max(took), 1), "other writer waits ms": round(lock.longest * 1000, 1),
                     "peak MB so far": peak()}

    def searches(name: str, n: int = 25) -> None:
        for mode in ("keyword", "hybrid"):
            each(f"search {mode}, {name}", [lambda m=mode: search(client, p, " ".join(RANDOM.choices(WORDS, k=3)), m) for _ in range(n)])

    with TestClient(create_app(ctx)) as client:
        login(client)
        p, other = project(client), project(client, "Other")
        root = ctx.workspace.root(p)
        for i in range(files):
            f = Path(root) / f"d{i % 40}" / f"f{i}.md"
            f.parent.mkdir(exist_ok=True, parents=True)
            f.write_text(body(f.name))
        ids = [upload(client, p, f"u{i}.md", body(f"u{i}")) for i in range(uploads)]
        write(client, other, "a.md", body("a"))
        index(client, other)
        with step("index, everything"):
            index(client, p)
        out["passages"] = ctx.db.scalar("SELECT COUNT(*) FROM chunks")
        with step("index, nothing changed"):
            index(client, p)
        ctx.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        out["database MB"] = round(db.stat().st_size / 1e6, 1)
        with step("search hybrid, first (vectors are read)"):
            search(client, p, "anything")
        searches("warm")
        each("a file is written", [lambda i=i: write(client, p, f"d{i % 40}/f{i}.md", body("new")) for i in range(20)])
        searches("20 files changed")
        with step("index, 20 files changed"):
            index(client, p)
        for i in range(20, 320):  # by hand
            (Path(root) / f"d{i % 40}" / f"f{i}.md").write_text(body("new"))
        searches("300 more changed by hand")
        with step("index, 300 files changed"):
            index(client, p)
        each("an uploaded document is deleted", [lambda i=i: ok(client.delete(f"/api/files/{i}")) for i in ids[:20]])
        with step(f"{uploads - 20} uploaded documents are deleted"):
            for i in ids[20:]:
                ok(client.delete(f"/api/files/{i}"))
        try:
            from airag.core import forget
        except ImportError:
            pass
        else:
            with step("the search index is cleaned"):
                forget.scrub(ctx.db)
        searches("after that")
        with step("backup"):
            archive = new_backup(ctx)
        out["backup MB"] = round(archive.stat().st_size / 1e6, 2)
        with step("the project is deleted"):
            ok(client.delete(f"/api/projects/{p}"))
    out["database MB at the end"] = round(db.stat().st_size / 1e6, 1)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), *(int(x) for x in [*sys.argv[2:], "3000", "300"][:2]))
