#!/usr/bin/env python3
"""Measure the pages in a real browser, and what a question adds to the database, for this tree or another one (RC8 vs RC9).

    python scripts/bench_page.py [--tree /path/to/rc8] [--json out.json]

An installation of its own with 1,000 files, 100 conversations and one with 60 questions; the simulated provider answers. Every page is opened with an
empty cache ("first visit") and again in the same browser. Time: from the call until the text that a person waits for can be seen. Needs Node with
Playwright and Chromium, like the browser tests. Numbers describe the machine they were measured on; compare trees on the same idle machine only.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import httpx
from bench_scale import write_corpus
from bench_server import PASSWORD, Tree

ROOT = Path(__file__).resolve().parents[1]
PAGES = {"conversations": ("#/chat", ".conv-item, .conversation, .sidebar a"), "a conversation with 60 questions": ("#/chat/{long}", ".msg.assistant"),
         "files of a project": ("#/code", ".tree"), "administration": ("#/admin", "main h1, main h2")}
WALK = r"""
const { chromium } = require('playwright');
const { BASE, PASSWORD, PAGES, PROJECT } = process.env;
(async () => {
  const browser = await chromium.launch(), out = {};
  for (const [name, [path, wanted]] of Object.entries(JSON.parse(PAGES))) {
    const first = [], again = []; let bytes = 0, files = 0;
    for (let i = 0; i < 5; i++) {
      const context = await browser.newContext({ viewport: { width: 1366, height: 768 } }), page = await context.newPage();
      const s = await (await context.request.post(BASE + '/api/auth/login', { data: { username: 'bench', password: PASSWORD } })).json();
      if (!s.csrf_token) throw new Error('no session');
      await page.addInitScript((p) => sessionStorage.setItem('code.project', p), PROJECT);
      bytes = files = 0;
      page.on('response', async (r) => { if (!r.url().includes('/api/')) { files++; bytes += (await r.body().catch(() => '')).length; } });
      const open = async (list) => { const t = performance.now(); await page.goto(BASE + '/' + path); await page.locator(wanted).last().waitFor({ timeout: 20000 }); list.push(performance.now() - t); };
      await open(first); await page.waitForTimeout(150);
      const seen = [files, bytes];
      await page.goto('about:blank'); await open(again);
      [files, bytes] = seen;
      await context.close();
    }
    out[name] = { first, again, files, bytes };
  }
  await browser.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(String(e)); process.exit(1); });
"""



def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tree", type=Path, default=ROOT)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="airag-page-"))
    out: dict[str, Any] = {}
    t = Tree(a.tree.resolve(), tmp / "data")
    t.cli("user", "create", "--admin", "bench", "--password-stdin", stdin=PASSWORD + "\n")
    p, _ = t.serve()
    try:
        c = httpx.Client(base_url=f"http://127.0.0.1:{t.port}", trust_env=False, timeout=600)
        c.headers["X-CSRF-Token"] = c.post("/api/auth/login", json={"username": "bench", "password": PASSWORD}).json()["csrf_token"]
        pid = c.post("/api/projects", json={"name": "bench"}).json()["id"]
        write_corpus(t.data / "workspaces" / pid, 1000)
        c.post(f"/api/projects/{pid}/index").raise_for_status()
        for i in range(100):
            c.post("/api/conversations", json={"title": f"Conversation {i}"}).raise_for_status()
        long = c.post("/api/conversations", json={"title": "Long", "project_id": pid, "provider_id": "simulated"}).json()["id"]
        # The log of the database is written into the file when the last connection closes, so the size is read from the pages in use.
        def pages() -> int:
            code = "import sqlite3,sys; d=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True); print((d.execute('pragma page_count').fetchone()[0]-d.execute('pragma freelist_count').fetchone()[0])*d.execute('pragma page_size').fetchone()[0])"
            return int(subprocess.run([sys.executable, "-c", code, str(t.data / "airag.db")], capture_output=True, text=True, check=True).stdout)
        before = pages()
        for i in range(60):
            c.post(f"/api/conversations/{long}/messages", json={"content": f"What is the limit of the lantern rules in part {i}?", "stream": False}).raise_for_status()
        out["database, for each question with sources (KB)"] = round((pages() - before) / 60 / 1000, 1)
        env = {**os.environ, "BASE": f"http://127.0.0.1:{t.port}", "PASSWORD": PASSWORD, "PROJECT": pid, "PAGES": json.dumps({k: [x.format(long=long), w] for k, (x, w) in PAGES.items()})}
        r = subprocess.run(["node", "-e", WALK], env=env, capture_output=True, text=True, check=False, cwd=ROOT / "tests" / "e2e")
        if r.returncode:
            raise SystemExit(r.stderr[-800:])
        for name, x in json.loads(r.stdout).items():
            out[name] = {k + " (ms)": round(statistics.median(x[k])) for k in ("first", "again")} | {"files": x["files"], "KB": round(x["bytes"] / 1000)}
    finally:
        p.terminate()
        p.wait(timeout=30)
        shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps(out, indent=1))
    if a.json:
        a.json.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
