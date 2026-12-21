# syntax=docker/dockerfile:1
# ai-rag-server application image (UI/API + worker API). Experimental release candidate.
#
# - Runs as an unprivileged user (uid/gid 1000); no GPU or root privileges required.
# - Contains no credentials and no data. Data lives in the /data volume.
# - Listens on 0.0.0.0 *inside* the container only; compose.yaml publishes the ports on
#   127.0.0.1 of the host. Do not publish them on a public interface.
#
# Build:  docker build -t airag:dev .
# Base image pinned by digest for reproducibility; update deliberately.
ARG PYTHON_IMAGE=python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

FROM ${PYTHON_IMAGE} AS build
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY backend ./backend
# Optional build secret "extra_ca": CA bundle for networks with TLS-intercepting proxies.
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -f /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi \
    && python -m venv /opt/airag \
    && /opt/airag/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/airag/bin/pip install --no-cache-dir .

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
    && mkdir -p /data && chown 1000:1000 /data && chmod 700 /data
COPY --from=build /opt/airag /opt/airag
COPY frontend/static /app/frontend/static
ENV PATH=/opt/airag/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AIRAG_DATA_DIR=/data \
    AIRAG_STATIC_DIR=/app/frontend/static \
    AIRAG_HOST=0.0.0.0 \
    AIRAG_WORKER_HOST=0.0.0.0
USER 1000:1000
WORKDIR /home/airag
VOLUME ["/data"]
EXPOSE 8080 8081
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4).status == 200 else 1)"]
# Run with an init process (compose.yaml sets `init: true`) so child processes are reaped.
ENTRYPOINT ["airag"]
CMD ["serve"]
