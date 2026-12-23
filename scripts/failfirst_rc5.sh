#!/bin/sh
# Run the regression tests for defects of older parts against a checkout of the exact RC4 commit and against this tree.
#   git worktree add --detach /some/dir fc3209a60cae919cbf85c867975193333649568b
#   scripts/failfirst_rc5.sh /some/dir
# On RC4 failures are expected (four of the parameters only cover neighbouring cases that RC4 already handled); here all pass.
set -eu
old="$1"
here="$(cd "$(dirname "$0")/.." && pwd)"
py="${PYTHON:-$here/.venv/bin/python}"
tests="tests/integration/test_rc5_older_defects.py tests/unit/test_grounding_rc5.py"
for t in $tests; do cp "$here/$t" "$old/$t"; done
echo "== RC4 (failures expected)"
(cd "$old" && PYTHONPATH="$old/backend" "$py" -m pytest -q -p no:cacheprovider --tb=no $tests 2>&1 | grep -E "^(FAILED|ERROR)|passed|failed") || true
echo "== this tree"
(cd "$here" && "$py" -m pytest -q -p no:cacheprovider $tests 2>&1 | grep -E "^(FAILED|ERROR)|passed|failed")
