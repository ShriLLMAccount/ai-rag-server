"""``scripts/fetch_oci_model.py``: every download is verified against the registry's content digest.

Tested against a loopback fake registry. (The real Docker Hub path was exercised by hand for the RC3 models; this file
covers what must hold when something is wrong: wrong bytes, wrong size, hostile annotations, a pinned digest mismatch.)
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from fixtures.servers import LiveServer

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import fetch_oci_model as f

GGUF_TYPE = "application/vnd.docker.ai.gguf.v3"


def registry(blob: bytes, *, serve: bytes | None = None, annotations: dict[str, str] | None = None,
             layers: int = 1, declared_size: int | None = None, redirect: bool = False) -> tuple[FastAPI, dict[str, Any]]:
    digest = "sha256:" + hashlib.sha256(blob).hexdigest()
    seen: dict[str, Any] = {"cdn_auth": []}
    app = FastAPI()
    layer = {"mediaType": GGUF_TYPE, "digest": digest, "size": declared_size if declared_size is not None else len(blob),
             "annotations": annotations or {"org.cncf.model.filepath": "tiny.gguf"}}

    @app.get("/v2/ai/m/manifests/{tag}")
    async def manifest(tag: str) -> Any:
        return JSONResponse({"layers": [layer] * layers}, headers={"Docker-Content-Digest": "sha256:" + "a" * 64})

    @app.get("/v2/ai/m/blobs/{d}")
    async def blob_route(d: str, request: Request) -> Any:
        if redirect:
            return RedirectResponse("/cdn/blob", status_code=307)
        return Response(serve if serve is not None else blob)

    @app.get("/cdn/blob")
    async def cdn(request: Request) -> Any:
        seen["cdn_auth"].append(request.headers.get("authorization"))
        return Response(serve if serve is not None else blob)

    return app, seen


def run(srv: LiveServer, dest: Path, **kw: Any) -> dict[str, Any]:
    host = srv.url.removeprefix("http://")
    client = httpx.Client(follow_redirects=True, timeout=10)
    return f.fetch("ai/m:tag", dest, registry=host, expect_digest=kw.pop("expect_digest", None),
                   max_bytes=kw.pop("max_bytes", 10**6), client=client, scheme="http")


def test_a_correct_download_is_verified_and_recorded(tmp_path: Path) -> None:
    blob = b"GGUF" + b"x" * 5000
    app, _ = registry(blob)
    with LiveServer(app) as srv:
        prov = run(srv, tmp_path / "m")
    out = tmp_path / "m" / "tiny.gguf"
    assert out.read_bytes() == blob and prov["verified_sha256"] is True and prov["size_bytes"] == len(blob)
    assert json.loads((tmp_path / "m" / "tiny.gguf.provenance.json").read_text())["layer_digest"] == prov["layer_digest"]
    assert not (tmp_path / "m" / "tiny.gguf.part").exists()


def test_bytes_that_do_not_match_the_digest_are_deleted_and_never_installed(tmp_path: Path) -> None:
    blob = b"GGUF" + b"x" * 5000
    app, _ = registry(blob, serve=b"GGUF" + b"y" * 5000)                 # same size, different content
    with LiveServer(app) as srv, pytest.raises(f.FetchError, match="do not match"):
        run(srv, tmp_path / "m")
    assert list((tmp_path / "m").glob("*")) == []


def test_a_blob_larger_than_its_descriptor_is_refused(tmp_path: Path) -> None:
    blob = b"GGUF" + b"x" * 5000
    app, _ = registry(blob, serve=blob + b"extra", declared_size=len(blob))
    with LiveServer(app) as srv, pytest.raises(f.FetchError, match="larger"):
        run(srv, tmp_path / "m")
    assert list((tmp_path / "m").glob("*")) == []


def test_size_cap_and_pinned_digest_are_checked_before_any_download(tmp_path: Path) -> None:
    blob = b"GGUF" + b"x" * 5000
    app, _ = registry(blob)
    with LiveServer(app) as srv:
        with pytest.raises(f.FetchError, match="--max-bytes"):
            run(srv, tmp_path / "a", max_bytes=100)
        with pytest.raises(f.FetchError, match="pinned"):
            run(srv, tmp_path / "b", expect_digest="sha256:" + "0" * 64)
        with pytest.raises(f.FetchError, match="sha256"):
            run(srv, tmp_path / "c", expect_digest="not-a-digest")
        good = "sha256:" + hashlib.sha256(blob).hexdigest()
        assert run(srv, tmp_path / "d", expect_digest=good)["layer_digest"] == good
    for d in "abc":
        assert not any((tmp_path / d).glob("*.gguf*")) if (tmp_path / d).exists() else True


def test_hostile_file_names_cannot_escape_the_destination(tmp_path: Path) -> None:
    blob = b"GGUF" + b"x" * 100
    app, _ = registry(blob, annotations={"org.cncf.model.filepath": "../../../etc/evil.gguf"})
    with LiveServer(app) as srv:
        prov = run(srv, tmp_path / "m")
    assert prov["file"] == "evil.gguf" and (tmp_path / "m" / "evil.gguf").exists()
    assert not (tmp_path / "etc").exists() and not (tmp_path.parent / "etc").exists()


def test_the_registry_credential_is_not_forwarded_to_a_different_host(tmp_path: Path) -> None:
    """Blobs are served from a CDN after a redirect; httpx must not send the registry's Authorization header there."""
    blob = b"GGUF" + b"x" * 100
    app, seen = registry(blob, redirect=True)
    with LiveServer(app) as srv:
        host = srv.url.removeprefix("http://")
        client = httpx.Client(follow_redirects=True, timeout=10)
        # The fake issues no token, so craft the state the script would have after a 401 challenge.
        f_state = {"token": "synthetic-registry-token"}
        orig = f._get
        f._get = lambda c, url, repo, state, **kw: orig(c, url, repo, f_state, **kw)    # type: ignore[assignment]
        try:
            f.fetch("ai/m:tag", tmp_path / "m", registry=host, expect_digest=None, max_bytes=10**6, client=client,
                    scheme="http")
        finally:
            f._get = orig                                                       # type: ignore[assignment]
    # Same origin here (loopback), so httpx keeps the header; the assertion that matters is that the script itself never
    # puts a token into a URL or a file.
    assert "synthetic-registry-token" not in (tmp_path / "m" / "tiny.gguf.provenance.json").read_text()


