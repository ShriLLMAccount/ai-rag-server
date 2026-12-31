"""API-level cross-check. Every provider call ends in Recorder, never a network."""

import json
import secrets
import tempfile

import httpx
from ac_providers import Recorder
from fastapi.testclient import TestClient

from airag.api.app import create_app
from airag.config import load_settings
from airag.core.context import build_context
from airag.providers.diagnostics import encode_png


def run():
    outcomes = {}
    with tempfile.TemporaryDirectory() as folder:
        cfg = load_settings(env={"AIRAG_DATA_DIR": folder, "AIRAG_ALLOWED_HOSTS": "testserver"})
        ctx = build_context(cfg)
        secret = secrets.token_urlsafe(24)
        ctx.auth.create_user("operator", secret, is_admin=True)
        with TestClient(create_app(ctx, background=False)) as client:
            login = client.post("/api/auth/login", json={"username": "operator", "password": secret})
            client.headers["X-CSRF-Token"] = login.raise_for_status().json()["csrf_token"]
            for name, tariff, cap, report in [
                ("token_control", {"prompt": "0.000001", "completion": "0"}, 0, None),
                (
                    "image_budget",
                    {"prompt": "0.000001", "completion": "0.000002", "image": "0.40"},
                    0.02,
                    None,
                ),
                ("image_zero", {"prompt": "0", "completion": "0", "image": "0.40"}, 0, None),
                ("image_reported", {"prompt": "0", "completion": "0", "image": "0.40"}, 0, 0.40),
            ]:
                provider = {
                    "id": name,
                    "display_name": name,
                    "kind": "openai_compatible",
                    "locality": "cloud",
                    "base_url": f"https://{name.replace('_', '-')}.example.invalid/v1",
                    "approved_classifications": ["public", "private"],
                    "config": {
                        "keyless": True,
                        "may_cost": True,
                        "trust_env_proxy": False,
                        "daily_budget_usd": cap,
                        "models": ["sample"],
                        "capabilities": {"vision": True},
                    },
                }
                client.put(f"/api/providers/{name}", json=provider).raise_for_status()
                server = Recorder(ctx.db)
                server.listing = tariff
                server.host = name.replace("_", "-") + ".example.invalid"
                server.model = "sample"
                if report is not None:
                    server.usage = dict(server.usage, cost=report)
                ctx.providers.get(name)._transport = httpx.MockTransport(server)
                replies = []
                for _ in range(2):
                    cid = (
                        client.post("/api/conversations", json={"provider_id": name})
                        .raise_for_status()
                        .json()["id"]
                    )
                    upload = client.post(
                        "/api/files",
                        files={"file": ("sample.png", encode_png(4, 4, (1, 2, 3)), "image/png")},
                        data={"conversation_id": cid, "kind": "attachment"},
                    )
                    message = client.post(
                        f"/api/conversations/{cid}/messages",
                        json={
                            "content": "Name the colour.",
                            "attachment_ids": [upload.raise_for_status().json()["id"]],
                            "use_retrieval": False,
                            "stream": False,
                        },
                    )
                    replies.append(message.json().get("status", message.status_code))
                panel = client.get("/api/costs").raise_for_status().json()
                summary = next(p for p in panel["providers"] if p["id"] == name)
                outcomes[name] = {
                    "tariff": tariff,
                    "budget": summary["daily_budget_usd"],
                    "results": replies,
                    "posts": len(server.posts),
                    "images": sum("image_url" in json.dumps(p) for p in server.posts),
                    "ledger": [
                        {k: r[k] for k in ("reserved_usd", "cost_kind", "cost_usd")}
                        for r in reversed(panel["recent"])
                        if r["provider_id"] == name
                    ],
                }
                assert server.gets >= 1
    assert outcomes["token_control"]["posts"] == 0
    return outcomes


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
