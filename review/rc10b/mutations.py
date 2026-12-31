"""Four independent functional mutations, each confined to a disposable RC9 archive."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = "9b72d872ca64fb5bd80943173f8c0432e879d9ab"
CHAT = "tests/integration/test_chat_and_retrieval.py::test_"
INDEX = CHAT + "index_search_incremental_and_delete"
CASES = [
    ("restart_status", "core/chat.py", "SET status = 'interrupted', error = COALESCE",
     "SET status = 'complete', error = COALESCE", CHAT + "restart_marks_streaming_messages_interrupted"),
    ("duplicate", "api/routes_chat.py", 'and once and (same :=', 'and False and (same :=',
     "tests/integration/test_rc9_documents.py::test_the_same_content_is_not_stored_twice_when_that_is_asked"),
    ("incremental_count", "retrieval/service.py", "stats[result] += 1",
     'stats["indexed" if result == "unchanged" else result] += 1', INDEX),
    ("deferred_delete", "api/routes_chat.py", "source = 'upload' AND source_ref = ?",
     "source = 'upload' AND source_ref = ? AND 0", INDEX),
]


def run(root, nodes):
    env = dict(os.environ, PYTHONPATH=str(root / "backend"), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", *nodes],
                       cwd=root, env=env, capture_output=True, text=True, timeout=180)
    assert p.returncode in (0, 1) and "ERROR " not in p.stdout, p.stdout[-600:]
    return p.returncode, p.stdout.strip().splitlines()[-1]


def main():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        # Only the known fixed application tree, no deployed installation or configuration.
        archive = subprocess.check_output(["git", "archive", BASE])
        subprocess.run(["tar", "-x", "-C", d], input=archive, check=True)
        nodes = sorted({case[-1] for case in CASES})
        results = {}
        for order, tests in (("control", nodes), ("reverse", nodes[::-1])):
            code, line = run(root, tests)
            assert not code, line
            results[order] = line
        for name, rel, old, new, node in CASES:
            path = root / "backend/airag" / rel
            text = path.read_text()
            assert text.count(old) == 1
            try:
                path.write_text(text.replace(old, new))
                code, line = run(root, [node])
                results[name] = {"detected": code == 1, "summary": line}
            finally:
                path.write_text(text)
        print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
