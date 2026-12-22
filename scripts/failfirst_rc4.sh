#!/bin/sh
# Run the RC4 review regression tests against a checkout of the exact RC3 commit and against this tree.
#   git worktree add --detach /some/dir ca37008e4fc17bba947b024cf0bc973e30c5dffa
#   scripts/failfirst_rc4.sh /some/dir
# Every test is expected to FAIL on RC3 and to pass here.
set -eu
old="$1"
here="$(cd "$(dirname "$0")/.." && pwd)"
py="$here/.venv/bin/python"
cp "$here/tests/integration/test_rc4_review_fixes.py" "$old/tests/integration/"
cp "$here/tests/fixtures/scripted_provider.py" "$old/tests/fixtures/"
echo "== RC3 (failures expected)"
(cd "$old" && PYTHONPATH="$old/backend" "$py" -m pytest -q -p no:cacheprovider tests/integration/test_rc4_review_fixes.py 2>&1 | grep -E "^(FAILED|ERROR|[0-9]+ )|passed|failed") || true
echo "== this tree"
(cd "$here" && "$py" -m pytest -q -p no:cacheprovider tests/integration/test_rc4_review_fixes.py 2>&1 | tail -3)
