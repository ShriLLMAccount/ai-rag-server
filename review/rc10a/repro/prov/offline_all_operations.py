"""Which operations of the application open a connection, and does the connection switch stop every one of them?

An audit hook of Python sees every name lookup and every socket connection of this process, writes it down and refuses it unless it goes to this computer:
so nothing leaves, also in the control run. The real application runs with its background tasks, over its HTTP interface, with one provider of each kind.
Every operation that can lead outside is called in each mode: "normal" is the control (the recorder must see attempts), the two offline modes must show none
to the outside. Also: does an idle application contact anybody?
Expected on RC9: only PASS lines.
Run:  python offline_all_operations.py      (AIRAG_SRC=<source root> if needed; about half a minute)
"""
import ipaddress
import logging
import sys
import time

seen: list[str] = []


def hook(event, args):
    if event == "socket.getaddrinfo":
        host = args[0]
    elif event in ("socket.connect", "socket.sendto") and isinstance(args[1], tuple):
        host = args[1][0]
    elif event == "subprocess.Popen" and isinstance(args[1], (list, tuple)) and any(a in ("clone", "push", "fetch") for a in args[1]):
        seen.append(f"process {[str(a) for a in args[1]][-3:]}")
        return
    else:
        return
    host = host.decode() if isinstance(host, bytes) else str(host or "")
    try:
        here = ipaddress.ip_address(host).is_loopback
    except ValueError:
        here = host in ("", "localhost", "testserver")
    if not here:
        seen.append(host)
        raise ConnectionRefusedError(111, "the recorder lets nothing out")


import os  # noqa: E402

from _common import new_ctx, say  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from airag.api.app import create_app  # noqa: E402
from airag.providers.base import ProviderConfig  # noqa: E402

logging.disable(logging.CRITICAL)
os.environ["AIRAG_KEY_SYNTHETIC"] = "synthetic-key-for-a-test"
ctx = new_ctx(allowed_hosts="testserver", api_rate_per_minute="1000000")
ctx.auth.create_user("alice", "correct-horse-battery-staple", is_admin=True)
PAID = {"api_key_ref": "env:AIRAG_KEY_SYNTHETIC", "may_cost": True, "max_retries": 0, "default_model": "m", "models": ["m"]}
for pid, kind, loc, url, cfg in (("cloud", "openai_compatible", "cloud", "https://cloud.example.invalid/v1", {**PAID, "background_checks": True}),
                                 ("free", "openai_compatible", "cloud", "https://free.example.invalid/v1", {k: v for k, v in PAID.items() if k != "may_cost"} | {"free_only": True}),
                                 ("router", "openai_compatible", "cloud", "https://router.example.invalid/api/v1", {**PAID, "preset": "openrouter"}),
                                 ("google", "gemini", "cloud", "https://google.example.invalid/v1beta", PAID),
                                 ("cloudollama", "ollama", "cloud", "https://ollama.example.invalid", PAID),
                                 ("lan", "openai_compatible", "private_remote", "http://192.168.77.5:9/v1", {"models": ["m"], "default_model": "m", "max_retries": 0}),
                                 ("lanpublic", "ollama", "private_remote", "http://inference.example.invalid:11434", {"models": ["m"], "default_model": "m", "max_retries": 0}),
                                 ("home", "openai_compatible", "local", "http://127.0.0.1:9/v1", {"models": ["m"], "default_model": "m", "max_retries": 0})):
    ctx.providers.upsert(ProviderConfig(id=pid, kind=kind, display_name=pid, locality=loc, base_url=url, approved_classifications=["public", "private"], config=cfg))
ctx.research.save("wiki", "mediawiki", "Wiki", "https://wiki.example.invalid/w/api.php", {}, True)
PIDS = ["cloud", "free", "router", "google", "cloudollama", "lan", "lanpublic", "home"]
sys.addaudithook(hook)

