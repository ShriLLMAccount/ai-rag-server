"""Does the application's own long write transaction (deleting a large project) stop the whole server? One user deletes a project, another asks
a question at that moment, a third only reads. Demonstrates an existing defect: asynchronous routes wait for the write lock on the event loop.
The text is synthetic; the vectors are the built-in hash vectors.

    AIRAG_SRC=<repo> python long_transaction.py [DOCUMENTS]       (default 150 documents of about 100 passages)
"""

import sys
import threading
import time

import httpx
from dbcommon import PASSWORD, done, note, ok, settings, temp_data, verdict


def main() -> None:
    from airag.api.app import create_app
    from airag.core.context import build_context
    from fixtures.servers import LiveServer

    n = int(sys.argv[1]) if len(sys.argv) > 1 else 150
    with temp_data() as data:
        ctx = build_context(settings(data, allowed_hosts="127.0.0.1", api_rate_per_minute=100000))
        ctx.auth.create_user("alice", PASSWORD, is_admin=True)
        with LiveServer(create_app(ctx)) as srv, httpx.Client(base_url=srv.url, timeout=120) as a, httpx.Client(base_url=srv.url, timeout=120) as b, httpx.Client(base_url=srv.url, timeout=120) as r:
            for c in (a, b):
                c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "alice", "password": PASSWORD}).json()["csrf_token"]
            p = ok(a.post("/api/projects", json={"name": "large"}))["id"]
            words = [f"word{i % 7919}x{i % 13}" for i in range(20000)]
            for i in range(n):
                text = "\n\n".join(" ".join(words[(i * 37 + j * 91 + k) % 20000] for k in range(110)) for j in range(100))
                (data / "workspaces" / p / f"d{i}.md").write_text(text)
            t = time.monotonic()
            ok(a.post(f"/api/projects/{p}/index"))
            chunks = ctx.db.scalar("SELECT COUNT(*) FROM chunks")
            note(f"{n} documents, {chunks} passages, database {(data / 'airag.db').stat().st_size >> 20} MB, indexed in {time.monotonic() - t:.0f} s")
            cid = ok(b.post("/api/conversations", json={"title": "t", "provider_id": "simulated"}))["id"]
            base = max(_time(lambda: r.get("/healthz")) for _ in range(20))
            took: dict[str, float] = {}
            th = threading.Thread(target=lambda: took.setdefault("delete", _time(lambda: ok(a.delete(f"/api/projects/{p}")))))
            th.start()
            time.sleep(0.3)
            running = th.is_alive()
            codes: list[int] = []
            tb = threading.Thread(target=lambda: took.setdefault("ask", _time(lambda: codes.append(b.post(f"/api/conversations/{cid}/messages", json={"content": "hello", "stream": False}).status_code))))
            tb.start()
            slow = 0.0
            while th.is_alive() or tb.is_alive():
                slow = max(slow, _time(lambda: r.get("/healthz")))
                time.sleep(0.02)
            note(f"deleting took {took['delete']:.1f} s (still running when the question was sent: {running}); the question {took['ask']:.1f} s, status {codes}")
            verdict(slow < 1, f"while a large project is deleted, a reading request (/healthz) waits at most {slow:.2f} s (without load {base:.3f} s)")
    done()


def _time(f) -> float:
    t = time.monotonic()
    f()
    return time.monotonic() - t


if __name__ == "__main__":
    main()
