"""The supply-chain rules of the notebooks, checked on the code that is really in each of them.

The helper cell is extracted from the generated notebooks and executed here (the notebooks themselves cannot be run on their
platforms from this environment).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NOTEBOOKS = sorted((ROOT / "workers").glob("*/*.ipynb"))


def _namespace(nb: Path) -> dict:
    cells = json.loads(nb.read_text())["cells"]
    src = next("".join(c["source"]) for c in cells if c["cell_type"] == "code" and "def verify_file" in "".join(c["source"]))
    ns: dict = {"__name__": "__main__"}
    exec(compile(src, str(nb), "exec"), ns)  # noqa: S102 - a cell this repository generates
    return ns


def test_every_notebook_has_the_verification_and_uses_it() -> None:
    assert len(NOTEBOOKS) == 3
    for nb in NOTEBOOKS:
        text = nb.read_text()
        assert "get_model(SESSION" in text and "own_source(" in text, nb
        assert not re.search(r"pip.{0,40}install(?!.{0,60}(cmake|uv|VLLM_TPU))", text), nb      # nothing else is installed


@pytest.mark.parametrize("nb", NOTEBOOKS, ids=lambda p: p.parent.name)
def test_everything_that_is_downloaded_is_pinned(nb: Path) -> None:
    ns = _namespace(nb)
    for spec in ns["CATALOG"].values():
        assert spec.source is None or re.fullmatch(r"sha256:[0-9a-f]{64}", spec.source[1])
    url, digest = ns["LLAMA_SOURCE"]
    assert url.startswith("https://files.pythonhosted.org/") and re.fullmatch(r"[0-9a-f]{64}", digest)
    assert re.fullmatch(r"vllm-tpu==[0-9.]+", ns["VLLM_TPU"])


@pytest.mark.parametrize("nb", NOTEBOOKS, ids=lambda p: p.parent.name)
def test_a_revision_must_be_a_full_commit_hash(nb: Path, tmp_path: Path) -> None:
    ns = _namespace(nb)
    for bad in ("", "main", "v1.0", "A" * 40, "a" * 39, None):
        with pytest.raises(ns["RuntimeCheckError"], match="HF_REVISION"):
            ns["own_source"]("o/r", "f.gguf", bad, "0" * 64, str(tmp_path))
    for bad in ("", "abc", None):          # until RC7 a missing checksum was only a warning
        with pytest.raises(ns["RuntimeCheckError"], match="HF_SHA256"):
            ns["own_source"]("o/r", "f.gguf", "a" * 40, bad, str(tmp_path))


@pytest.mark.parametrize("nb", NOTEBOOKS, ids=lambda p: p.parent.name)
def test_a_file_with_another_checksum_is_deleted(nb: Path, tmp_path: Path) -> None:
    ns = _namespace(nb)
    f = tmp_path / "model.gguf"
    f.write_bytes(b"synthetic model bytes" * 1000)
    good = hashlib.sha256(f.read_bytes()).hexdigest()
    ns["verify_file"](str(f), good)
    ns["verify_file"](str(f), "sha256:" + good)
    ns["verify_file"](str(f), good.upper())
    with pytest.raises(ns["RuntimeCheckError"], match="mismatch"):
        ns["verify_file"](str(f), "0" * 64)
    assert not f.exists()
