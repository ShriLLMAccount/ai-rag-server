"""Minimal Docker Engine API client over the UNIX socket (no docker CLI needed).

This module is used ONLY by the sandbox broker process, which is the single
component with access to the Docker socket. The main application never talks
to Docker directly when ``sandbox.backend = "broker"``.
"""

from __future__ import annotations

import json
import struct
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import httpx

from ..aio import wait_for

API = "v1.43"  # Docker 24+; newer daemons accept older API versions


class DockerError(Exception):
    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


class DockerEngine:
    def __init__(self, socket_path: str = "/var/run/docker.sock") -> None:
        self.socket_path = socket_path
        self._client = httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=socket_path),
                                         base_url="http://docker", timeout=httpx.Timeout(30, read=None))

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _req(self, method: str, path: str, **kw: Any) -> httpx.Response:
        try:
            r = await self._client.request(method, f"/{API}{path}", **kw)
        except httpx.HTTPError as exc:
            raise DockerError(f"docker daemon unreachable: {type(exc).__name__}") from exc
        if r.status_code >= 400:
            try:
                msg = r.json().get("message", r.text)
            except (ValueError, json.JSONDecodeError):
                msg = r.text
            raise DockerError(f"docker API {method} {path.split('?')[0]} failed: {msg[:300]}", r.status_code)
        return r

    async def ping(self) -> bool:
        try:
            r = await self._client.get("/_ping", timeout=5)
            return r.status_code == 200
        except httpx.HTTPError:
            return False

    async def image_exists(self, image: str) -> bool:
        try:
            await self._req("GET", f"/images/{quote(image, safe='')}/json")
            return True
        except DockerError as exc:
            if exc.status == 404:
                return False
            raise

    async def cpus(self) -> int:
        """Processors that Docker can give to a container; a request for more is refused by it."""
        return int((await self._req("GET", "/info")).json().get("NCPU") or 0)

    async def create(self, body: dict[str, Any], name: str | None = None) -> str:
        q = f"?name={quote(name)}" if name else ""
        r = await self._req("POST", f"/containers/create{q}", json=body)
        return str(r.json()["Id"])

    async def start(self, cid: str) -> None:
        await self._req("POST", f"/containers/{cid}/start")

    async def wait(self, cid: str) -> int:
        r = await self._req("POST", f"/containers/{cid}/wait", timeout=None)
        return int(r.json().get("StatusCode", -1))

    async def kill(self, cid: str) -> None:
        try:
            await self._req("POST", f"/containers/{cid}/kill")
        except DockerError as exc:
            if exc.status not in (404, 409):
                raise

    async def remove(self, cid: str) -> None:
        try:
            await self._req("DELETE", f"/containers/{cid}?force=true&v=true")
        except DockerError as exc:
            if exc.status != 404:
                raise

    async def inspect(self, cid: str) -> dict[str, Any]:
        r = await self._req("GET", f"/containers/{cid}/json")
        return r.json()

    async def list_labeled(self, label: str) -> list[dict[str, Any]]:
        filters = json.dumps({"label": [label]})
        r = await self._req("GET", f"/containers/json?all=true&filters={quote(filters)}")
        return r.json()

    async def logs(self, cid: str, follow: bool = True) -> AsyncIterator[tuple[int, bytes]]:
        """Yield (stream, data) frames from the multiplexed log stream (no TTY)."""
        url = f"/{API}/containers/{cid}/logs?stdout=1&stderr=1&follow={'1' if follow else '0'}"
        try:
            async with self._client.stream("GET", url, timeout=httpx.Timeout(30, read=None)) as r:
                if r.status_code >= 400:
                    raise DockerError(f"logs failed ({r.status_code})", r.status_code)
                buf = b""
                async for chunk in r.aiter_bytes():
                    buf += chunk
                    while len(buf) >= 8:
                        stream, size = struct.unpack(">BxxxL", buf[:8])
                        if len(buf) < 8 + size:
                            break
                        yield stream, buf[8:8 + size]
                        buf = buf[8 + size:]
        except httpx.HTTPError as exc:
            raise DockerError(f"log stream error: {type(exc).__name__}") from exc


async def collect_with_timeout(gen: AsyncIterator[Any], timeout: float) -> list[Any]:
    out = []

    async def run() -> None:
        async for x in gen:
            out.append(x)

    await wait_for(run(), timeout)
    return out
