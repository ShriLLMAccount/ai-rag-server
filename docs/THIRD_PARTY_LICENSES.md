# Third-party components and licences

This project is MIT-licensed (see [../LICENSE](../LICENSE)). The tables below list what it depends on.
Versions are those resolved in the development environment on 2026-12-21 (from package metadata); the
version ranges allowed are in `pyproject.toml`. This review is informational, not legal advice.

**Result:** all runtime dependencies use permissive licences (MIT, BSD, Apache-2.0, PSF) except
`certifi` (MPL-2.0, file-level copyleft; used unmodified, which MPL-2.0 permits in an MIT project).
No dependency is vendored into the repository; the frontend contains no third-party code, fonts or assets.

## Python runtime dependencies (installed with the application)

| Package | Version | Licence | Why |
|---|---|---|---|
| fastapi | 0.168.3 | MIT | Web framework |
| starlette | 1.11.2 | BSD-3-Clause | ASGI toolkit (via FastAPI) |
| pydantic / pydantic_core | 2.14.4 / 2.50.5 | MIT | Request validation (via FastAPI) |
| annotated-types, annotated-doc, typing-inspection | 0.8.0, 0.0.7, 0.4.5 | MIT | Via pydantic/FastAPI |
| typing_extensions | 4.16.0 | PSF-2.0 | Via pydantic |
| uvicorn | 0.58.0 | BSD-3-Clause | ASGI server |
| click | 8.5.1 | BSD-3-Clause | Via uvicorn |
| h11 | 0.16.0 | MIT | HTTP/1.1 (via uvicorn/httpcore) |
| httpx / httpcore | 0.29.0 / 1.0.9 | BSD-3-Clause | Outbound HTTP to providers |
| anyio | 4.16.0 | MIT | Async I/O (via Starlette/httpx) |
| idna | 3.22 | BSD-3-Clause | Via httpx |
| certifi | 2026.11.20 | MPL-2.0 | CA bundle (via httpx) |
| python-multipart | 0.0.37 | Apache-2.0 | File uploads |
| pypdf | 7.4.2 | BSD-3-Clause | PDF text extraction |
| numpy | 2.5.5 | BSD-3-Clause (bundled parts: 0BSD, MIT, Zlib, CC0-1.0) | Vector search |
| opentelemetry-api | 1.46.2 | Apache-2.0 | Required by FastAPI. API only; no SDK or exporter is installed and the application configures none, so no telemetry is sent. |

The standard library provides SQLite (public domain), `hashlib.scrypt`, `tomllib`, `tarfile`.

## Development and CI tools (not part of the application)

| Package | Licence |
|---|---|
| pytest 9.2.0, pluggy, iniconfig | MIT |
| pytest-asyncio 1.5.0 | Apache-2.0 |
| ruff 0.17.8 | MIT |
| pip-audit 2.10.1 and its dependencies (CacheControl, cyclonedx-python-lib, license-expression, msgpack, packageurl-python, pip-api, pip-requirements-parser, py-serializable, requests, rich, sortedcontainers, urllib3, …) | Apache-2.0 / MIT / BSD / PSF |
| Playwright 1.63.0 (npm, `tests/e2e`) | Apache-2.0 |
| Chromium (downloaded by Playwright in CI) | BSD-3-Clause and others (Chromium licence) |

## Container images

| Image | Use | Licence notes |
|---|---|---|
| `python:3.12-slim` (digest-pinned) | Base of the application and sandbox images | Python (PSF) on Debian; Debian packages carry their own licences (mostly GPL/LGPL/BSD/MIT). `git` (GPL-2.0) is installed as a separate program, not linked. |
| `python:3.11-slim` (digest-pinned) | CI compatibility job only | As above |

The sandbox image adds `pytest` (MIT). Images are built locally by the user; the project publishes no
images.

## Used for RC3 validation (development tooling; none of this is distributed or required)

| Item | Licence | Notes |
|---|---|---|
| llama.cpp (`llama-server`), built from the source vendored in the `llama-cpp-python` 0.3.38 sdist (SHA-256 checked) | MIT | Built locally, not redistributed. The binary used was `-march=native` (AVX-512); rebuild for other CPUs |
| `llama-cpp-python` sdist (source only; not installed) | MIT | |
| SmolLM2-1.7B-Instruct `Q4_K_M` GGUF (Docker Hub `ai/smollm2:1.7b-q4_K_M`, digest-verified) | Apache-2.0 (licence text read from the sibling tag's OCI licence layer; the 1.7B tag carries none, so confirm on the model card) | Weights not in the repository |
| nomic-embed-text-v1.5 F16 GGUF (Docker Hub `ai/nomic-embed-text-v1.5:137M-F16`, digest-verified) | Apache-2.0 (licence layer in the OCI manifest) | Weights not in the repository; needs task prefixes `search_document: ` / `search_query: ` |

Used for the RC5 measurements in the same way (Docker Hub, digest-verified by `scripts/fetch_oci_model.py`, run by the same llama.cpp build; licences as written in the header of each file):

| Item | Licence | Notes |
|---|---|---|
| Granite 4.1 3B `Q4_K_M` GGUF (`ai/granite4.1:3b-q4_K_M`, layer `sha256:ac08a622126e…`) | Apache-2.0 | 2.1 GB, not in the repository |
| Qwen3.5 4B `Q4_K_M` GGUF (`ai/qwen3.5:4b-q4_K_M`, layer `sha256:00fe7986ff5f…`) | Apache-2.0 | 2.7 GB, not in the repository |
| LFM2.5 8B-A1B `Q4_K_M` GGUF (`ai/lfm2.5:8b-a1b-q4_K_M`, layer `sha256:4923ec14f06b…`) | "lfm1.0", the model's own licence, **not read here**; read it before you use the model, above all in a company | 5.2 GB, not in the repository |

Used for the RC6 measurements: Granite 4.1 3B as above, and

| Item | Licence | Notes |
|---|---|---|
| Qwen3-Coder 30B-A3B Instruct `Q8_0` GGUF (`ai/qwen3-coder:30b-a3b-q8_0`, layer `sha256:4ff1cff60780…`), reduced on the machine to `Q2_K` with `llama-quantize` so that it fits into 16 GB | Apache-2.0 | 32.5 GB downloaded, 11.3 GB used; neither is in the repository. `Q2_K` of a file that was already `Q8_0` loses quality; numbers for it say nothing about the original model |
| gpt-oss 20B `MXFP4` GGUF (`ai/gpt-oss:20B-MXFP4`, layer `sha256:be37a636aca0…`) | Apache-2.0 (licence layer of the OCI manifest, read) | 12.1 GB, not in the repository. `MXFP4` is the form in which the maker publishes the weights |

Model weights are **never** committed (`*.gguf` is git-ignored) and not redistributed. Models named in the notebook
catalogue (Qwen2.5-Coder, Qwen2.5, Qwen3-Coder, DeepSeek-Coder-V2-Lite) carry their own licences: Qwen2.5-Coder 1.5B/7B/14B/32B
and Qwen2.5-32B are listed as Apache-2.0 on their model cards *as remembered by the author (not re-read; the Hub was
unreachable)*; DeepSeek-Coder-V2 has its own licence with use restrictions. Check each card before downloading.

## Installed at run time by the notebook templates (not by this repository)

The worker notebooks, when a person runs them, install inference servers and download model weights:
vLLM (Apache-2.0), llama.cpp (MIT), `huggingface_hub` (Apache-2.0), and model weights whose licences
and use restrictions vary by model and are **not** reviewed here. Check each model's licence card
before downloading it.
