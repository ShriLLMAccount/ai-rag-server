"""Purpose: start the UNMODIFIED application with invented data on a free loopback port, for the browser scripts in this folder.
No network, no inference: 'simulated' provider plus scripted in-process ones; sandbox replaced by the test-suite's local runner.
Run (normally through run.py):  AIRAG_SRC=<repo copy> PYTHONPATH=$AIRAG_SRC/backend python server.py DATA_DIR PORT
A second start on the same DATA_DIR keeps the data (used for kill/restart checks)."""
import json, os, re, sys
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next(p for p in Path(__file__).resolve().parents if (p / "backend/airag").is_dir()))
sys.path[:0] = [str(SRC / "backend"), str(SRC / "tests")]
import uvicorn  # noqa: E402
from airag.api.app import create_app  # noqa: E402
from airag.config import load_settings  # noqa: E402
from airag.core.context import build_context  # noqa: E402
from airag.evaluation.scripted import install  # noqa: E402
from airag.providers.base import ErrorCode, ProviderConfig, ProviderError  # noqa: E402
from fixtures.agent_harness import CALC, FIX, PLAN, WRONG, LocalRunner  # noqa: E402

PW = "correct-horse-battery-staple"  # synthetic
data, port = Path(sys.argv[1]), int(sys.argv[2])
extra = {k: v for k, v in os.environ.items() if k.startswith("AIRAG_") and k not in ("AIRAG_SRC",)}
ctx = build_context(load_settings(env={"AIRAG_DATA_DIR": str(data), "AIRAG_LOG_JSON": "false", **extra}))
fresh = not ctx.db.scalar("SELECT count(*) FROM users")
A = ["public", "private"]


def reply(req):
    q = str(req.messages[-1]["content"])
    q = q.split("Question: ")[-1]
    if "fail now" in q:
        raise ProviderError(ErrorCode.UNAVAILABLE, "scripted outage", retryable=False)
    m = re.findall(r'<source number="(\d+)"', str(req.messages))
    return f"Reply to: {q[:60]}. High tide is at noon{' [' + m[0] + ']' if m else ''}.\n\n- one\n- two\n\n```python\nprint(1)\n```\n"


if fresh:
    u = ctx.auth.create_user("admin", PW, is_admin=True)
    ctx.auth.create_user("bea", PW, is_admin=False)
    if not os.environ.get("AIRAG_EMPTY"):
        ex = ctx.db.execute
        for pid, name in (("p_00000000000000000000000000000001", "Shop"), ("p_00000000000000000000000000000002", "Calc")):
            ex("INSERT INTO projects(id, owner_id, name, classification, created_at, updated_at) VALUES (?, ?, ?, 'public', 1, 1)", (pid, u.id, name))
        for p, t in {"a.py": "x = 1\n", "src/b.py": "y = 1\n", "notes.md": "# Notes\n\nHigh tide is at noon.\n"}.items():
            ctx.workspace.write("p_00000000000000000000000000000001", p, t)
        for p, t in CALC.items():
            ctx.workspace.write("p_00000000000000000000000000000002", p, t)
        ctx.git.init("p_00000000000000000000000000000001"); ctx.git.commit("p_00000000000000000000000000000001", "one"); ctx.workspace.write("p_00000000000000000000000000000001", "a.py", "x = 2\n")
        ctx.patches.propose("p_00000000000000000000000000000001", {"new.py": "N = 1\n", "notes.md": "# Notes\n\nChanged.\n"}, title="Two changes", created_by=u.id)
        for i in range(2):
            ex("INSERT INTO executions(id, project_id, command_json, status, origin, limits_json, created_at) VALUES (?, 'p_00000000000000000000000000000001', ?, 'pending_approval', 'model', '{}', ?)", (f"x_{i:032x}", json.dumps({"argv": ["/bin/sh", "-c", "python a.py"], "display": f"python a.py {i}"}), 10 - i))
        for c, n in (("c_a", 2), ("c_b", 1), ("c_long", int(os.environ.get("AIRAG_LONG", "0")))):
            ex("INSERT INTO conversations(id, owner_id, title, provider_id, classification, created_at, updated_at) VALUES (?, ?, ?, 'llm', 'public', 1, 1)", (c, u.id, f"conv {c}"))
            for k in range(n):
                for j, role in enumerate(("user", "assistant")):
                    text = f"Question {k}?" if role == "user" else f"## Answer {k}\n\nThe **quay** is open from six to ten. " * 4 + "\n\n- a\n- b `c`\n\n```python\ndef f(x):\n    return x + 1\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
                    ex("INSERT INTO messages(id, conversation_id, role, content, status, created_at, updated_at) VALUES (?,?,?,?,'complete',?,1)", (f"{c}_{k}{j}", c, role, text, 2 + 2 * k + j))
        for i in range(int(os.environ.get("AIRAG_MANY", "0"))):
            ex("INSERT INTO conversations(id, owner_id, title, provider_id, classification, created_at, updated_at) VALUES (?, ?, ?, 'llm', 'public', 1, ?)", (f"c_m{i}", u.id, f"many {i}", 10 + i))
            ctx.workspace.write("p_00000000000000000000000000000002", f"many/f{i}.txt", f"File number {i} of many.\n")
if not os.environ.get("AIRAG_EMPTY"):
    install(ctx, "llm", [reply], first_token_delay_s=float(os.environ.get("AIRAG_DELAY", "0.1")), approved=A)
    install(ctx, "coder", [PLAN, WRONG, FIX.replace("return price - percent", "return price * percent"), FIX], first_token_delay_s=0.3)
    install(ctx, "ann", ['{"findings": []}']); install(ctx, "bob", ['{"findings": []}'])
    ctx.providers.upsert(ProviderConfig(id="slow", kind="simulated", display_name="slow", locality="local", approved_classifications=A, config={"token_delay_ms": 80}))
    ctx.providers.upsert(ProviderConfig(id="box", kind="openai_compatible", display_name="Box", locality="local", base_url="http://127.0.0.1:9/v1", approved_classifications=A, config={"models": ["m"], "default_model": "m", "max_retries": 0}))
    ctx.executions.backend = LocalRunner(ctx.settings.workspaces_dir)
print("READY", flush=True)
uvicorn.run(create_app(ctx, background=True), host="127.0.0.1", port=port, log_level="error")
