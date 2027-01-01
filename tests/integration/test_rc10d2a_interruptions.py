"""RC10D.2A, section 9: the application is ended at every single step of an operation that deletes, replaces or cleans up, and is started again.

After each: nothing that was deleted is found, nothing that stays is lost, the operation is not half done, it can be repeated, the database is whole,
the files are those that it knows, and a new backup has what it should have. The work is done in ``rc10d2a_crash.py``, which also says what a step is.

EVIDENCE LEVEL: real processes that end without any cleaning up; invented texts in temporary directories. No power failure was simulated.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "rc10d2a_crash.py"
OPERATIONS = ["document", "replace", "message", "conversation", "project", "workspace file", "edit", "rename", "index", "clean the index", "backup",
              "backup of a changed file"]


@pytest.mark.parametrize("operation", OPERATIONS)
def test_defect_an_end_at_any_step_leaves_nothing_half_done(tmp_path: Path, operation: str) -> None:
    r = subprocess.run([sys.executable, str(SCRIPT), operation, str(tmp_path / "w"), str(min(3, os.cpu_count() or 1))], capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.splitlines()[-1])
    assert out["killed"] == out["steps"] >= 5, "it was ended at each of them"
    assert out["wrong"] == {}
