"""Run the scenarios: ``airagctl eval app``, or ``python -m airag.evaluation.apptest`` as its own process.

The server starts it as its own process, because the clock is replaced for all of it. Nothing of the installation is read: no configuration, no
database, no credentials. Everything happens in a temporary directory that is deleted afterwards.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import platform
import socket
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any
from unittest import mock

from .. import __version__
from .lab import Lab, fingerprint
from .scenarios import SCENARIOS, Scenario
from .scripted import Clock

FORMAT = "airag-app-evaluation/1"
ONE = 60.0  # seconds for one scenario; more means that it hangs


@contextlib.contextmanager
def no_connections() -> Iterator[list[str]]:
    """Nothing here needs the network. An attempt to use it fails, and makes the scenario fail."""
    tried: list[str] = []

    def refuse(self: socket.socket, address: Any) -> Any:
        tried.append(str(address))
        raise ConnectionRefusedError(f"a scenario tried to connect to {address}")

    with mock.patch.object(socket.socket, "connect", refuse), mock.patch.object(socket.socket, "connect_ex", refuse):
        yield tried


async def one(s: Scenario) -> dict[str, Any]:
    error, t0, clock = "", time.monotonic(), Clock()
    with tempfile.TemporaryDirectory(prefix="airag-eval-") as d, clock, no_connections() as tried:
        lab = Lab(Path(d), clock)
        try:
            async with asyncio.timeout(ONE):
                await lab.open()
                await s.run(lab)
        except Exception as exc:  # a scenario that breaks is a result, and the others go on
            error = f"{type(exc).__name__}: {exc}"[:400]
        finally:
            try:
                await lab.close()
            except Exception as exc:
                error = error or f"on closing: {type(exc).__name__}: {exc}"[:400]
    if tried:
        error = error or f"it tried to connect to {tried[0]}"
    ok = bool(lab.checks) and all(c["ok"] for c in lab.checks) and not error
    return {"id": s.id, "area": s.area, "title": s.title, "outcome": "passed" if ok else "error" if error else "failed", "error": error,
            "checks": json.loads(json.dumps(lab.checks, default=str)), "fingerprint": fingerprint(lab.checks), "ms": round((time.monotonic() - t0) * 1000)}


async def run(only: Iterable[str] = (), say: Callable[[dict[str, Any]], None] = lambda _: None) -> dict[str, Any]:
    chosen = set(only)
    if unknown := chosen - {s.id for s in SCENARIOS}:
        raise ValueError(f"no such scenario: {', '.join(sorted(unknown))}")
    log = logging.getLogger("airag")
    before, results = log.level, []
    log.setLevel(logging.CRITICAL)
    try:
        for s in SCENARIOS:
            if not chosen or s.id in chosen:
                results.append(await one(s))
                say(results[-1])
    finally:
        log.setLevel(before)  # whoever has called this may go on and want to read what happens
    n = {k: sum(r["outcome"] == k for r in results) for k in ("passed", "failed", "error")}
    return {"format": FORMAT, "kind": "app", "what": "Deterministic test of the application. No model was involved.", "version": __version__,
            "python": platform.python_version(), "machine": platform.machine(), "scenarios": results, "counts": n}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("only", nargs="*", help="scenarios to run (default: all)")
    ap.add_argument("--events", action="store_true", help="one JSON object per line and scenario, then the whole report")
    a = ap.parse_args(argv)

    def say(r: dict[str, Any]) -> None:
        print(json.dumps(r) if a.events else f"{'ok   ' if r['outcome'] == 'passed' else r['outcome'].upper():5} {r['id']}: {r['title']}", flush=True)

    report = asyncio.run(run(a.only, say))
    if a.events:
        print(json.dumps({"report": report}), flush=True)
    return 0 if report["counts"]["passed"] == len(report["scenarios"]) else 1


if __name__ == "__main__":
    sys.exit(main())
