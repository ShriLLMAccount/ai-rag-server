"""The model-download verification cell embedded in every worker notebook behaves as documented.

The cell is extracted from the generated notebooks and executed here (the notebooks themselves cannot be run in
this environment).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NOTEBOOKS = sorted((ROOT / "workers").glob("*/*.ipynb"))


def _namespace(nb: Path) -> dict:
    cells = json.loads(nb.read_text())["cells"]
    src = next("".join(c["source"]) for c in cells if c["cell_type"] == "code" and "def verify_model_file" in "".join(c["source"]))
    ns: dict = {}
    exec(compile(src, str(nb), "exec"), ns)  # noqa: S102 - a cell this repository generates
    return ns


def test_every_notebook_has_the_verification_cell_and_uses_it() -> None:
    assert len(NOTEBOOKS) == 3
    for nb in NOTEBOOKS:
        text = nb.read_text()
        assert "require_revision(HF_REVISION)" in text, nb
        assert "revision" in text and "HF_REVISION" in text, nb


@pytest.mark.parametrize("nb", NOTEBOOKS, ids=lambda p: p.parent.name)
def test_revision_must_be_a_full_commit_hash(nb: Path) -> None:
    ns = _namespace(nb)
    ns["require_revision"]("a" * 40)
    for bad in ("", "main", "v1.0", "A" * 40, "a" * 39, None):
        with pytest.raises(AssertionError):
            ns["require_revision"](bad)


@pytest.mark.parametrize("nb", NOTEBOOKS, ids=lambda p: p.parent.name)
def test_checksum_is_enforced_when_given_and_warned_about_when_missing(nb: Path, tmp_path: Path, capsys) -> None:
    ns = _namespace(nb)
    f = tmp_path / "model.gguf"
    f.write_bytes(b"synthetic model bytes" * 1000)
    good = hashlib.sha256(f.read_bytes()).hexdigest()
    ns["verify_model_file"](str(f), good)
    ns["verify_model_file"](str(f), good.upper())
    assert "verified" in capsys.readouterr().out
    with pytest.raises(AssertionError, match="mismatch"):
        ns["verify_model_file"](str(f), "0" * 64)
    ns["verify_model_file"](str(f), "")
    assert "WARNING" in capsys.readouterr().out
