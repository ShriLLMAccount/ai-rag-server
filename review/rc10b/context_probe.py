"""Only synthetic content sent to the specified loopback fixture. PYTHONPATH=backend:scripts."""
import json
import tempfile
from pathlib import Path

from real_inference_smoke import App, RecordingProxy, Session, free_port


def run(tmp):
    proxy = RecordingProxy("http://127.0.0.1:18760/v1", "")
    app = App(tmp / "data", free_port(), free_port(), {"AIRAG_CONNECTIONS": "this_computer"})
    app.data_dir.mkdir()
    app.create_admin()
    proxy.start()
    stopped = False
    try:
        app.start()
        s = Session(f"http://127.0.0.1:{app.port}")
        s.login()
        provider = dict(id="engine", kind="openai_compatible", display_name="fixture", locality="local",
                        base_url=proxy.url, enabled=True, approved_classifications=["public", "private", "local_only"],
                        config=dict(max_retries=0, models=[dict(id="review", context_length=4096)]))
        s.http.put("/api/providers/engine", json=provider).raise_for_status()
        pid = s.http.post("/api/projects", json={"name": "Spindle"}).json()["id"]
        s.http.post("/api/files", data={"project_id": pid, "kind": "document"},
                    files={"file": ("schedule.md", b"Violet spindle inspection is every 37 hours.", "text/markdown")}).raise_for_status()
        assert s.http.post(f"/api/projects/{pid}/index").json()["indexed"] == 1
        cid = s.http.post("/api/conversations", json={"project_id": pid, "provider_id": "engine", "model": "review"}).json()["id"]

        def ask(text):
            return s.send(cid, text, params=dict(max_tokens=40, temperature=0), grounding="assisted", local_only=True)

        def received():
            return [x for x in proxy.requests if x["path"].endswith("chat/completions")][-1]["json"]["messages"]

        a = ask("When is the Violet spindle inspection? Cite its number.")
        msg = str(received())
        b = ask("How many hours was that?")
        history = any(m["role"] == "assistant" and "37" in str(m["content"]) for m in received())
        proxy.stop()
        stopped = True
        lost = ask("What about the spindle?")
        search = s.http.post(f"/api/projects/{pid}/search", json={"query": "spindle", "mode": "keyword"})
        return dict(source_tag='<source number="1"' in msg, fact="every 37 hours" in msg, legacy="SOURCE 1" in msg,
                    history=history, answers=[a.get("text"), b.get("text")],
                    outage=lost.get("end", {}).get("status"), http=lost["http_status"],
                    keyword_hits=len(search.json()["results"]))
    finally:
        app.stop()
        if not stopped:
            proxy.stop()


with tempfile.TemporaryDirectory() as root:
    print(json.dumps(run(Path(root)), indent=2))
