"""Shows findings of the retrieval and grounding review through the HTTP API of the unmodified application. DEMONSTRATES EXISTING DEFECTS of RC9.

A scripted model gives the draft; no inference and no network. openpyxl is needed for the first part only.
Run:  AIRAG_SRC=<checkout> python api_findings.py
"""
import io

from _app import ask, check, client, index, outcome, project, search
from airag.evaluation.scripted import text_of
from airag.providers.base import ErrorCode, ProviderError
from airag.retrieval.chunking import estimate_tokens

print("1. columns of a spreadsheet")
try:
    import openpyxl
    wb = openpyxl.Workbook()
    for row in (["Article", "Price in euros", "Stock"], ["Bench", 45, 9], ["Hammock", 64, 31]):
        wb.active.append(row)
    b = io.BytesIO()
    wb.save(b)
    pid = project({"prices.xlsx": b.getvalue()})
    for mode in ("strict", "assisted"):
        for value, right in ((45, True), (9, False)):
            m, _ = ask(pid, "What does the bench cost?", f"The bench costs {value} euros.", mode)
            ok = outcome(m) in ("answered", "supported")
            check(ok == right, f"{mode}: 'costs {value} euros' ({'right' if right else 'the stock'}) -> {outcome(m)}: {m['content'][:70]!r}")
except ImportError:
    print("skipped: openpyxl is missing")

print("2. unit in capitals after a name")
for unit in ("gb", "GB"):
    pid = project({"plans.md": f"# Storage\n\nThe free account has 5 {unit}, Premium 200 {unit} and Business 1000 {unit}.\n"})
    for mode in ("strict", "assisted"):
        for value, right in ((200, True), (5, False)):
            m, _ = ask(pid, "How much storage does Premium have?", f"Premium has {value} {unit} of storage.", mode)
            check((outcome(m) in ("answered", "supported")) == right, f"{mode}: Premium {value} {unit} ({right}) -> {outcome(m)}")

print("3. window of the model and Japanese text")
for name, text in (("en 84,000 characters", "The population is fourteen. " * 3000), ("ja 5,100 characters", "東京都の人口は約千四百万人です。\n" * 300),
                   ("ja 24,000 characters", "東京都の人口は約千四百万人です。" * 1500)):
    sizes = []

    def reply(req, sizes=sizes):
        sizes.append(estimate_tokens(text_of(req)))
        if sizes[-1] > 8192:
            raise ProviderError(ErrorCode.CONTEXT_LENGTH, "prompt too long", provider_id="llm")
        return "ok"
    m, _ = ask(None, "What does the file say?", reply, "general", [text], max_context=8192)
    check(m["status"] == "complete", f"{name}: {m['status']}, prompt by the application's own estimate {sizes} tokens, window 8192")

print("4. files changed in the application")
pid = project({"a.md": "The zebra house opens in 2031.\n", "b.md": "The giraffe eats 30 kg a day.\n"})
r = client.put(f"/api/projects/{pid}/files/content", json={"path": "a.md", "content": "The zebra house opens in 2035.\n", "overwrite": True})
now = client.get(f"/api/projects/{pid}/files/content", params={"path": "a.md"}).json().get("content", "")
m, _ = ask(pid, "When does the zebra house open?", "The zebra house opens in 2031.")
st = client.get(f"/api/projects/{pid}/index").json()
print("   file now:", now.strip(), "| write", r.status_code)
check(outcome(m) != "answered", f"old value after the edit -> {outcome(m)}; source marked {[c.get('state') for c in m['citations'] if c['path'] == 'a.md']}; index says outdated_documents={st['outdated_documents']}")
client.post(f"/api/projects/{pid}/files/rename", json={"src": "b.md", "dst": "c.md"})
print("   delete", client.post(f"/api/projects/{pid}/files/delete", json={"path": "a.md"}).status_code)
found = [h["path"] for h in search(pid, "giraffe")]
check(found == ["c.md"], f"search after renaming b.md to c.md -> {found}")
found = [h["path"] for h in search(pid, "zebra")]
check(not found, f"search for the deleted file -> {found}")
m, model = ask(pid, "When does the zebra house open?", "x")
check("2031" not in model.prompt_text(), f"text of the deleted file is in what the model is sent: {'2031' in model.prompt_text()}")
index(pid)
check(not search(pid, "zebra"), "after an update of the index the deleted file is gone")
up = client.post("/api/files", files={"file": ("u.txt", b"The walrus pool is 12 m deep.", "text/plain")}, data={"project_id": pid, "kind": "document"}).json()["id"]
index(pid)
had = bool(search(pid, "walrus"))
client.delete(f"/api/files/{up}")
check(had and not search(pid, "walrus"), "an uploaded document is gone at once")

print("5. identical copies")
manual = "# Pump\n\nThe pump pressure limit and the pump service are described here. Pump pressure is checked weekly.\n"
spec = "# Specification of the site\n\nAmong many other things such as fences, gates, lamps and roads, the maximum allowed pressure of the pump is 7 bar.\n"
for copies in (1, 12):
    pid = project({**{f"backup{i}/manual.md": manual for i in range(copies)}, "spec.md": spec})
    m, _ = ask(pid, "What is the pump pressure limit?", "The maximum pressure of the pump is 7 bar.")
    check(outcome(m) == "answered", f"{copies} copies of the manual -> {outcome(m)}, sources given {[c['path'] for c in m['citations']]}")

print("6. number at the place where a long line is cut")
line = ("The hall is used for concerts and markets and has " * 40)[:1796] + " 12500 seats in total and a parking garage for visitors.\n"
for pad in ("\n", ""):
    pid = project({"hall.md": line[:1500] + pad + line[1500:]})
    where = "two lines" if pad else "one line of 1,850 characters"
    check(bool(search(pid, "12500")), f"search for 12500, {where} -> {len(search(pid, '12500'))} hits")
    m, _ = ask(pid, "How many seats does the hall have in total?", "The hall has 12500 seats in total.")
    check(outcome(m) == "answered", f"right answer, {where} -> {outcome(m)}")

print("7. other encoding")
pid = project({"preis.txt": "Die Miete beträgt 450 € – „kalt“.".encode("cp1252")})
d = client.get(f"/api/projects/{pid}/documents").json()["items"][0]
text = client.get(f"/api/projects/{pid}/documents/{d['id']}/passages").json()["passages"][0]["text"]
check("€" in text or d["error"], f"cp1252 file: status {d['status']}, remark {d['error']}, text {text!r}")
client.__exit__(None, None, None)
