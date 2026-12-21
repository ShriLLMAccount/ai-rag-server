"""Hub side of replication: fetch from a station the ossicles the hub does not have yet.

Stations sit behind radio links that come and go, so everything here assumes that the next request may fail. A partly
fetched ossicle stays on disk with the suffix .part and is continued with a Range request.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from marrow.errors import GraftExhausted, GraftRejected
from marrow.settings import HTTP_CONTRACT, GraftSettings

log = logging.getLogger("marrow.graft")

# Worth another attempt. Everything else in the 4xx range is final.
PASSING_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})


@dataclass(frozen=True)
class Reply:
    status: int
    headers: Mapping[str, str]
    body: bytes


Transport = Callable[[str, Mapping[str, str], float], Reply]


def urllib_transport(url: str, headers: Mapping[str, str], timeout: float) -> Reply:
    request = urllib.request.Request(url, headers=dict(headers))  # noqa: S310 - station URLs come from the operator
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310
            return Reply(resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read())
    except urllib.error.HTTPError as exc:
        return Reply(exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read())


@dataclass
class GraftSummary:
    pulled: list[str] = field(default_factory=list)
    retired: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)


class GraftClient:
    """Talks to one station."""

    def __init__(
        self,
        base_url: str,
        dest: Path,
        cfg: GraftSettings | None = None,
        transport: Transport = urllib_transport,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.dest = dest
        self.cfg = cfg or GraftSettings()
        self._transport = transport
        self._sleep = sleep

    # -- requests --------------------------------------------------------------------------------------------------

    def pause_after(self, attempt: int) -> float:
        """Seconds to sleep after failed attempt number `attempt`, counting from 1.

        No jitter: a hub asks its stations one after the other, so there is no herd to spread out.
        """
        return min(self.cfg.backoff_cap_s, self.cfg.backoff_base_s * 2 ** (attempt - 1))

    def _get(self, path: str, extra: Mapping[str, str] | None = None) -> Reply:
        headers = {"X-Marrow-Contract": str(HTTP_CONTRACT), "User-Agent": "marrow-graft", **(extra or {})}
        return self._transport(self.base_url + path, headers, self.cfg.timeout_s)

    def manifest(self) -> dict[str, str]:
        """Ossicle names the station offers, with their digests."""
        reply = self._get("/ossicles")
        if reply.status == 409:
            raise GraftRejected(409, "station speaks another contract, update it or the hub")
        if reply.status != 200:
            raise GraftRejected(reply.status, "no manifest")
        return {item["name"]: item["digest"] for item in json.loads(reply.body)["ossicles"]}

    # -- one ossicle -----------------------------------------------------------------------------------------------

    def pull(self, name: str, digest: str) -> Path | None:
        """Fetch one ossicle, check it and move it into place.

        Returns the final path, or None if the station has retired the ossicle in the meantime (410). Raises
        GraftRejected for an answer that will not change, GraftExhausted when the attempts are used up.
        """
        part = self.dest / f"{name}.part"
        problem = "no attempt made"
        for attempt in range(1, self.cfg.attempts + 1):
            wait: float | None = None
            try:
                have = part.stat().st_size if part.exists() else 0
                reply = self._get(f"/ossicles/{name}", {"Range": f"bytes={have}-"} if have else None)
            except OSError as exc:
                problem = f"{type(exc).__name__}: {exc}"
            else:
                if reply.status == 410:
                    part.unlink(missing_ok=True)
                    return None
                if reply.status in (200, 206):
                    with open(part, "ab" if reply.status == 206 else "wb") as fh:
                        fh.write(reply.body)
                    if self._matches(part, digest):
                        final = self.dest / name
                        os.replace(part, final)
                        return final
                    part.unlink()  # start over, a resumed download may have joined two versions
                    problem = "digest mismatch"
                elif reply.status in PASSING_STATUSES:
                    problem = f"status {reply.status}"
                    wait = self._retry_after(reply)
                else:
                    raise GraftRejected(reply.status, name)
            if attempt < self.cfg.attempts:
                self._sleep(self.pause_after(attempt) if wait is None else wait)
        raise GraftExhausted(name, self.cfg.attempts, problem)

    @staticmethod
    def _retry_after(reply: Reply) -> float | None:
        """A station that is busy compacting says how long it needs. That beats our own guess."""
        try:
            return max(0.0, float(reply.headers["retry-after"]))
        except (KeyError, ValueError):
            return None

    @staticmethod
    def _matches(path: Path, digest: str) -> bool:
        raw = path.read_bytes()
        line_length = int.from_bytes(raw[-4:], "big")
        body = raw[: -4 - line_length]
        return hashlib.blake2b(body, digest_size=20).hexdigest() == digest

    # -- a whole station -------------------------------------------------------------------------------------------

    def pull_all(self) -> GraftSummary:
        """Fetch everything that is missing. One bad ossicle does not stop the others; look at `failed`."""
        summary = GraftSummary()
        wanted = {n: d for n, d in self.manifest().items() if not (self.dest / n).exists()}

        def one(item: tuple[str, str]) -> None:
            name, digest = item
            try:
                path = self.pull(name, digest)
            except (GraftRejected, GraftExhausted) as exc:
                log.warning("%s: %s", name, exc)
                summary.failed[name] = str(exc)
            else:
                (summary.pulled if path else summary.retired).append(name)

        with ThreadPoolExecutor(max_workers=self.cfg.parallel, thread_name_prefix="graft") as pool:
            list(pool.map(one, sorted(wanted.items())))
        return summary
