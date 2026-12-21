# syntax=docker/dockerfile:1
# Sandbox image for executing project code (tests, builds) in an isolated container.
#
# This image is deliberately small. It runs as an unprivileged user (uid 1000) and the
# application starts it with: no network, read-only root filesystem, all capabilities
# dropped, no-new-privileges, pids/memory/CPU limits and a size-limited /tmp tmpfs.
# Extend it (e.g. add Node.js or a compiler) by building your own image and adding it to
# `sandbox.allowed_images`.
#
# Base image pinned by digest for reproducibility; update deliberately.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

ARG PYTEST_VERSION=8.3.4
# Optional build secret "extra_ca": a CA bundle for networks with TLS-intercepting proxies.
# Example: docker build --secret id=extra_ca,src=/path/to/ca-bundle.crt -t airag-sandbox:latest sandbox/
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -f /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi \
    && python -m pip install --no-cache-dir "pytest==${PYTEST_VERSION}" \
    && groupadd --gid 1000 sandbox \
    && useradd --uid 1000 --gid 1000 --no-create-home --home-dir /tmp/home --shell /usr/sbin/nologin sandbox \
    && rm -rf /root/.cache

USER 1000:1000
WORKDIR /workspace
CMD ["python", "--version"]