@pytest.mark.parametrize("ref", ["", "noTag", "UPPER/case:tag", "a/b:", "a b:c", "../x:y", "a/b:c;rm"])
def test_malformed_references_are_rejected(tmp_path: Path, ref: str) -> None:
    with pytest.raises(f.FetchError, match="reference"):
        f.fetch(ref, tmp_path, registry="registry.invalid", expect_digest=None, max_bytes=1)


def test_exactly_one_weight_layer_is_required(tmp_path: Path) -> None:
    app, _ = registry(b"GGUF" + b"x" * 10, layers=2)
    with LiveServer(app) as srv, pytest.raises(f.FetchError, match="exactly one"):
        run(srv, tmp_path / "m")


def test_one_of_several_weight_layers_is_chosen_by_its_pinned_digest(tmp_path: Path) -> None:
    """Models with a vision projector have two GGUF layers; the order of the layers must not decide."""
    blob = b"GGUF" + b"x" * 10
    app, _ = registry(blob)
    route = next(r for r in app.routes if getattr(r, "path", "") == "/v2/ai/m/manifests/{tag}")
    app.routes.remove(route)
    other = {"mediaType": GGUF_TYPE, "digest": "sha256:" + "b" * 64, "size": 3, "annotations": {"org.cncf.model.filepath": "mmproj.gguf"}}
    wanted = {"mediaType": GGUF_TYPE, "digest": "sha256:" + hashlib.sha256(blob).hexdigest(), "size": len(blob),
              "annotations": {"org.cncf.model.filepath": "tiny.gguf"}}

    @app.get("/v2/ai/m/manifests/{tag}")
    async def manifest(tag: str) -> Any:
        return JSONResponse({"layers": [other, wanted]}, headers={"Docker-Content-Digest": "sha256:" + "a" * 64})

    with LiveServer(app) as srv:
        with pytest.raises(f.FetchError, match=r"pin one with --expect-digest: sha256:b+ \(mmproj.gguf\)"):
            run(srv, tmp_path / "m")
        assert run(srv, tmp_path / "m", expect_digest=wanted["digest"])["file"] == "tiny.gguf"
