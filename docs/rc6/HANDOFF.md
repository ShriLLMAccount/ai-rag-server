# RC6 handoff

Start with [CURRENT_STATE.md](CURRENT_STATE.md) and the last section of [WORK_LOG.md](WORK_LOG.md). General rules and commands: [../../AGENTS.md](../../AGENTS.md).

## Rules for this version

* **Do not read `tests/fixtures/coding_eval_rc6/heldout/` or `repos/h_shared.txt`** while the agent is being improved. `coding_tasks.py check --split heldout --quiet` checks them without showing anything.
* Push only to `claude/practical-einstein-e6w4x2`. No pull request without the owner's word.
* Commits carry no name of an AI model (see AGENTS.md).

## Set up a new container

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]' && (cd tests/e2e && npm ci --ignore-scripts)
```

```bash
dockerd & docker build -t airag-sandbox:latest sandbox/
```

Behind a proxy that replaces TLS certificates the build also needs `--network host --build-arg HTTPS_PROXY=$HTTPS_PROXY --secret id=extra_ca,src=<bundle>`.

Models for the benchmark: `scripts/fetch_oci_model.py`; llama.cpp is built from the source inside the `llama-cpp-python` 0.3.38 package ([../rc3/REAL_INFERENCE_RESULTS.md](../rc3/REAL_INFERENCE_RESULTS.md)).

## Continue the final comparison

It runs since 25 December, 00:00 UTC, on the even held-out tasks with the frozen version `6ab5415`. What was finished is saved from time to time in `results/coding/heldout-running/`.
**Do not open these files before all 51 results exist** (17 tasks, each with RC5, RC6 and the single request); counting lines is fine. In a new container:

```bash
.venv/bin/python scripts/fetch_oci_model.py ai/gpt-oss:20B-MXFP4 --dest ~/models --max-bytes 13000000000 --expect-digest sha256:be37a636aca0fc1aae0d32325f82f6b4d21495f06823b5fbc1898ae0303e9935
```

```bash
llama-server -m ~/models/<file>.gguf --host 127.0.0.1 --port 18082 -c 16384 -np 1 -t 4 --cache-ram 256 --jinja --reasoning-effort low --alias gpt-oss
```

```bash
git worktree add --detach ../old fc962ef && git worktree add --detach ../new 6ab5415
```

```bash
scripts/coding_compare.sh docs/rc6/results/coding/heldout-running ../old ../new h-02 h-04 h-06 h-08 h-10 h-12 h-14 h-16 h-18 h-20 h-22 h-24 h-26 h-28 h-30 h-32 h-34
```

It goes on after the last finished run. When all are there: `.venv/bin/python scripts/coding_eval.py table docs/rc6/results/coding/heldout-running/{old,new,single}.jsonl`, then fill in every place marked "Pending" in `docs/rc6/`.
