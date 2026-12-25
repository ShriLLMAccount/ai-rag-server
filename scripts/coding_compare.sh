#!/bin/bash
# Compare two versions of the application, and a single request to the model, on benchmark tasks.
#
#   scripts/coding_compare.sh OUTDIR OLD_ROOT NEW_ROOT TASK...
#
# OLD_ROOT and NEW_ROOT are checkouts (git worktree add ...). Each task runs with all three variants before
# the next one starts, in an order that changes from task to task, so the comparison is balanced wherever it
# ends. Results that already exist in OUTDIR are kept: start it again to continue. Answers are not shown.
# The model server is started beforehand; settings through the environment:
#   LLM_URL (http://127.0.0.1:18082/v1)  MODEL (gpt-oss)  LABEL  MODEL_CONFIG ({"native_tools": true})  SPLIT (heldout)
#   PYTHON (.venv/bin/python)  DRY_RUN=1 only prints the commands
set -u
[ $# -ge 4 ] || { sed -n '2,13p' "$0"; exit 2; }
root=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$1" && out=$(cd "$1" && pwd) && old=$(cd "$2" && pwd) && new=$(cd "$3" && pwd) || exit 2
shift 3
config=${MODEL_CONFIG-'{"native_tools": true}'}
run() { # NAME APP_ROOT ARGS...
  local name=$1 app=$2; shift 2
  ${DRY_RUN:+echo} "${PYTHON:-$root/.venv/bin/python}" "$new/scripts/coding_eval.py" run --data rc6 --split "${SPLIT:-heldout}" \
    --llm-url "${LLM_URL:-http://127.0.0.1:18082/v1}" --model "${MODEL:-gpt-oss}" --label "${LABEL:-gpt-oss 20B MXFP4 (reasoning low)}" \
    --model-config "$config" --app-root "$app" --out "$out/$name.jsonl" --blind "$@"
}
n=0
for id in "$@"; do
  case $((n % 3)) in 0) order="old new single";; 1) order="new single old";; 2) order="single old new";; esac
  n=$((n + 1))
  for variant in $order; do
    case $variant in
      old) run old "$old" --mode agent --only "$id";;
      new) run new "$new" --mode agent --strategy auto --only "$id";;
      single) run single "$new" --mode single --only "$id";;
    esac
  done
done
