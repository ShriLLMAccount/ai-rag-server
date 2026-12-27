# RC6 handoff

Start with [CURRENT_STATE.md](CURRENT_STATE.md) and the last section of [WORK_LOG.md](WORK_LOG.md). General rules and commands: [../../AGENTS.md](../../AGENTS.md).

## Rules for this version

* The held-out tasks (`tests/fixtures/coding_eval_rc6/heldout/`) are known since 26 December and frozen: do not change them, and do not call them unseen any more. Do not read the validation tasks if you want to use them for a measurement.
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

## Repeat or continue a measurement

Both comparisons are finished: `results/coding/heldout-gptoss-*` (version `6ab5415`, even tasks) and `results/coding/heldout2-gptoss-*` (version `8ccd7bd`, odd tasks). The fixed strategies ran on the odd tasks too: `results/coding/strategy-*`. **All 34 held-out tasks are known now.** Whoever changes the agent after this needs new
unseen tasks for a fair comparison; the 14 validation tasks have not been used with a real model yet. In a new container:

```bash
.venv/bin/python scripts/fetch_oci_model.py ai/gpt-oss:20B-MXFP4 --dest ~/models --max-bytes 13000000000 --expect-digest sha256:be37a636aca0fc1aae0d32325f82f6b4d21495f06823b5fbc1898ae0303e9935
```

```bash
llama-server -m ~/models/<file>.gguf --host 127.0.0.1 --port 18082 -c 16384 -np 1 -t 4 --cache-ram 256 --jinja --reasoning-effort low --alias gpt-oss
```

```bash
git worktree add --detach ../old fc962ef && git worktree add --detach ../new 8ccd7bd
```

```bash
scripts/coding_compare.sh OUTDIR ../old ../new h-01 h-03
```

It goes on after the last finished run. The table: `.venv/bin/python scripts/coding_eval.py table OUTDIR/{old,new,single}.jsonl`. One fixed strategy: `scripts/coding_eval.py run … --strategy quick`.
