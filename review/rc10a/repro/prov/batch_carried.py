"""The manually carried notebook job, from the export to the import, with everything that can go wrong on the way.

The real application (HTTP interface in this process), the real notebook-side program workers/common/airag_batch.py as its own process, and a fake
OpenAI-compatible model server on 127.0.0.1. SIMULATED: no notebook service and no real model take part.
Lines that begin with LIMIT show existing limits of RC9 (documented: results are refused after the expiry, 14 days at most); all other lines say PASS on RC9.
Run:  python batch_carried.py      (AIRAG_SRC=<source root> if needed; about 15 seconds)
"""
import json
import logging
import re
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from _common import ROOT, new_ctx, say
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.providers.base import ProviderConfig
from airag.workers import batch

logging.disable(logging.CRITICAL)
sys.path.insert(0, str(ROOT / "workers" / "common"))
NB = ROOT / "workers" / "common" / "airag_batch.py"
how = {"cut": False}
asked = []


class Model(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        asked.append(body)
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        q = body["messages"][-1]["content"]
        out = [{"model": "tiny", "choices": [{"delta": {"content": f"ANSWER TO {q} \U0001f600 \u4e2d"}}]}]
        if not how["cut"]:
            out += [{"choices": [{"delta": {}, "finish_reason": "stop"}]}, {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 9, "total_tokens": 16}}]
        self.wfile.write(b"".join(b"data: " + json.dumps(x).encode() + b"\n\n" for x in out) + (b"" if how["cut"] else b"data: [DONE]\n\n"))


srv = ThreadingHTTPServer(("127.0.0.1", 0), Model)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_port}/v1"
tmp = Path(tempfile.mkdtemp(prefix="airag-repro-"))

ctx = new_ctx(allowed_hosts="testserver", api_rate_per_minute="1000000")
ctx.auth.create_user("alice", "correct-horse-battery-staple", is_admin=True)


def provider(**kw):
    ctx.providers.upsert(ProviderConfig(id="nb", kind="batch_export", display_name="Notebook", locality="cloud", approved_classifications=["public"],
                                        config={"default_model": "tiny", **kw}))


def notebook(job, out):
    f = tmp / f"{out}.job.json"
    f.write_text(job)
    r = subprocess.run([sys.executable, "-I", str(NB), "--job", str(f), "--inference-url", URL, "--out", str(tmp / out)], capture_output=True, text=True, timeout=60)
    return r.returncode, (tmp / out).read_text() if (tmp / out).exists() else "", (r.stdout + r.stderr).strip()


with TestClient(create_app(ctx, background=False), base_url="http://testserver") as c:
    c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "alice", "password": "correct-horse-battery-staple"}).json()["csrf_token"]

    def export(q, cid=None):
        cid = cid or c.post("/api/conversations", json={"provider_id": "nb", "model": "tiny", "classification": "public"}).json()["id"]
        r = c.post(f"/api/conversations/{cid}/messages", json={"content": q, "stream": False})
        jid = re.search(r"bj_[0-9a-f]+", json.dumps(r.json())).group(0)
        return cid, jid, c.get(f"/api/batch/jobs/{jid}/file").text

    def last(cid):
        return c.get(f"/api/conversations/{cid}").json()["messages"][-1]

    def put(jid, text):
        return c.post(f"/api/batch/jobs/{jid}/result", content=text.encode())

    provider()
    a, ja, fa = export("question A")
    b, jb, fb = export("question B")
    rc, ra, _ = notebook(fa, "a.result.json")
    _, rb, _ = notebook(fb, "b.result.json")
    say(not (rc == 0 and put(ja, rb).status_code == 409 and "Batch job" in last(a)["content"]), "result of job B offered for job A: refused, nothing changed")
    forged = json.loads(rb) | {"job_id": ja}
    say(put(ja, json.dumps(forged)).status_code != 409, "the same with the job id rewritten: refused")
    n = 0
    for k, change in {"text": lambda r: r["output"].update(text="other"), "model": lambda r: r["output"].update(model="other"), "tokens": lambda r: r["usage"].update(prompt_tokens=1),
                      "finish": lambda r: r["output"].update(finish_reason="length"), "nonce": lambda r: r.update(nonce="0" * 32), "digest": lambda r: r.update(result_digest="sha256:0"),
                      "input": lambda r: r.update(input_digest="sha256:0"), "format": lambda r: r.update(format="airag-batch-result/2")}.items():
        r = json.loads(ra)
        change(r)
        n += put(ja, json.dumps(r)).status_code in (400, 409)
    say(n != 8, f"{n} of 8 single changes to a result file are refused")
    say(put(ja, ra[: len(ra) // 2]).status_code != 400, "half a result file: refused")
    with ThreadPoolExecutor(8) as ex:
        codes = sorted(ex.map(lambda _: put(ja, ra).status_code, range(8)))
    m = last(a)
    say(codes != [200] + [409] * 7 or "ANSWER TO question A" not in m["content"] or "\U0001f600" not in m["content"], f"the same result imported 8 times at once: {codes}; the message is {m['content']!r}")

    how["cut"] = True
    cid, jid, f = export("question C")
    rc, res, said = notebook(f, "c.result.json")
    say(rc == 0 or bool(res), f"the model server breaks off: exit {rc}, no result file, partial text kept: {(tmp / 'c.result.json.partial.txt').exists()}")
    how["cut"] = False
    rc, res, _ = notebook(f, "c.result.json")
    say(put(jid, res).status_code != 200, "the same job run again and imported")

    # a question that is changed while its job is away
    cid, jid, f = export("question D, first version")
    _, res, _ = notebook(f, "d.result.json")
    q = next(x for x in c.get(f"/api/conversations/{cid}").json()["messages"] if x["role"] == "user")
    r = c.post(f"/api/messages/{q['id']}/edit", json={"content": "question D, second version", "stream": False})
    old = ctx.db.one("SELECT m.replaced_at FROM batch_jobs j JOIN messages m ON m.id = j.message_id WHERE j.id = ?", (jid,))
    jobs = {x["id"]: x["status"] for x in c.get("/api/batch/jobs").json()}
    code = put(jid, res)
    visible = [x["content"][:40] for x in c.get(f"/api/conversations/{cid}").json()["messages"]]
    hidden = old is not None and old["replaced_at"] is not None
    say(hidden and code.status_code == 200, f"question changed after the export (HTTP {r.status_code}): the job of the set-aside version is still {jobs.get(jid)!r}; its import answers {code.status_code} "
        f"{str(code.json())[:90]}, and the conversation shows {visible}")

    # finished in time, carried home too late
    provider(export_ttl_hours=1)
    cid, jid, f = export("question E")
    _, res, _ = notebook(f, "e.result.json")
    real, batch.now = batch.now, lambda: real() + 3700
    code = put(jid, res)
    batch.now = real
    print("LIMIT   " + f"answer computed within the time limit, imported 100 seconds after it: {code.status_code} {code.json().get('detail')}")

    for hours in (0.01, 1000):
        provider(export_ttl_hours=hours)
        _, _, f = export("question F")
        j = json.loads(f)
        got = (j["expires_at"] - j["created_at"]) / 3600
        print("LIMIT   " + f"export_ttl_hours = {hours} is accepted by the settings; the job is valid for {got:g} h")
    say(bool([x for x in asked if "api" in json.dumps(x).lower() and "key" in json.dumps(x).lower()]), f"{len(asked)} requests reached the model server")
srv.shutdown()
