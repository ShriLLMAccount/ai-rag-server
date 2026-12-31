# Reproducing the review

Use a disposable Linux checkout of this review branch including RC8 history. Verify production paths equal 9b72d872ca64fb5bd80943173f8c0432e879d9ab. No existing service, secrets or user data needed. Use an unprivileged account, private temp storage and free disk above 4 GiB plus optional weights. Do not enable live service variables. From repository root in a new Python 3.12 venv run the commands below. Test extras used pytest 9.2.0, pytest-asyncio 1.5.0, coverage 7.18.1, psutil 7.2.2 and ruff 0.17.8.

```bash
python -m pip install --require-hashes -r requirements.lock
python -m pip install pytest pytest-asyncio coverage psutil ruff
export PYTHONPATH="$PWD/backend"
python -m coverage run --source=backend/airag -m pytest -q -ra
python -m coverage report
R=review/rc10b
python "$R/recovery.py"
python "$R/recovery_drill.py"
python "$R/mutations.py"
python "$R/rag_probes.py"
python "$R/rag_eval.py" --dev
python "$R/rag_eval.py"
python "$R/rag_eval.py" --reverse
for p in ac_providers ac_cost_api ac_agent; do PYTHONPATH=tests/netguard:backend python "$R/$p.py"; done
for n in 100 1000 10000 100 1000; do OPENBLAS_NUM_THREADS=1 python "$R/measure.py" "$n"; done
PYTHONHASHSEED=0 TZ=UTC LC_ALL=C python "$R/replay.py"
PYTHONHASHSEED=41 TZ=Asia/Kolkata LC_ALL=C.UTF-8 python "$R/replay.py"
PYTHONHASHSEED=177 TZ=America/New_York LC_ALL=C.UTF-8 python "$R/replay.py" --reverse
```

Recovery programs print observations. Add --strict to fail on known invariant violations. They intentionally stop only their own disposable children. Some fixtures expect filesystem permission enforcement. The preview probe intentionally logs an exception. Do not run optimized Python. Compare normalized outputs and assertions, excluding machine timing. Run replays in each supported interpreter. Never use --basetemp pointing at existing data.

For full browser tests first run npm ci and npx playwright install chromium --only-shell in tests/e2e. Set NODE_PATH to its absolute node_modules directory. Run `PYTHONPATH=backend:tests python review/rc10b/browser.py` with optional SHOTS pointing to a new private directory. Docker tests require a dedicated disposable daemon, effective resource controls and the image built via `docker build -t airag-sandbox:latest sandbox`. Missing prerequisites change skips. Keep the deployed sandbox disabled. Test with no unrelated containers.

For local inference see docs/rc10b/TEST_RESULTS.md for pinned files and loopback aliases. With embedding server only use `python review/rc10b/rag_eval.py --semantic`. With generation server only use `PYTHONPATH=backend:scripts python review/rc10b/context_probe.py`. Use only your own test processes and stop them afterwards. No model download occurs in these probes.