with TestClient(create_app(ctx, background=True), base_url="http://testserver") as c:
    c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "alice", "password": "correct-horse-battery-staple"}).json()["csrf_token"]
    time.sleep(4)
    print("idle after the start, mode normal (one cloud provider asks for background checks):", sorted(set(seen)))
    say(bool(set(seen) - {"cloud.example.invalid", "192.168.77.5", "inference.example.invalid"}), "an idle application asks only the servers that are declared as own ones, and the entry with background_checks")

    sets = c.get("/api/evaluations/options").json()["datasets"]
    DATASET = min(sets, key=lambda d: d.get("cases", d.get("count", 99)) or 99)["id"]

    def everything():
        out = {}

        def do(name, f):
            seen.clear()
            r = f()
            out[name] = (getattr(r, "status_code", r), sorted(set(seen)))

        proj = c.post("/api/projects", json={"name": f"p{time.time()}", "classification": "public"}).json()["id"]
        for pid in PIDS:
            for a in ctx.providers.availability.values():
                a.circuit_open_until = a.limited_until = 0.0
                a.consecutive_failures = 0
            conv = c.post("/api/conversations", json={"provider_id": pid, "model": "m", "classification": "public", "settings": {"web_research": True}}).json()["id"]
            do(f"{pid}: check", lambda: c.post(f"/api/providers/{pid}/health"))
            do(f"{pid}: test, everything", lambda: c.post(f"/api/providers/{pid}/diagnose", json={"generate": True, "extended": True, "model": "m", "embed_model": "e"}))
            do(f"{pid}: limits of the key", lambda: c.post(f"/api/providers/{pid}/limits"))
            do(f"{pid}: question", lambda: c.post(f"/api/conversations/{conv}/messages", json={"content": "q", "stream": False}))
            do(f"{pid}: propose a search question", lambda: c.post(f"/api/conversations/{conv}/research/suggest", json={"question": "q"}))
            emb = {"kind": "provider", "provider": pid, "model": "e"}
            do(f"{pid}: try as embedding model", lambda: c.post("/api/admin/embedding/preview", json=emb))
            body = {"dataset": DATASET, "provider_id": pid, "model": "m"}
            pre = c.post("/api/evaluations/preview", json=body)

            def evaluate():
                r = c.post("/api/evaluations", json={**body, "token": (pre.json() or {}).get("token", "")})
                for _ in range(60):
                    if r.status_code != 200 or c.get(f"/api/evaluations/{r.json()['id']}").json().get("status") not in ("queued", "running"):
                        break
                    time.sleep(0.1)
                return r

            do(f"{pid}: evaluation", evaluate)
        p = c.post(f"/api/conversations/{conv}/research/preview", json={"service_id": "wiki", "query": "synthetic"})
        do("web research: search", lambda: c.post(f"/api/conversations/{conv}/research/search", json={"service_id": "wiki", "query": "synthetic", "token": (p.json() or {}).get("token", "x" * 16)}))
        do("git clone", lambda: c.post(f"/api/projects/{proj}/git/clone", json={"url": "https://github.com/example/example.git"}))
        do("background round", lambda: c.portal.call(ctx.providers.check_all))
        for name, path in (("status page", "/api/admin/status"), ("providers", "/api/providers"), ("routing", "/api/routing?classification=public"), ("costs", "/api/costs"), ("usage", "/api/usage")):
            do(name, lambda path=path: c.get(path))
        return out

    normal = everything()
    ops = [k for k, (_, s) in normal.items() if s]
    say(len(ops) < 30, f"control: in mode normal the recorder saw attempts in {len(ops)} of {len(normal)} operations")
    quiet = [f"{k} (HTTP {code})" for k, (code, s) in normal.items() if not s and not k.startswith("home")]
    print("   no attempt although the mode was normal:", quiet)
    for mode, allowed in (("own_network", {"192.168.77.5", "inference.example.invalid"}), ("this_computer", set())):
        ctx.connections.choose(mode)
        got = everything()
        bad = {k: s for k, (_, s) in got.items() if set(s) - allowed}
        say(bool(bad), f"mode {mode}: {len(got)} operations, {len(bad)} with a connection or a name lookup that is not allowed {bad}")
        if mode == "own_network":
            print("   (a name of an own server is looked up, to see whether its address is a private one):", {k: s for k, (_, s) in got.items() if s and "inference" in str(s)})
