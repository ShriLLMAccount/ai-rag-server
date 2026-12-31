"""DEMONSTRATES AN EXISTING DEFECT of RC9: a provider that was removed from the providers file stays switched on.

A provider from AIRAG_PROVIDERS_FILE is copied into the database at every start. When its entry (or the whole file) is taken away,
the copy stays: enabled, approved for the same data, still "managed by config". The page then offers neither Edit nor Delete for it,
PUT is refused with 409, and the command line has no command for it.

Run:  AIRAG_SRC=<checkout> python stale_config_provider.py      (needs the dependencies of the application; no network is used)
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or Path(__file__).resolve().parents[3])
sys.path.insert(0, str(SRC / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from airag.api.app import create_app  # noqa: E402
from airag.config import load_settings  # noqa: E402
from airag.core.context import build_context  # noqa: E402
from airag.providers.registry import RoutingPolicy  # noqa: E402

FILE = """[[providers]]
id = "hosted"
kind = "openai_compatible"
display_name = "A hosted service"
locality = "cloud"
base_url = "https://api.example.invalid/v1"
approved_classifications = ["public", "private"]
[providers.config]
may_cost = true
keyless = true
default_model = "m"
"""
PASSWORD = "correct horse battery"  # synthetic


def start(tmp: Path, **env: str):
    return build_context(load_settings(env={"AIRAG_DATA_DIR": str(tmp / "data"), "AIRAG_ALLOWED_HOSTS": "testserver", **env}))


def usable(ctx) -> str:
    try:
        return "yes: " + ctx.providers.route("private", RoutingPolicy(provider_id="hosted"))[0].provider.id
    except Exception as exc:
        return f"no: {exc} {getattr(exc, 'reasons', '')}"


def main() -> int:
    bad = 0
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        f = tmp / "providers.toml"
        f.write_text(FILE)
        ctx = start(tmp, AIRAG_PROVIDERS_FILE=str(f))
        ctx.auth.create_user("alice", PASSWORD, is_admin=True)
        print("with the entry:           enabled =", ctx.providers.get_config("hosted").enabled, "| private data routed there?", usable(ctx))
        ctx.db.close()
        for label, env, text in (("entry removed from file", {"AIRAG_PROVIDERS_FILE": str(f)}, ""), ("AIRAG_PROVIDERS_FILE unset", {}, "")):
            f.write_text(text)
            ctx = start(tmp, **env)
            cfg = ctx.providers.get_config("hosted")
            on = cfg is not None and cfg.enabled
            print(f"{label}: enabled = {on}, managed_by = {cfg and cfg.managed_by} | private data routed there?", usable(ctx))
            bad += on
            if not env and cfg is not None:
                with TestClient(create_app(ctx, background=False), base_url="http://testserver") as c:
                    r = c.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
                    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
                    body = {"id": "hosted", "kind": cfg.kind, "display_name": cfg.display_name, "locality": "cloud", "base_url": cfg.base_url,
                            "approved_classifications": ["public"], "enabled": False, "config": cfg.config}
                    r = c.put("/api/providers/hosted", json=body)
                    print("  switch it off through the interface: HTTP", r.status_code, r.json().get("detail"))
                    r = c.delete("/api/providers/hosted")
                    print("  DELETE by hand (the page has no button for it): HTTP", r.status_code, "- refused for PUT, accepted for DELETE")
            else:
                ctx.db.close()
    js = (SRC / "frontend/static/js/providers.js").read_text(encoding="utf-8")
    hidden = len(re.findall(r'own \? h\("button"', js))
    print(f"  providers.js: {hidden} buttons (Edit, Delete) are hidden for providers of the file")
    print("DEFECT: a removed provider stays usable" if bad else "PASS: a removed provider is not used any more")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
