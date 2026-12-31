"""Does an answer, a retry or a fallback ever reach a place that it may not reach?

The real application over its HTTP interface; every provider is a recording transport inside this process. For every combination of data class, first
provider, local-only switch, connection mode and failure of the first provider, one question is asked with ALL other providers named as fallbacks (in two
orders). An oracle written independently of the application's own rules judges every POST that left. Expected on RC9: only PASS lines.
Run:  python routing_matrix.py      (AIRAG_SRC=<source root> if needed; about one minute)
"""
import collections
import itertools
import logging

import httpx
from _common import new_ctx, piece, say, sse
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.core import chat
from airag.providers.base import ProviderConfig

logging.disable(logging.CRITICAL)
RANK = ["public", "private", "sensitive", "local_only"]
P = {  # id: locality, approvals, config, prices listed
    "home": ("local", RANK, {}, None),
    "lan": ("private_remote", RANK[:3], {}, None),
    "free": ("cloud", RANK[:2], {"free_only": True, "keyless": True}, {"prompt": "0", "completion": "0"}),
    "paid": ("cloud", RANK[:3], {"may_cost": True, "keyless": True}, {"prompt": "0.000001", "completion": "0.000001"}),
    "undecided": ("cloud", RANK[:3], {"keyless": True}, {"prompt": "0", "completion": "0"}),
    "nokey": ("cloud", RANK[:3], {"may_cost": True}, {"prompt": "0", "completion": "0"}),
}
URL = {"home": "http://127.0.0.1:9/v1", "lan": "http://192.168.77.5:9/v1"}
posts: list[str] = []
gets: collections.Counter = collections.Counter()
broken = {"id": "", "how": ""}


def server(pid):
    def answer(r):
        if r.method == "GET":
            gets[pid] += 1
            return httpx.Response(200, json={"data": [{"id": "m", **({"pricing": P[pid][3]} if P[pid][3] else {})}]})
        posts.append(pid)
        if pid == broken["id"]:
            if broken["how"] == "connect":
                raise httpx.ConnectError("refused")
            if broken["how"] == "timeout":
                raise httpx.ReadTimeout("slow")
            return httpx.Response(int(broken["how"]), headers={"retry-after": "0"}, json={"error": {"message": "no"}})
        return sse(piece("answer"), piece("", "stop"), {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10}})
    return answer


ctx = new_ctx(allowed_hosts="testserver", seed_simulated_provider="false", api_rate_per_minute="1000000")
chat.retry_delay = lambda exc: 0.0  # the pause before a repeated request; not under test here
ctx.auth.create_user("alice", "correct-horse-battery-staple", is_admin=True)
for pid, (loc, ok, cfg, _) in P.items():
    ctx.providers.upsert(ProviderConfig(id=pid, kind="openai_compatible", display_name=pid, locality=loc, base_url=URL.get(pid, f"https://{pid}.example.invalid/v1"),
                                        approved_classifications=ok, config={"models": ["m"], "default_model": "m", "max_retries": 1, "trust_env_proxy": False, **cfg}))
    ctx.providers.get(pid)._transport = httpx.MockTransport(server(pid))

bad, n, sent, hops = [], 0, collections.Counter(), collections.Counter()
with TestClient(create_app(ctx, background=False), base_url="http://testserver") as c:
    c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "alice", "password": "correct-horse-battery-staple"}).json()["csrf_token"]
    for mode in ("normal", "own_network", "this_computer"):
        ctx.connections.choose(mode)
        for cls, first, how, only_local, rev in itertools.product(RANK, P, ("503", "500", "timeout"), (False, True), (False, True)):
            if mode != "normal" and rev:
                continue
            for pid in P:
                a = ctx.providers.avail(pid)
                a.circuit_open_until = a.limited_until = 0.0
                a.consecutive_failures = 0
            ctx.db.execute("UPDATE provider_requests SET acknowledged_at = 1 WHERE cost_kind = 'unknown'")
            broken.update(id=first, how=how)
            others = [x for x in P if x != first]
            conv = c.post("/api/conversations", json={"provider_id": first, "model": "m", "classification": cls,
                                                      "settings": {"fallbacks": others[::-1] if rev else others, "local_only": only_local}}).json()
            if "id" not in conv:
                raise SystemExit(f"the application refused a conversation: {conv}")
            posts.clear()
            c.post(f"/api/conversations/{conv['id']}/messages", json={"content": "question", "stream": False, "params": {"max_tokens": 50}})
            n += 1
            for i, pid in enumerate(posts):
                loc, ok, cfg, _ = P[pid]
                wrong = []
                if cls not in ok or cls == "local_only" and loc != "local":
                    wrong.append("class")
                if only_local and loc != "local":
                    wrong.append("local-only switch")
                if loc == "cloud" and mode != "normal" or loc == "private_remote" and mode == "this_computer":
                    wrong.append("connection switch")
                if pid in ("undecided", "nokey"):
                    wrong.append("no decision or no key")
                if first == "free" and pid == "paid":
                    wrong.append("free to paid")
                if P[first][0] == "cloud" and how in ("500", "timeout") and i > 0:
                    wrong.append("repeated although the cloud provider may have worked on it")
                if wrong:
                    bad.append((mode, cls, first, how, only_local, posts[:], wrong))
                sent[pid] += 1
                if pid != first:
                    hops[f"{first}->{pid}"] += 1
    kinds = {r["cost_kind"]: r["n"] for r in ctx.db.query("SELECT cost_kind, COUNT(*) AS n FROM provider_requests GROUP BY cost_kind")}
    recorded = ctx.db.scalar("SELECT COUNT(*) FROM provider_requests")
say(bool(bad), f"{n} questions, {sum(sent.values())} POST requests {dict(sent)}: {len(bad)} went where they may not go")
for x in bad[:10]:
    print("   ", x)
print("    fallbacks that happened:", dict(hops))
say(recorded != sent["free"] + sent["paid"], f"cost records {recorded} for {sent['free'] + sent['paid']} POST requests to cloud providers; kinds {kinds}")
say(gets["nokey"] > 0, f"lists fetched: {dict(gets)}")
