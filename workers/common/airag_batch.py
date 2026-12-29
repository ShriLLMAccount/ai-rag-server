#!/usr/bin/env python3
"""Run one AIRAG batch job against a LOCAL inference server and write a result file. Standard library only.

This is the notebook side of the manually carried batch workflow (docs/rc8/BATCH_WORKFLOW.md). It never contacts the
AIRAG server: you carry ``<job>.job.json`` in and ``<job>.result.json`` out yourself, so no credential, enrollment
token or network path from the notebook to your home network is involved.

    python airag_batch.py --job j.job.json --inference-url http://127.0.0.1:8000/v1 --out j.result.json

Safety: the job is validated (format, size, digest of its own input, expiry) before anything runs; output is capped;
nothing from the job is executed; the result carries digests so the importer can detect corruption or a mix-up of
files. The digests are NOT a signature: the importer still treats the text as untrusted model output.

An answer that broke off, or that could not be read completely, never becomes a result file. What had arrived is kept next
to it as ``….partial.txt``, which cannot be imported.
"""

from __future__ import annotations

import argparse
import contextlib
import glob
import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable
from typing import Any

JOB_FORMAT = "airag-batch-job/1"
RESULT_FORMAT = "airag-batch-result/1"
MAX_JOB_BYTES = 16 * 1024 * 1024
MAX_OUTPUT_CHARS = 200_000


class BatchJobError(Exception):
    pass


class BrokenOff(BatchJobError):
    """The inference server stopped in the middle of its answer."""

    def __init__(self, message: str, text: str = "") -> None:
        super().__init__(message)
        self.text = text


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
    try:
        with open(path, encoding="utf-8") as fh:
            job = json.load(fh)
    except ValueError as exc:   # also what is not UTF-8
        raise BatchJobError("the job file cannot be read; it is damaged or not completely uploaded") from exc
    if not isinstance(job, dict) or job.get("format") != JOB_FORMAT:
        raise BatchJobError(f"not an {JOB_FORMAT} file")
    for key in ("job_id", "result_nonce", "input_digest", "expires_at", "model", "input"):
        if key not in job:
            raise BatchJobError(f"job file is missing '{key}'")
    msgs = job["input"].get("messages") if isinstance(job["input"], dict) else None
    if not isinstance(msgs, list) or not msgs or not all(isinstance(m, dict) for m in msgs):
        raise BatchJobError("job has no messages")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", str(job["job_id"])) or not isinstance(job["expires_at"], int | float):
        raise BatchJobError("the job file is damaged")
    model = job["model"] if isinstance(job["model"], dict) else {}
    if input_digest(msgs, str(model.get("requested", "")), model.get("params") or {}) != job["input_digest"]:
        raise BatchJobError("the job file does not match its own digest (edited or corrupted); refusing to run it")
    if (now if now is not None else time.time()) >= float(job["expires_at"]):
        raise BatchJobError("this job has expired; export a new one from AIRAG")
    return job


def _is_job(path: str) -> bool:
    if re.search(r"\.job[^/]*\.json$", path):
        return True
    try:
        with open(path, "rb") as fh:
            return b'"' + JOB_FORMAT.encode() + b'"' in fh.read(1 << 16)
    except OSError:
        return False


def find_jobs(*folders: str) -> list[str]:
    """Paths of the job files in these folders (``folder/**``: and below), oldest first. A file that a browser or a person has
    renamed is known by what is in it."""
    found = {os.path.realpath(p) for f in folders for p in glob.glob(os.path.join(f, "*.json"), recursive=True) if _is_job(p)}
    return sorted(found, key=os.path.getmtime)


def open_jobs(folders: Iterable[str], results: str, log: Callable[[str], None] = print) -> list[dict[str, Any]]:
    """The jobs that are still to be run. Says of every file why it is one, or not."""
    found = []
    for path in find_jobs(*folders):
        try:
            job = load_job(path)   # refuses an expired, edited or foreign file
        except BatchJobError as exc:
            log(f"NOT USABLE: {os.path.basename(path)} - {exc}")
            continue
        out = os.path.join(results, f"{job['job_id']}.result.json")
        if has_result(out, job):
            log(f"done: {job['job_id']}. To run it again, delete {out}")
            continue
        log(f"job {describe(job)}")
        found.append(job)
    return found


def requested_model(job: dict[str, Any]) -> str:
    return str((job["model"] if isinstance(job["model"], dict) else {}).get("requested") or "")


def output_limit(job: dict[str, Any]) -> int:
    return min(int(job["model"].get("params", {}).get("max_tokens") or 1024), 32768)


