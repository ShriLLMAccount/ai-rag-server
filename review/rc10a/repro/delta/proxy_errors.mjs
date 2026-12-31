// CLAUDE-001. Demonstrates an EXISTING FAILURE of RC9: the page of a proxy (403, 413, 429, 500) is shown to the user as raw HTML.
// node review/rc10a/repro/delta/proxy_errors.mjs [folder of the application]        exit 1 = the defect is present
import { createServer } from "node:http";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
const root = process.argv[2] || new URL("../../../../", import.meta.url).pathname;
const dir = mkdtempSync(join(tmpdir(), "rc10a-"));
writeFileSync(join(dir, "api.mjs"), readFileSync(join(root, "frontend/static/js/api.js")));
globalThis.window = { dispatchEvent() {} };
globalThis.CustomEvent = class {};
const { get } = await import(join(dir, "api.mjs"));
const page = (c, t) => `<html>\r\n<head><title>${c} ${t}</title></head>\r\n<body>\r\n<center><h1>${c} ${t}</h1></center>\r\n<hr><center>nginx</center>\r\n</body>\r\n</html>`;
const cases = { 403: "Forbidden", 413: "Request Entity Too Large", 429: "Too Many Requests", 500: "Internal Server Error", 502: "Bad Gateway" };
let bad = 0;
const server = createServer((q, r) => { const c = Number(q.url.slice(1)); r.writeHead(c, { "content-type": "text/html" }); r.end(page(c, cases[c])); });
server.listen(0, "127.0.0.1", async () => {
  for (const c of Object.keys(cases)) {
    try { await get(`http://127.0.0.1:${server.address().port}/${c}`); } catch (e) {
      const raw = e.message.includes("<");
      bad += raw;
      console.log(raw ? "DEFECT" : "ok    ", c, JSON.stringify(e.message).slice(0, 100));
    }
  }
  server.close();
  rmSync(dir, { recursive: true });
  process.exitCode = bad ? 1 : 0;
});
