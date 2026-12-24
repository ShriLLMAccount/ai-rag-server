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
