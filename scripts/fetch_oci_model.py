#!/usr/bin/env python3
"""Fetch a GGUF model that is published as an OCI artifact (e.g. Docker Hub's ``ai/`` namespace) and verify it.

Development/validation helper only: the application never downloads models and this script is not imported by it.
It exists so the real-inference validation in ``docs/rc3`` is reproducible without a Hugging Face account.

What it does, and what it deliberately does not do:

* Talks only to the registry host given on the command line (default ``registry-1.docker.io``) over HTTPS and
  follows blob redirects (registries serve blobs from a CDN); the Authorization header is dropped on a
  cross-host redirect by httpx.
* Resolves ``repository:tag`` to a manifest, selects the single GGUF weight layer (or the one you pin by digest) and
  streams it to ``<dest>/<file>.part``.
* Verifies the SHA-256 and size against the layer descriptor in the manifest (content addressing), and,
  when ``--expect-digest`` is given, against the digest you pinned. A mismatch deletes the download.
* Refuses anything over ``--max-bytes`` (default 4 GiB), never executes anything it downloads, and never
  unpacks archives. The weights are NOT part of the repository (``*.gguf`` is git-ignored).
* Writes ``<file>.provenance.json`` (reference, manifest digest, layer digest, size, licence text digest and
  licence layer text when present) next to the model.

Usage::

    python scripts/fetch_oci_model.py ai/smollm2:1.7b-q4_K_M --dest ~/airag-dev-models \\
        [--expect-digest sha256:...] [--max-bytes N]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import httpx

GGUF_TYPES = ("application/vnd.docker.ai.gguf.v3", "application/vnd.cncf.model.weight.v1.raw")
LICENSE_TYPE = "application/vnd.docker.ai.license"
MANIFEST_ACCEPT = ("application/vnd.oci.image.manifest.v1+json, "
                   "application/vnd.docker.distribution.manifest.v2+json")
REF_RE = re.compile(r"^(?P<repo>[a-z0-9][a-z0-9._/-]{0,127}):(?P<tag>[A-Za-z0-9_][A-Za-z0-9._-]{0,127})$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]")


class FetchError(Exception):
    pass


def _bearer(client: httpx.Client, challenge: str, repo: str) -> str:
    params = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
    realm = params.get("realm", "")
    if not realm.startswith("https://"):
        raise FetchError("registry sent a token realm that is not https")
    r = client.get(realm, params={"service": params.get("service", ""), "scope": f"repository:{repo}:pull"})
    r.raise_for_status()
    token = r.json().get("token") or r.json().get("access_token")
    if not token:
        raise FetchError("registry did not return an anonymous pull token")
    return str(token)


def _get(client: httpx.Client, url: str, repo: str, state: dict[str, str], **kw: Any) -> httpx.Response:
    headers = {**kw.pop("headers", {})}
    if state.get("token"):
        headers["Authorization"] = f"Bearer {state['token']}"
    r = client.get(url, headers=headers, **kw)
    if r.status_code == 401 and "token" not in state:
        state["token"] = _bearer(client, r.headers.get("www-authenticate", ""), repo)
        headers["Authorization"] = f"Bearer {state['token']}"
        r = client.get(url, headers=headers, **kw)
    return r


def fetch(ref: str, dest: Path, *, registry: str, expect_digest: str | None, max_bytes: int,
          client: httpx.Client | None = None, scheme: str = "https") -> dict[str, Any]:
    m = REF_RE.match(ref)
    if not m:
        raise FetchError("reference must look like 'namespace/name:tag'")
    repo, tag = m["repo"], m["tag"]
    if expect_digest and not DIGEST_RE.match(expect_digest):
        raise FetchError("--expect-digest must be 'sha256:<64 hex>'")
    base = f"{scheme}://{registry}/v2/{repo}"
    state: dict[str, str] = {}
    dest.mkdir(parents=True, exist_ok=True)
    with client or httpx.Client(follow_redirects=True, timeout=httpx.Timeout(60, connect=15)) as client:
        r = _get(client, f"{base}/manifests/{tag}", repo, state, headers={"Accept": MANIFEST_ACCEPT})
        if r.status_code != 200:
            raise FetchError(f"manifest request failed: HTTP {r.status_code}")
        manifest = r.json()
        manifest_digest = r.headers.get("docker-content-digest", "")
        layers = manifest.get("layers", [])
        weights = [layer for layer in layers if layer.get("mediaType") in GGUF_TYPES]
        if len(weights) > 1:  # e.g. text weights and a vision projector: only a pinned digest says which one is meant
            named = [layer for layer in weights if layer.get("digest") == expect_digest]
            if not named:
                raise FetchError(f"expected exactly one GGUF weight layer, found {len(weights)}; pin one with --expect-digest: " + ", ".join(
                    f"{layer.get('digest')} ({(layer.get('annotations') or {}).get('org.cncf.model.filepath', '?')})"
                    for layer in weights))
            weights = named
        if len(weights) != 1:
            raise FetchError(f"expected exactly one GGUF weight layer, found {len(weights)}")
        layer = weights[0]
        digest, size = str(layer["digest"]), int(layer["size"])
        if not DIGEST_RE.match(digest):
            raise FetchError("manifest layer digest is not sha256")
        if expect_digest and digest != expect_digest:
            raise FetchError(f"layer digest {digest} does not match the pinned {expect_digest}")
        if size > max_bytes:
            raise FetchError(f"layer is {size} bytes, over --max-bytes {max_bytes}")
        annotations = layer.get("annotations") or {}
        name = SAFE_NAME_RE.sub("_", os.path.basename(str(annotations.get("org.cncf.model.filepath", "")))) \
            or digest.split(":")[1][:16] + ".gguf"
        if not name.lower().endswith(".gguf"):
            name += ".gguf"
        final, part = dest / name, dest / (name + ".part")
        h = hashlib.sha256()
        got = 0
        t0 = time.monotonic()
        with client.stream("GET", f"{base}/blobs/{digest}",
                           headers={"Authorization": f"Bearer {state['token']}"} if state.get("token") else {}) as resp:
            if resp.status_code != 200:
                raise FetchError(f"blob request failed: HTTP {resp.status_code}")
            with part.open("wb") as fh:
                for chunk in resp.iter_bytes(1 << 20):
                    got += len(chunk)
                    if got > size or got > max_bytes:
                        part.unlink(missing_ok=True)
                        raise FetchError("blob is larger than its descriptor says")
                    h.update(chunk)
                    fh.write(chunk)
        if got != size or f"sha256:{h.hexdigest()}" != digest:
            part.unlink(missing_ok=True)
            raise FetchError("downloaded bytes do not match the manifest digest/size; file deleted")
        part.replace(final)
        licence: dict[str, Any] = {}
        for lay in layers:
            if lay.get("mediaType") == LICENSE_TYPE and int(lay.get("size", 0)) <= 64 * 1024:
                lr = _get(client, f"{base}/blobs/{lay['digest']}", repo, state)
                if lr.status_code == 200 and f"sha256:{hashlib.sha256(lr.content).hexdigest()}" == lay["digest"]:
                    licence = {"digest": lay["digest"], "first_line": lr.text.strip().splitlines()[0][:120]
                               if lr.text.strip() else ""}
        prov = {
            "reference": f"{registry}/{repo}:{tag}", "manifest_digest": manifest_digest,
            "layer_digest": digest, "size_bytes": size, "file": name, "licence_layer": licence,
            "verified_sha256": True, "download_seconds": round(time.monotonic() - t0, 1),
            "fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        (dest / (name + ".provenance.json")).write_text(json.dumps(prov, indent=2) + "\n")
        return prov


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("reference", help="repository:tag, e.g. ai/smollm2:1.7b-q4_K_M")
    ap.add_argument("--dest", required=True, type=Path, help="directory for the model (outside the repository)")
    ap.add_argument("--registry", default="registry-1.docker.io")
    ap.add_argument("--expect-digest", help="pin the weight layer digest (sha256:...) and fail on any other")
    ap.add_argument("--max-bytes", type=int, default=4 * 1024**3)
    args = ap.parse_args(argv)
    try:
        prov = fetch(args.reference, args.dest.expanduser(), registry=args.registry,
                     expect_digest=args.expect_digest, max_bytes=args.max_bytes)
    except (FetchError, httpx.HTTPError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(prov, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
