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

## Continue the second comparison

The first one (even held-out tasks, version `6ab5415`) is finished: `results/coding/heldout-gptoss-*`. The second one measures the corrected version on the 17 **odd** held-out tasks, by the same rules
([How the result is judged](CODING_EVALUATION.md#how-the-result-is-judged)). [CURRENT_STATE.md](CURRENT_STATE.md) names the version. What is finished is saved from time to time in `results/coding/heldout2-running/`.
**Do not open these files before all 51 results exist**; counting lines is fine. In a new container:

```bash
.venv/bin/python scripts/fetch_oci_model.py ai/gpt-oss:20B-MXFP4 --dest ~/models --max-bytes 13000000000 --expect-digest sha256:be37a636aca0fc1aae0d32325f82f6b4d21495f06823b5fbc1898ae0303e9935
```

```bash
llama-server -m ~/models/<file>.gguf --host 127.0.0.1 --port 18082 -c 16384 -np 1 -t 4 --cache-ram 256 --jinja --reasoning-effort low --alias gpt-oss
```

```bash
git worktree add --detach ../old fc962ef && git worktree add --detach ../new <version named in CURRENT_STATE.md>
```

```bash
scripts/coding_compare.sh docs/rc6/results/coding/heldout2-running ../old ../new h-01 h-03 h-05 h-07 h-09 h-11 h-13 h-15 h-17 h-19 h-21 h-23 h-25 h-27 h-29 h-31 h-33
```

It goes on after the last finished run. When all are there: `.venv/bin/python scripts/coding_eval.py table docs/rc6/results/coding/heldout2-running/{old,new,single}.jsonl`, then replace every sentence that says "second comparison … not finished" in `docs/rc6/` and `CHANGELOG.md`.
