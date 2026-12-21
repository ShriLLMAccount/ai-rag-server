"""Static and executable checks for notebook worker templates and configuration examples."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from airag.config import load_settings
from airag.core.context import build_context

ROOT = Path(__file__).resolve().parents[2]
NOTEBOOKS = sorted((ROOT / "workers").glob("*/*.ipynb"))
CLIENT = ROOT / "workers" / "common" / "airag_worker.py"


def _cells(nb_path: Path, kind: str = "code") -> list[str]:
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    return ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == kind]


def test_notebooks_exist_and_are_generated_from_source() -> None:
    assert len(NOTEBOOKS) == 3
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_notebooks.py"), "--check"],
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("nb", NOTEBOOKS, ids=lambda p: p.parent.name)
def test_notebook_safety_properties(nb: Path) -> None:
    code = _cells(nb)
    for c in code:
        ast.parse(c)
    text = "\n".join(code)
    prose = "\n".join(_cells(nb, "markdown"))
    assert "I_HAVE_REVIEWED_THE_TERMS = False" in text
    assert "UNVERIFIED" in prose
    assert "keepalive" in prose.lower()
    # Inference servers bind to loopback inside the session only.
    assert '"--host", "127.0.0.1"' in text
    assert "0.0.0.0" not in text  # noqa: S104 - asserting the absence of a wildcard bind
    # The worker only talks HTTPS to the AIRAG server and the token is never printed.
    assert 'SERVER_URL.startswith("https://")' in text
    assert not re.search(r"print\([^)]*ENROLLMENT_TOKEN", text)
    assert not re.search(r"\bwe_[A-Za-z0-9_-]{10,}|\bwk_[A-Za-z0-9_-]{10,}", text)
    # No shell pipelines that execute downloaded content.
    assert not re.search(r"curl[^\n]*\|\s*(ba)?sh", text)


def _fetch_cell(nb: Path) -> str:
    return next(c for c in _cells(nb) if "WORKER_CLIENT_SHA256" in c and "urlopen" in c)


def _run_fetch(cell: str, cwd: Path, **values: str) -> subprocess.CompletedProcess:
    for k, v in values.items():
        cell = re.sub(rf'^{k} = "".*$', f"{k} = {v!r}", cell, flags=re.M)
    script = cwd / "cell.py"
    script.write_text(cell, encoding="utf-8")
    return subprocess.run([sys.executable, "-I", str(script)], cwd=cwd, capture_output=True, text=True,
                          check=False, env={"PATH": os.environ.get("PATH", "")})


def test_worker_client_fetch_enforces_checksum(tmp_path: Path) -> None:
    cell = _fetch_cell(NOTEBOOKS[0])
    good = hashlib.sha256(CLIENT.read_bytes()).hexdigest()
    url = CLIENT.as_uri()  # file:// keeps the test offline

    r = _run_fetch(cell, tmp_path, WORKER_CLIENT_URL=url)
    assert r.returncode != 0 and "WORKER_CLIENT_SHA256" in (r.stdout + r.stderr)
    assert not (tmp_path / "airag_worker.py").exists()

    r = _run_fetch(cell, tmp_path, WORKER_CLIENT_URL=url, WORKER_CLIENT_SHA256="0" * 64)
    assert r.returncode != 0 and "checksum mismatch" in (r.stdout + r.stderr)
    assert not (tmp_path / "airag_worker.py").exists()

    r = _run_fetch(cell, tmp_path, WORKER_CLIENT_URL=url, WORKER_CLIENT_SHA256=good)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "airag_worker.py").read_bytes() == CLIENT.read_bytes()


def test_terms_gate_stops_execution(tmp_path: Path) -> None:
    for nb in NOTEBOOKS:
        gate = next(c for c in _cells(nb) if "I_HAVE_REVIEWED_THE_TERMS" in c)
        script = tmp_path / "gate.py"
        script.write_text(gate, encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", str(script)], capture_output=True, text=True, check=False)
        assert r.returncode != 0 and "Review the platform terms" in r.stderr


def test_configuration_examples_load_and_validate(tmp_path: Path) -> None:
    cfg = tmp_path / "airag.toml"
    shutil.copy(ROOT / "configuration" / "airag.toml.example", cfg)
    s = load_settings(env={"AIRAG_DATA_DIR": str(tmp_path / "data")}, config_file=str(cfg))
    assert s.host == "127.0.0.1" and s.sandbox.backend == "disabled" and not s.log_prompts
    s.providers_file = str(ROOT / "configuration" / "providers.toml.example")
    ctx = build_context(s)
    cfgs = {c.id: c for c in ctx.providers.list_configs()}
    examples = {k: v for k, v in cfgs.items() if k != "simulated"}
    assert len(examples) >= 5
    assert all(not c.enabled for c in examples.values()), "examples must start disabled"
    for c in examples.values():
        if c.locality == "cloud":
            assert c.approved_classifications == ["public"]
            assert c.base_url.startswith("https://")
        if "local_only" in c.approved_classifications:
            assert c.locality == "local"
    ctx.db.close()


def test_env_example_has_no_values_that_look_like_secrets() -> None:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if any(w in key for w in ("TOKEN", "KEY", "PASSWORD", "SECRET")):
            assert value in ("", "replace-me"), key
