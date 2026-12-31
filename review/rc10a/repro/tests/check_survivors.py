"""Are the survivors of the mutation run real? Applies each mutant to a DISPOSABLE copy and runs the test in test_for_survivors.py that is named after it:
'caught' = the mutant changes behaviour (no equivalent mutant) and one test would protect it.

Run: AIRAG_SRC=/path/to/DISPOSABLE/copy python check_survivors.py [IDs]
"""
import os
import pathlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from mutants import M  # noqa: E402

SRC, HERE = pathlib.Path(os.environ["AIRAG_SRC"]).resolve(), pathlib.Path(__file__).resolve().parent
tests = (HERE / "test_for_survivors.py").read_text()
ids = sys.argv[1:] or sorted(set(re.findall(r"def test_([A-Z]\d\d)_", tests)))
for mid, rel, line, old, new, _, what in M:
    if mid not in ids:
        continue
    path = SRC / "backend" / "airag" / rel
    orig = path.read_bytes()
    lines = orig.decode().split("\n")
    assert lines[line - 1].count(old) == 1, mid
    lines[line - 1] = lines[line - 1].replace(old, new)
    try:
        path.write_text("\n".join(lines))
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "--no-header", "-W", "ignore", "-p", "no:cacheprovider", "-p", "conftest", f"--rootdir={SRC}", "-c", "pyproject.toml",
                                f"--basetemp={tmp}/b", "-k", f"test_{mid}_", str(HERE / "test_for_survivors.py")], cwd=SRC, capture_output=True, text=True,
                               env={**os.environ, "PYTHONPATH": f"{SRC}/backend:{SRC}/tests", "PYTHONDONTWRITEBYTECODE": "1"})
    finally:
        path.write_bytes(orig)
    print(f"{mid} {'caught' if r.returncode == 1 else 'NOT caught' if r.returncode == 0 else 'rc ' + str(r.returncode)}  {rel}:{line}  {what}", flush=True)
