"""A small invented project for trying things out, with questions whose answers are known.

It contains, on purpose: a document that contradicts the configuration, an outdated document, a defect with a failing test, a
defect without one, and nothing at all about some of the questions.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
NAME = "Ferry desk (sample)"


def files() -> dict[str, str]:
    root = HERE / "project"
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in sorted(root.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts}


def questions() -> dict[str, Any]:
    return dict(json.loads((HERE / "questions.json").read_text(encoding="utf-8")))
