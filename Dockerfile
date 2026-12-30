# syntax=docker/dockerfile:1
# ai-rag-server application image (UI/API + worker API). Experimental release candidate.
#
# - linux/amd64 and linux/arm64: the base image is pinned by the digest of its multi-platform index.
# - Runs as an unprivileged user (uid/gid 1000, or another one: AIRAG_UID in .env); no GPU or root privileges required.
# - Contains no credentials and no data. Data lives in the /data volume.
# - Listens on 0.0.0.0 *inside* the container only; compose.yaml publishes the ports on
#   127.0.0.1 of the host. Do not publish them on a public interface.
# - Python packages have the versions and hashes of requirements.lock, so a rebuild gives the same application.
#
# Build:  docker build -t airag:dev .
# Base image pinned by digest for reproducibility; update deliberately.
ARG PYTHON_IMAGE=python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

FROM ${PYTHON_IMAGE} AS build
WORKDIR /src
# First what changes seldom: a new version of the application does not download the packages again.
COPY requirements.lock deploy/build-tools.lock ./
# Optional build secret "extra_ca": CA bundle for networks with TLS-intercepting proxies.
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -f /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi \
    && export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore \
    && python -m venv --without-pip /opt/airag \
    && pip --python /opt/airag/bin/python install --only-binary :all: --require-hashes -r requirements.lock \
    && pip install --only-binary :all: --require-hashes -r build-tools.lock
COPY pyproject.toml README.md LICENSE ./
COPY backend ./backend
RUN export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore PIP_NO_INDEX=1 \
    && pip wheel --no-deps --no-build-isolation --wheel-dir /dist . \
    && pip --python /opt/airag/bin/python install --no-deps /dist/*.whl

FROM ${PYTHON_IMAGE}
# git is required for the workspace git integration. Override APT_PACKAGES="" only for a build
# environment without Debian mirror access; git features then report "git is not installed".
ARG APT_PACKAGES="git"
RUN if [ -n "${APT_PACKAGES}" ]; then \
        apt-get update \
        && apt-get install -y --no-install-recommends ${APT_PACKAGES} \
        && rm -rf /var/lib/apt/lists/*; \
    fi \
    && groupadd --gid 1000 airag \
    && useradd --uid 1000 --gid 1000 --home-dir /home/airag --create-home --shell /usr/sbin/nologin airag \
    && chmod 755 /home/airag \
    && mkdir -p /data && chown 1000:1000 /data && chmod 700 /data
COPY --from=build /opt/airag /opt/airag
COPY frontend/static /app/frontend/static
# MALLOC_...: by default the C library keeps separate memory pools for the threads, up to eight per processor core, and puts ever
# larger blocks into them. They fill up with gaps, and the application grew by the hour (docs/rc7/STABILITY_TEST_REPORT.md). Two
# pools, and blocks from 128 KiB on their own, which the system gets back at once.
ENV PATH=/opt/airag/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    MALLOC_ARENA_MAX=2 MALLOC_MMAP_THRESHOLD_=131072 \
    PYTHONUNBUFFERED=1 \
    AIRAG_DATA_DIR=/data \
    AIRAG_STATIC_DIR=/app/frontend/static \
    AIRAG_HOST=0.0.0.0 \
    AIRAG_WORKER_HOST=0.0.0.0
# Which source this image was built from; an evaluation records it. Late, so that a new commit does not build everything again.
ARG AIRAG_COMMIT=""
ENV AIRAG_COMMIT=${AIRAG_COMMIT}
# airagctl looks for it: versions without it know fewer commands.
LABEL airag.airagctl=1
USER 1000:1000
WORKDIR /home/airag
VOLUME ["/data"]
EXPOSE 8080 8081
# Without the modules of the application: it runs twice a minute for years, on small machines too.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-I", "-S", "-c", "import socket,sys; s=socket.create_connection(('127.0.0.1',8080),4); s.sendall(b'GET /healthz HTTP/1.0\\r\\nHost: localhost\\r\\n\\r\\n'); sys.exit(0 if b' 200 ' in s.recv(64) else 1)"]
# Run with an init process (compose.yaml sets `init: true`) so child processes are reaped.
ENTRYPOINT ["airag"]
CMD ["serve"]
