"""RC10D.2B, section 11: a restore, the undoing of one and an upgrade are ended at every single step. The work is done in ``rc10d2b_crash.py``.

EVIDENCE LEVEL: real processes that end without any cleaning up; invented data in temporary directories. No power failure was simulated."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "rc10d2b_crash.py"


@pytest.mark.parametrize("operation", ["restore", "undo", "upgrade", "fresh"])
def test_defect_an_end_at_any_step_leaves_one_whole_state_with_what_was_decided_and_spent(tmp_path: Path, operation: str) -> None:
    r = subprocess.run([sys.executable, str(SCRIPT), operation, str(tmp_path / "w"), str(min(3, os.cpu_count() or 1))], capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.splitlines()[-1])
    assert out["killed"] == out["steps"] >= 30, "it was ended at each of them"
    assert out["wrong"] == {}