def tokens_needed(job: dict[str, Any]) -> int:
    """A cautious guess of the context that the job needs: prompt (about 3 characters per token, but one for each character of
    Chinese, Japanese or Korean) and answer."""
    said = json.dumps(job["input"]["messages"], ensure_ascii=False)
    single = sum(c > "\u2e7f" for c in said)
    return single + (len(said) - single) // 3 + output_limit(job)


def describe(job: dict[str, Any]) -> str:
    """One line for the screen. It does not show what the job says."""
    left = (float(job["expires_at"]) - time.time()) / 3600
    return (f"{job['job_id']}: {len(job['input']['messages'])} messages, about {tokens_needed(job)} tokens with the answer,"
            f" classification {job.get('classification', 'unknown')}, asks for model {requested_model(job) or '(none)'},"
            f" valid for {left:.1f} h")


def _whole(text: str) -> str:
    """Joins the halves of a character that arrived in two pieces; a half without its other one becomes a question mark."""
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def read_answer(lines: Iterable[bytes], *, deadline: float = float("inf")) -> dict[str, Any]:
    """Read the event stream of an OpenAI-compatible server to its end. Raises ``BrokenOff`` if the end never comes and
    ``BatchJobError`` for anything that cannot be read, because a gap in an answer is not visible later."""
    text, finish, usage, ended, thought, model = "", "", {}, False, False, ""
    try:
        for raw in lines:
            if time.monotonic() > deadline:
                raise BrokenOff("generation exceeded the time limit", _whole(text))
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("error:"):
                raise BrokenOff(f"the inference server reported: {line[6:].strip()[:300]}", _whole(text))
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                ended = True
                break
            try:
                chunk = json.loads(data)
                if chunk.get("error"):
                    err = chunk["error"]
                    raise BrokenOff("the inference server reported: "
                                    + str(err.get("message") if isinstance(err, dict) else err)[:300], _whole(text))
                if chunk.get("usage"):
                    usage = {k: int(v) for k, v in chunk["usage"].items()
                             if k in ("prompt_tokens", "completion_tokens", "total_tokens") and isinstance(v, int)}
                model = model or str(chunk.get("model") or "")
                for ch in (chunk.get("choices") or [])[:1]:
                    delta = ch.get("delta") or {}
                    text += delta.get("content") or ""
                    thought = thought or bool(delta.get("reasoning_content") or delta.get("reasoning"))
                    if ch.get("finish_reason"):
                        finish, ended = str(ch["finish_reason"]), True
            except (ValueError, TypeError, AttributeError) as exc:
                raise BrokenOff("the inference server sent something that cannot be read", _whole(text)) from exc
            if len(text) > MAX_OUTPUT_CHARS:
                text, finish, ended = text[:MAX_OUTPUT_CHARS], "length", True
                break
    except (OSError, http.client.HTTPException) as exc:
        raise BrokenOff(f"the connection to the inference server broke off ({type(exc).__name__})", _whole(text)) from exc
    if not ended:
        raise BrokenOff("the inference server broke off in the middle of its answer", _whole(text))
    if not text.strip():
        raise BatchJobError("the model used its whole output limit for thinking; export the job again with a higher limit"
                            if thought and finish == "length" else "the inference server returned no answer")
    return {"text": _whole(text), "finish_reason": finish or "stop", "usage": usage, "model": model}


def run_job(job: dict[str, Any], inference_url: str, *, api_key: str = "", model: str | None = None,
            timeout_s: float = 3600.0, ran: str = "") -> dict[str, Any]:
    """``model`` is the name that the inference server knows; ``ran`` says which model that is, if the name does not. Without it,
    the result names what the server says: one that knows a single model answers whatever name it is asked for."""
    params = dict((job["model"] or {}).get("params") or {})
    body: dict[str, Any] = {"model": model or requested_model(job), "messages": job["input"]["messages"],
                            "stream": True, "stream_options": {"include_usage": True},
                            "max_tokens": output_limit(job), "temperature": float(params.get("temperature", 0.2))}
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
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            got = read_answer(resp, deadline=t0 + timeout_s)
    except urllib.error.HTTPError as exc:
        said = exc.read(4000).decode("utf-8", "replace")
        with contextlib.suppress(ValueError, TypeError, KeyError):
            said = str(json.loads(said)["error"]["message"])
        raise BatchJobError(f"the inference server refused the job (HTTP {exc.code}): {said[:400]}") from exc
    except OSError as exc:
        raise BatchJobError(f"the inference server cannot be reached ({exc})") from exc
    usage = got.pop("usage")
    # Inside "output", so that the digest covers it: the answer and the model that wrote it belong together.
    output = {**got, "model": (ran or got["model"] or body["model"])[:200]}
    return {"format": RESULT_FORMAT, "job_id": job["job_id"], "input_digest": job["input_digest"],
            "nonce": job["result_nonce"], "completed_at": time.time(), "output": output, "usage": usage,
            "worker": {"software": "airag_batch/2", "served_model": body["model"][:80],
                       "seconds": str(round(time.monotonic() - t0, 1))},
            "result_digest": result_digest(job["job_id"], job["input_digest"], job["result_nonce"], output, usage)}


