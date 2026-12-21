#!/usr/bin/env python3
"""Run one AIRAG batch job against a LOCAL inference server and write a result file. Standard library only.

This is the notebook side of the manually carried batch workflow (docs/rc3/BATCH_WORKFLOW.md). It never contacts the
AIRAG server: you carry ``<job>.job.json`` in and ``<job>.result.json`` out yourself, so no credential, enrollment
token or network path from the notebook to your home network is involved.

    python airag_batch.py --job j.job.json --inference-url http://127.0.0.1:8000/v1 --out j.result.json

Safety: the job is validated (format, size, digest of its own input, expiry) before anything runs; output is capped;
nothing from the job is executed; the result carries digests so the importer can detect corruption or a mix-up of
files. The digests are NOT a signature: the importer still treats the text as untrusted model output.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.request
from typing import Any

JOB_FORMAT = "airag-batch-job/1"
RESULT_FORMAT = "airag-batch-result/1"
MAX_JOB_BYTES = 16 * 1024 * 1024
MAX_OUTPUT_CHARS = 200_000


class BatchJobError(Exception):
    pass


def canonical(obj: Any) -> bytes:
    """Must stay byte-identical to ``airag.workers.batch.canonical`` (a test compares them)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def input_digest(messages: list[dict[str, Any]], model: str, params: dict[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(canonical({"messages": messages, "model": model, "params": params})).hexdigest()


def result_digest(job_id: str, in_digest: str, nonce: str, output: dict[str, Any], usage: dict[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(canonical({"job_id": job_id, "input_digest": in_digest, "nonce": nonce,
                                                 "output": output, "usage": usage})).hexdigest()


def load_job(path: str, *, now: float | None = None) -> dict[str, Any]:
    if os.path.getsize(path) > MAX_JOB_BYTES:
        raise BatchJobError("job file is larger than 16 MB")
    with open(path, encoding="utf-8") as fh:
        job = json.load(fh)
    if not isinstance(job, dict) or job.get("format") != JOB_FORMAT:
        raise BatchJobError(f"not an {JOB_FORMAT} file")
    for key in ("job_id", "result_nonce", "input_digest", "expires_at", "model", "input"):
        if key not in job:
            raise BatchJobError(f"job file is missing '{key}'")
    msgs = job["input"].get("messages") if isinstance(job["input"], dict) else None
    if not isinstance(msgs, list) or not msgs:
        raise BatchJobError("job has no messages")
    model = job["model"] if isinstance(job["model"], dict) else {}
    if input_digest(msgs, str(model.get("requested", "")), model.get("params") or {}) != job["input_digest"]:
        raise BatchJobError("the job file does not match its own digest (edited or corrupted); refusing to run it")
    if (now if now is not None else time.time()) >= float(job["expires_at"]):
        raise BatchJobError("this job has expired; export a new one from AIRAG")
    return job


def run_job(job: dict[str, Any], inference_url: str, *, api_key: str = "", model: str | None = None,
            timeout_s: float = 3600.0) -> dict[str, Any]:
    params = dict((job["model"] or {}).get("params") or {})
    body: dict[str, Any] = {"model": model or job["model"].get("requested", ""), "messages": job["input"]["messages"],
                            "stream": True, "stream_options": {"include_usage": True},
                            "max_tokens": min(int(params.get("max_tokens", 1024)), 32768),
                            "temperature": float(params.get("temperature", 0.2))}
    for k in ("top_p", "seed"):
        if params.get(k) is not None:
            body[k] = params[k]
    if params.get("stop"):
        body["stop"] = [str(s)[:64] for s in list(params["stop"])[:8]]
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(inference_url.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers=headers)
    text, finish, usage, finished = "", "stop", {}, False
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        for raw in resp:
            if time.monotonic() - t0 > timeout_s:
                raise BatchJobError("generation exceeded the time limit")
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                finished = True
                break
            try:
                chunk = json.loads(data)
            except ValueError:
                continue
            if chunk.get("usage"):
                usage = {k: int(v) for k, v in chunk["usage"].items()
                         if k in ("prompt_tokens", "completion_tokens", "total_tokens") and isinstance(v, int)}
            for ch in (chunk.get("choices") or [])[:1]:
                text += (ch.get("delta") or {}).get("content") or ""
                if ch.get("finish_reason"):
                    finish, finished = str(ch["finish_reason"]), True
            if len(text) > MAX_OUTPUT_CHARS:
                text, finish = text[:MAX_OUTPUT_CHARS], "length"
                break
    if not finished and not text:
        raise BatchJobError("the inference server returned no answer")
    output = {"text": text, "finish_reason": finish}
    return {"format": RESULT_FORMAT, "job_id": job["job_id"], "input_digest": job["input_digest"],
            "nonce": job["result_nonce"], "completed_at": time.time(), "output": output, "usage": usage,
            "worker": {"software": "airag_batch/1", "served_model": body["model"][:80],
                       "seconds": str(round(time.monotonic() - t0, 1))},
            "result_digest": result_digest(job["job_id"], job["input_digest"], job["result_nonce"], output, usage)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--job", required=True)
    ap.add_argument("--inference-url", default="http://127.0.0.1:8000/v1")
    ap.add_argument("--model", default=None, help="served model name (default: the job's requested model)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeout-s", type=float, default=3600.0)
    args = ap.parse_args(argv)
    try:
        job = load_job(args.job)
        res = run_job(job, args.inference_url, api_key=os.environ.get("AIRAG_INFERENCE_API_KEY", ""),
                      model=args.model, timeout_s=args.timeout_s)
    except (BatchJobError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(res, fh)
    print(f"wrote {args.out}: {len(res['output']['text'])} characters, finish={res['output']['finish_reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
