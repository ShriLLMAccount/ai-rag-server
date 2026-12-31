"""Cross-process RC9 replay. No deployed account, network service or real documents."""
import argparse
import hashlib
import json
import os
import secrets
import sqlite3
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.config import Settings
from airag.core.context import build_context
from airag.ops.backup import create_backup, restore_backup


def trial(root, reverse):
    password = secrets.token_hex(20)
    location = root / "one"
    settings = Settings(data_dir=location, connections="this_computer")
    data = {}
    for phase in ("install", "restart", "restore"):
        if phase == "restore":
            archive = create_backup(settings, root / "travel.tar.gz")
            location = root / "other"
            restore_backup(archive, location)
        settings = Settings(data_dir=location, connections="this_computer")
        ctx = build_context(settings)
        if phase == "install":
            for name in ("owner", "reader"):
                ctx.auth.create_user(name, password, is_admin=name == "owner")
        with TestClient(create_app(ctx, background=False), base_url="http://localhost") as client:
            def post(route, **kwargs):
                reply = client.post("/api/" + route, **kwargs)
                assert reply.status_code == 200, (route, reply.status_code, reply.text[:180])
                return reply.json()

            def login(name):
                client.cookies.clear()
                client.headers.pop("X-CSRF-Token", None)
                client.headers["X-CSRF-Token"] = post("auth/login", json={"username": name, "password": password})["csrf_token"]

            login("owner")
            if phase == "install":
                pid = post("projects", json={"name": "Spindle"})["id"]
                route = "projects/" + pid
                corpus = ["ash", "oak", "fir", "elm", "yew"]
                if reverse:
                    corpus.reverse()
                for label in corpus:
                    body = f"Clockwork system. Limit 94 mm. Station {label}."
                    post("files", data={"kind": "document", "project_id": pid, "once": "true"},
                         files={"file": (label + ".txt", body, "text/plain")})
                assert post(route + "/index")["indexed"] == 5
                assert post(route + "/index")["unchanged"] == 5
                cid = post("conversations", json={"project_id": pid, "provider_id": "simulated"})["id"]
                turn = post("conversations/" + cid + "/messages", json={
                    "content": "Clockwork system limit?", "stream": False, "grounding": "assisted",
                    "local_only": True, "retrieval_mode": "keyword", "top_k": 3,
                })
                assert not turn["error"] and len(turn["citations"]) == 3
                original = [c["document_id"] for c in turn["citations"]]
            db = ctx.db
            assert db.scalar("PRAGMA integrity_check") == "ok" and not db.query("PRAGMA foreign_key_check")
            docs = [list(r) for r in db.query("SELECT path, status, chunk_count FROM documents ORDER BY path")]
            assert len(docs) == 5 and all(row[2] == 1 for row in docs)
            m = client.get("/api/conversations/" + cid).json()["messages"]
            assert len(m) == 2 and m[-1]["content"] == turn["content"]
            assert [x["document_id"] for x in m[-1]["citations"]] == original
            def ranks(route=route):
                result = post(route + "/search", json={"query": "Clockwork system limit?", "mode": "keyword", "top_k": 5})
                return [[row["path"], row["score"]] for row in result["results"]]
            hits = ranks()
            assert len(hits) == 5 and hits == ranks()
            cites = [[x[k] for k in ("path", "document_sha256", "start_line", "end_line")] for x in m[-1]["citations"]]
            assert [c[0] for c in cites] == [h[0] for h in hits[:3]]
            assert set(original) <= {r[0] for r in db.query("SELECT id FROM documents")}
            assert client.get("/api/projects/" + pid).json()["name"] == "Spindle"
            login("reader")
            isolated = [client.get("/api/" + path).status_code for path in (route, "conversations/" + cid, route + "/index")]
            assert isolated == [404] * 3
            data[phase] = dict(docs=docs, hits=hits, cites=cites, isolation=isolated,
                               answer=m[-1]["content"], status=m[-1]["status"])
    assert data["install"] == data["restart"] == data["restore"]
    return data["install"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--detail", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        normalized = trial(Path(folder), args.reverse)
    print(json.dumps(dict(python=sys.version.split()[0], sqlite=sqlite3.sqlite_version,
                          seed=os.getenv("PYTHONHASHSEED"), tz=os.getenv("TZ"), locale=os.getenv("LC_ALL"),
                          reverse=args.reverse, phases_equal=True, ranks=[x[0] for x in normalized["hits"]],
                          sha256=hashlib.sha256(json.dumps(normalized, sort_keys=True).encode()).hexdigest(),
                          **({"detail": normalized} if args.detail else {}))))