def write_result(path: str, result: dict[str, Any]) -> None:
    """All of it or nothing: a session that ends while it is written leaves no half file under the final name."""
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(result, fh)
    os.replace(path + ".tmp", path)


def has_result(path: str, job: dict[str, Any]) -> bool:
    """Whether ``path`` is a complete result of exactly this job."""
    try:
        with open(path, encoding="utf-8") as fh:
            r = json.load(fh)
        return bool(r["job_id"] == job["job_id"] and r["nonce"] == job["result_nonce"] and r["result_digest"] == result_digest(
            job["job_id"], job["input_digest"], job["result_nonce"], r["output"], r["usage"]))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def run_jobs(paths: list[str], out_dir: str, inference_url: str, *, model: str, ran: str, time_left: Callable[[], float],
             refuses: Callable[[str, int], str] = lambda asks_for, tokens: "", log: Callable[[str], None] = print) -> list[dict[str, Any]]:
    """Run job files one after the other. One that fails does not stop the others, and none is run a second time as long as
    its result file is there."""
    done: list[dict[str, Any]] = []
    for path in paths:
        name, entry = os.path.basename(path), {"file": os.path.basename(path), "state": "failed", "result": ""}
        done.append(entry)
        out = ""
        try:
            job = load_job(path)
            out = os.path.join(out_dir, f"{job['job_id']}.result.json")
            if has_result(out, job):
                entry |= {"state": "already done", "result": out}
                log(f"{name}: already done")
                continue
            if why := refuses(requested_model(job), tokens_needed(job)):
                raise BatchJobError(why)
            left = min(time_left(), 3600.0)
            if left < 60:
                raise BatchJobError("not started: the session is about to reach MAX_SESSION_HOURS")
            t0 = time.monotonic()
            res = run_job(job, inference_url, model=model, ran=ran, timeout_s=left)
            write_result(out, res)
            entry |= {"state": "done", "result": out, "seconds": round(time.monotonic() - t0, 1), "usage": res["usage"],
                      "finish_reason": res["output"]["finish_reason"]}
            log(f"{name}: done in {entry['seconds']} s, {len(res['output']['text'])} characters"
                + (" (cut off at the output limit)" if entry["finish_reason"] == "length" else ""))
        except (BatchJobError, OSError, ValueError, TypeError) as exc:
            entry["error"] = str(exc)
            log(f"{name}: FAILED: {exc}")
            if isinstance(exc, BrokenOff) and exc.text and out:
                with open(out.removesuffix(".result.json") + ".partial.txt", "w", encoding="utf-8") as fh:
                    fh.write(exc.text)
                log("  what had arrived is in the .partial.txt file; it cannot be imported")
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--job", required=True)
    ap.add_argument("--inference-url", default="http://127.0.0.1:8000/v1")
    ap.add_argument("--model", default=None, help="served model name (default: the job's requested model)")
    ap.add_argument("--ran", default="", help="what the served model really is, if its name does not say it")
    ap.add_argument("--out", help="where to write the result (without it, the job is only checked)")
    ap.add_argument("--timeout-s", type=float, default=3600.0)
    args = ap.parse_args(argv)
    try:
        job = load_job(args.job)
        print(describe(job))
        if not args.out:
            return 0
        res = run_job(job, args.inference_url, api_key=os.environ.get("AIRAG_INFERENCE_API_KEY", ""),
                      model=args.model, timeout_s=args.timeout_s, ran=args.ran)
        write_result(args.out, res)
    except (BatchJobError, OSError, ValueError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        if isinstance(exc, BrokenOff) and exc.text and args.out:
            with open(args.out + ".partial.txt", "w", encoding="utf-8") as fh:
                fh.write(exc.text)
        return 1
    print(f"wrote {args.out}: {len(res['output']['text'])} characters, finish={res['output']['finish_reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
