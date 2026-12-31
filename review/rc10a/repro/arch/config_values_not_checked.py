"""DEMONSTRATES EXISTING DEFECTS of RC9: `airag check-config` accepts values with which the application cannot work.

For each value: does load_settings/validate_settings (what `check-config` runs) accept it, and what happens then in a small
application with one user, one project and one document. Expected for a value that cannot work: refused, or a warning.

Run:  AIRAG_SRC=<checkout> python config_values_not_checked.py      (no network)
"""
from __future__ import annotations

import os
import sys
import tempfile
import warnings
from pathlib import Path

warnings.simplefilter("ignore")
SRC = Path(os.environ.get("AIRAG_SRC") or Path(__file__).resolve().parents[3])
sys.path.insert(0, str(SRC / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from airag.api.app import create_app  # noqa: E402
from airag.config import ConfigError, load_settings, validate_settings  # noqa: E402
from airag.core.context import build_context  # noqa: E402
from airag.core.logging import setup_logging  # noqa: E402

PASSWORD = "correct horse battery"  # synthetic
CASES = [{}, {"API_RATE_PER_MINUTE": "0"}, {"LOGIN_MAX_FAILURES": "0"}, {"SESSION_IDLE_HOURS": "0"}, {"LOG_LEVEL": "LOUD"}, {"RETRIEVAL__TOP_K": "0"},
         {"RETRIEVAL__TOP_K": "-3"}, {"RETRIEVAL__CONTEXT_TOKEN_BUDGET": "0"}, {"RETRIEVAL__CHUNK_CHARS": "0", "RETRIEVAL__CHUNK_OVERLAP_CHARS": "-1"},
         {"RETRIEVAL__HASH_DIM": "0"}, {"RETRIEVAL__MAX_FILE_BYTES": "0"}]


def works(ctx) -> list:
    out: list = []
    ctx.auth.create_user("alice", PASSWORD, is_admin=True)
    with TestClient(create_app(ctx, background=False), base_url="http://testserver", raise_server_exceptions=False) as c:
        r = c.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
        out.append(f"login {r.status_code}")
        if r.status_code != 200:
            return out
        c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        r = c.post("/api/projects", json={"name": "x", "classification": "private"})
        out.append(f"new project {r.status_code}")
        if r.status_code >= 300:
            return out
        pid = r.json()["id"]
        r = c.post("/api/files", data={"project_id": pid, "classification": "private", "kind": "document"}, files={"file": ("a.md", b"# Tide\nThe quay opens at nine o clock.\n")})
        out.append(f"upload {r.status_code}")
        r = c.post(f"/api/projects/{pid}/index")
        out.append(f"index {r.status_code}, {r.json().get('chunks')} passages, {r.json().get('errors')} errors" if r.status_code == 200 else f"index {r.status_code}")
        r = c.post(f"/api/projects/{pid}/search", json={"query": "when does the quay open"})
        conv = c.post("/api/conversations", json={"title": "t", "project_id": pid, "provider_id": "simulated"}).json()
        r2 = c.post(f"/api/conversations/{conv.get('id')}/messages", json={"content": "when does the quay open?", "use_retrieval": True})
        m = [x for x in c.get(f"/api/conversations/{conv.get('id')}").json().get("messages", []) if x["role"] == "assistant"]
        out.append(f"question {r2.status_code}, {len(m[-1].get('citations') or []) if m else '-'} sources")
        out.append(f"search {r.status_code}, {len(r.json().get('results', r.json().get('hits', []))) if r.status_code == 200 else '-'} found")
    return out


def main() -> int:
    bad, reference = 0, None
    for case in CASES:
        with tempfile.TemporaryDirectory() as tmp:
            env = {"AIRAG_DATA_DIR": tmp, "AIRAG_ALLOWED_HOSTS": "testserver", **{"AIRAG_" + k: v for k, v in case.items()}}
            try:
                s = load_settings(env=env)
            except ConfigError as exc:
                print("PASS   refused:", case, "-", exc)
                continue
            said = [w for w in validate_settings(s)]
            try:
                setup_logging(s.log_level, True, "", 1)
                result = works(build_context(s))
            except Exception as exc:
                result = [f"does not start: {type(exc).__name__}: {str(exc)[:120]}"]
            reference = reference or result
            same = result == reference
            bad += not same and not said
            print("ok    " if same else "DEFECT", "accepted without a word:" if not said else f"warned {said}:", case or "(defaults)", "->", "; ".join(result))
    print("DEFECT" if bad else "PASS", f"{bad} value(s) accepted that break something")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
