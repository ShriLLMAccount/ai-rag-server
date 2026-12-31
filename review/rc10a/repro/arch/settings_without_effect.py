"""DEMONSTRATES EXISTING DEFECTS of RC9: settings that are accepted, and do nothing.

1. `telemetry`, `memory_target_mb`: no code outside config.py reads them. `log_prompts` is handed on to ChatService, which never uses it,
   while `check-config` warns that "confidential prompts will be written to logs".
2. `sandbox.network = "bridge"` (in configuration/airag.toml.example, checked at the start): the commands still run without a network.
3. In the container installation, `backend = "broker"` in [sandbox] of the TOML file, or AIRAG_SANDBOX__BACKEND in .env, is overruled by
   compose.yaml, which takes AIRAG_SANDBOX_BACKEND (one underscore); without containers that one is the name that has no effect.
   `unknown_variables` (the warning about misspelt names) says nothing in either case.

Run:  AIRAG_SRC=<checkout> python settings_without_effect.py      (part 3 calls `docker compose config`, which starts nothing)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or Path(__file__).resolve().parents[3]).resolve()
sys.path.insert(0, str(SRC / "backend"))

from airag.config import SandboxSettings, load_settings, unknown_variables, validate_settings  # noqa: E402
from airag.sandbox.spec import build_spec  # noqa: E402

bad = 0


def say(defect: bool, text: str) -> None:
    global bad
    bad += defect
    print("DEFECT" if defect else "PASS  ", text)


code = "\n".join(p.read_text(encoding="utf-8") for p in (SRC / "backend").rglob("*.py") if p.name != "config.py")
for name in ("telemetry", "memory_target_mb", "log_prompts"):
    lines = [ln.strip() for ln in code.splitlines() if re.search(rf"\b{name}\b", ln)]
    used = [ln for ln in lines if not re.search(rf"{name}: bool = False|self\.{name} = {name}|{name}=(settings\.{name}|False)", ln)]  # only handed on
    say(not used, f"{name}: {len(lines)} mention(s) outside config.py, {len(used)} of them use the value")

spec = build_spec(SandboxSettings(network="bridge", allow_network=True), execution_id="x_" + "a" * 32, project_id="p_" + "a" * 32, argv=["true"])
say(spec.network == "none", f"sandbox.network = bridge, allow_network = true -> a command gets network = {spec.network}")

with tempfile.TemporaryDirectory() as tmp:
    env = {"AIRAG_DATA_DIR": tmp, "AIRAG_SANDBOX_BACKEND": "broker"}
    s = load_settings(env=env)
    say(s.sandbox.backend == "disabled" and not unknown_variables(env) and not any("SANDBOX" in w for w in validate_settings(s)),
        f"without containers, AIRAG_SANDBOX_BACKEND=broker -> backend = {s.sandbox.backend}, warnings: {unknown_variables(env)}")
    if shutil.which("docker"):
        shutil.copy(SRC / "compose.yaml", tmp)
        (Path(tmp) / "configuration").mkdir()
        (Path(tmp) / ".env").write_text(f"AIRAG_HOST_DATA_DIR={tmp}\nAIRAG_SANDBOX__BACKEND=broker\n")
        r = subprocess.run(["docker", "compose", "config", "--format", "json"], cwd=tmp, capture_output=True, text=True, timeout=60,
                           env={k: v for k, v in os.environ.items() if not k.startswith("AIRAG_")})
        if r.returncode:
            print("SKIP   docker compose config:", r.stderr.strip()[:200])
        else:
            given = json.loads(r.stdout)["services"]["app"]["environment"]
            got = {k: str(v) for k, v in given.items() if k.startswith("AIRAG_")} | {"AIRAG_DATA_DIR": tmp}
            s = load_settings(env=got)
            say(s.sandbox.backend == "disabled", f"compose, .env has AIRAG_SANDBOX__BACKEND=broker -> backend = {s.sandbox.backend}, warnings: {unknown_variables(got)}")
print("DEFECT" if bad else "PASS", f"{bad} setting(s) without effect")
raise SystemExit(bool(bad))
