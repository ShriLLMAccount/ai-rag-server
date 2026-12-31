"""A budget with room for N-1 (and fewer) requests, and more that ask at the same moment: in one server, and from two more processes on the same
database. No more may leave than the budget allows; what was killed counts as unknown and keeps its place. Run: python budget.py"""
import subprocess
import sys

from harness import *

SIDE = """
import asyncio, os, sys
sys.path.insert(0, os.environ["PYTHONPATH"])
from airag.db.database import Database
from airag.providers.costs import CostLedger, Price
from airag.providers.registry import *
from airag.providers.base import ProviderConfig, ProviderError
import json, sqlite3
db = Database(sys.argv[1])
r = db.one("SELECT * FROM providers WHERE id = 'cloud'")
keep = {k: r[k] for k in r.keys()}
cfg = ProviderConfig(id="cloud", kind=keep["kind"], display_name="x", locality=keep["locality"], base_url=keep["base_url"], config=json.loads(keep["config_json"]))
L = CostLedger(db, holder=f"cli:{os.getpid()}")
async def one():
    try:
        await L.reserve(cfg, "m", "trial", price=Price(1e-6, 1e-6), prompt_tokens=0, max_tokens=int(sys.argv[2]))
        return 1
    except ProviderError as e:
        print("refused:", str(e)[:60], file=sys.stderr)
        return 0
async def main():
    print("ready", flush=True); sys.stdin.readline()
    print(sum(await asyncio.gather(*(one() for _ in range(6)))), flush=True)
asyncio.run(main())
"""
MODELS = [{"id": "m", "context_length": 1_100_000}]
big = {"max_tokens": 20_000}


def measure(w) -> float:
    """What one request holds back, and whether that covers the length that is really sent (price: 1 dollar per million tokens)."""
    w.provider("cloud", "cloud", max_concurrency=20, models=MODELS)
    cid = w.conversation("cloud", classification="public")
    w.c.post(f"/api/conversations/{cid}/messages", json={"content": "q", "stream": False, "params": big}).raise_for_status()
    one = w.sql("SELECT reserved_usd r FROM provider_requests")[0]["r"]
    sent = json.loads(w.flog.read_text().splitlines()[-1])["max_tokens"]
    check(sent is not None and one * 1e6 >= sent, "the reservation covers the longest answer that the provider may give", (f"{one:.6f} dollars", "max_tokens sent:", sent))
    return one


with World() as w:
    w.start()
    ONE = measure(w)
    w.provider("cloud", "cloud", daily_budget_usd=round(3.5 * ONE, 6), max_concurrency=20, models=MODELS)  # room for 3
    w.control(gate=True)
    cs = [w.conversation("cloud", classification="public") for _ in range(8)]
    clients = [w.client() for _ in cs]
    ps = [subprocess.Popen([sys.executable, "-c", SIDE, str(w.data / "airag.db"), str(int(ONE * 1e6))], env=w.env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    try:
        for p in ps:
            assert p.stdout.readline().strip() == "ready", p.stderr.read()
        ts = [w.bg(c.post, f"/api/conversations/{cid}/messages", json={"content": "q", "stream": False, "params": big}) for c, cid in zip(clients, cs)]
        for p in ps:
            p.stdin.write("\n"), p.stdin.flush()
        side = [int(p.stdout.readline() or -1) for p in ps]
        World.until(lambda: sum(1 for t in ts if t.result is not None) + w.count()["chat"] - 1 >= 8, 20, "all decided")
        sent = w.count()["chat"] - 1
        rows = w.sql("SELECT holder, state, reserved_usd FROM provider_requests WHERE state = 'in_flight'")
        info("server sent", sent, "| side processes reserved", side, "| held back", round(sum(r["reserved_usd"] for r in rows), 3), "of", round(3.5 * ONE, 3))
        check(1 <= sent + sum(side) <= 3 and sum(r["reserved_usd"] for r in rows) <= 3.5 * ONE, "20 at once from 3 processes: no more than the budget allows", sent + sum(side))
        why = [t.result.json() for t in ts if t.result is not None]
        info("a refused one says:", (why[0].get("error") or str(why[0]))[:200] if why else "-")
    finally:
        for p in ps:
            p.kill(), p.wait()
    # a second round with the server alone: exactly N-1
    n0 = w.count()["chat"]
    w.kill9()
    w.start()
    led = w.sql("SELECT holder LIKE 'cli%' cli, state, cost_kind, COUNT(*) n FROM provider_requests GROUP BY 1,2,3")
    info("after kill -9 and a restart:", led)
    check(sum(r["n"] for r in led if not r["cli"] and r["cost_kind"] == "unknown") == sent and not any(r["state"] == "in_flight" for r in led if not r["cli"]), "what the server had sent is unknown, not free")
    w.control(gate=False)
    r = w.c.post(f"/api/conversations/{cs[0]}/regenerate", json={"stream": False, "params": big})
    j = r.json()
    check(w.count()["chat"] == n0, "the unknown ones still fill the budget", (r.status_code, str(j.get("error") or j)[:140]))
with World() as w:
    w.start()
    ONE = measure(w)
    w.provider("cloud", "cloud", daily_budget_usd=round(7.5 * ONE, 6), max_concurrency=20, models=MODELS)
    w.control(gate=True)
    cs = [w.conversation("cloud", classification="public") for _ in range(8)]
    ts = [w.bg(w.client().post, f"/api/conversations/{cid}/messages", json={"content": "q", "stream": False, "params": big}) for cid in cs]
    World.until(lambda: sum(1 for t in ts if t.result is not None) + w.count()["chat"] - 1 >= 8, 20, "all decided")
    check(w.count()["chat"] - 1 == 7, "server alone, 8 at once with room for 7: exactly 7 leave", w.count()["chat"] - 1)
    w.control(gate=False)
    [t.join(20) for t in ts]
    u = w.sql("SELECT SUM(cost_usd) s, SUM(state = 'in_flight') o FROM provider_requests")[0]
    check(u["o"] == 0 and u["s"] < ONE, "the room comes back when the real size is known", u)
done()
