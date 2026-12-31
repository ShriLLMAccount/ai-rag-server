"""Application configuration.

Configuration is read from (in increasing precedence):

1. Built-in defaults (safe: loopback binding, execution disabled, no telemetry).
2. An optional TOML file named by ``AIRAG_CONFIG``.
3. ``AIRAG_*`` environment variables.

Secrets are never stored in configuration values directly. Provider API keys
are referenced by environment-variable name or by file path (for Docker
secrets); see :func:`resolve_secret`.
"""

from __future__ import annotations

import dataclasses
import difflib
import ipaddress
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .core.redaction import contains_secret

TRUE_VALUES = {"1", "true", "yes", "on"}
FALSE_VALUES = {"0", "false", "no", "off", ""}
CONNECTIONS = ("normal", "own_network", "this_computer")  # from open to strict; see core/connections.py


class ConfigError(ValueError):
    """Raised when configuration is invalid."""


@dataclass
class SandboxSettings:
    # "disabled" (default), "docker" (talk to the Docker Engine directly; only
    # for the dedicated broker process) or "broker" (app -> broker over HTTP).
    backend: str = "disabled"
    broker_url: str = "http://sandbox-broker:8090"
    broker_token_env: str = "AIRAG_SANDBOX_BROKER_TOKEN"  # noqa: S105 - env var name
    docker_socket: str = "/var/run/docker.sock"
    image: str = "airag-sandbox:latest"
    allowed_images: list[str] = field(default_factory=lambda: ["airag-sandbox:latest"])
    # Host path that corresponds to <data_dir>/workspaces, used for bind mounts
    # when the broker talks to a Docker daemon whose filesystem view differs.
    host_workspace_root: str = ""
    uid: int = 1000  # user of sandboxed code; must be the owner of the workspaces, i.e. the user that runs the application
    runtime: str = ""  # e.g. "runsc" for gVisor when installed
    default_timeout_s: int = 120
    max_timeout_s: int = 1800
    cpus: float = 2.0
    max_cpus: float = 3.0
    memory_mb: int = 2048
    max_memory_mb: int = 6144
    pids_limit: int = 256
    tmpfs_mb: int = 512
    max_output_bytes: int = 1_000_000
    network: str = "none"  # "none" by default; "bridge" must be explicitly enabled
    allow_network: bool = False
    max_concurrent: int = 1
    workspace_quota_mb: int = 2048


@dataclass
class RetrievalSettings:
    chunk_chars: int = 1800
    chunk_overlap_chars: int = 200
    max_file_bytes: int = 5_000_000
    max_pdf_pages: int = 500
    top_k: int = 8
    context_token_budget: int = 3000
    embedder: str = "hash"  # "hash" (simulated, lexical), "openai_compatible", "none"
    embedding_provider: str = ""  # provider id when embedder == openai_compatible
    embedding_model: str = ""
    hash_dim: int = 256
    # Embedding identity (recorded with the index; changing any of these rebuilds the vectors, never mixes them).
    embedding_revision: str = ""      # model revision or file digest you ran; the API cannot tell the application
    embedding_doc_prefix: str = ""    # e.g. "search_document: " for nomic-embed-text
    embedding_query_prefix: str = ""  # e.g. "search_query: "
    embedding_dim: int = 0            # expected dimensions; 0 = learn from the first response and then enforce
    embedding_max_chars: int = 6000   # text longer than this is truncated before it is sent to the embedder
    # Hybrid ranking (explainable weighted fusion). Defaults keep RC2 behaviour.
    keyword_weight: float = 1.0
    vector_weight: float = 1.0
    path_boost: float = 0.0           # extra credit when query words appear in a file path or symbol name
    min_vector_score: float = 0.0     # cosine floor for vector hits (calibrate per embedding model; 0 = off)
    # Upper bound for cached embedding matrices (float32). 100k chunks x 768 dims is ~300 MB.
    vector_cache_mb: int = 512
    hybrid: bool = True
    max_index_concurrency: int = 1
    extra_excludes: list[str] = field(default_factory=list)


@dataclass
class AgentSettings:
    """Defaults for coding agent runs. Every limit can be changed per run (see docs/rc5/APPROVAL_MODEL.md)."""

    enabled: bool = True
    max_concurrent: int = 1            # runs that work at the same time; runs that wait for a person do not count
    max_requests: int = 40
    max_input_tokens: int = 600_000
    max_output_tokens: int = 120_000
    max_minutes: int = 240
    request_timeout_s: int = 1200      # a small model on a CPU needs minutes for one answer
    max_repairs: int = 3
    max_files: int = 20
    max_changed_lines: int = 1500
    max_tool_calls: int = 60
    context_tokens: int = 0            # 0: the context window that the provider reports or has configured
    answer_tokens: int = 4096
    test_timeout_s: int = 300
    test_memory_mb: int = 1024
    max_project_files: int = 20_000    # a larger project is refused instead of being copied partly
    max_project_mb: int = 300
    review_timeout_minutes: int = 30


@dataclass
class Settings:
    data_dir: Path = Path("./data")
    host: str = "127.0.0.1"
    port: int = 8080
    worker_host: str = "127.0.0.1"
    worker_port: int = 8081
    # Serve the worker API on the main listener as well (dev/tests only).
    worker_api_on_main: bool = False
    public_base_url: str = ""
    secure_cookies: bool = False
    cookie_name: str = "airag_session"
    session_ttl_hours: int = 168
    session_idle_hours: int = 24
    trusted_proxies: list[str] = field(default_factory=list)
    allowed_origins: list[str] = field(default_factory=list)
    # Extra Host header names the UI listener answers to (loopback names and the host of public_base_url are
    # always allowed). Blocks DNS-rebinding attacks against a loopback-bound server. "*" disables the check.
    allowed_hosts: list[str] = field(default_factory=list)
    login_max_failures: int = 5
    login_window_s: int = 300
    api_rate_per_minute: int = 600
    max_upload_mb: int = 50
    max_zip_uncompressed_mb: int = 500
    max_zip_files: int = 20000
    max_zip_ratio: int = 200
    max_request_body_mb: int = 60
    # Hard cap on characters stored/streamed for one assistant message (a runaway provider is cut off).
    chat_max_output_chars: int = 1_000_000
    log_level: str = "INFO"
    log_json: bool = True
    log_file: str = ""  # empty: stderr only
    log_retention_days: int = 14
    log_prompts: bool = False
    telemetry: bool = False  # no external telemetry exists; kept explicit
    # "normal", "own_network" (offline mode: nothing outside the own network) or "this_computer". An administrator can choose a
    # stricter value in the interface, never a more open one than this.
    connections: str = "normal"
    providers_file: str = ""
    seed_simulated_provider: bool = True
    worker_token_ttl_hours: int = 12
    worker_heartbeat_timeout_s: int = 90
    worker_lease_s: int = 60
    worker_max_event_bytes: int = 1_000_000
    worker_job_max_output_chars: int = 400_000
    require_https_for_workers: bool = False
    job_queue_timeout_s: int = 120
    git_allowed_hosts: list[str] = field(default_factory=lambda: ["github.com"])
    git_allow_local_remotes: bool = False  # tests only
    git_push_token_env: str = "AIRAG_GITHUB_TOKEN"  # noqa: S105 - env var name
    git_protected_branches: list[str] = field(default_factory=lambda: ["main", "master", "release/*"])
    sandbox: SandboxSettings = field(default_factory=SandboxSettings)
    retrieval: RetrievalSettings = field(default_factory=RetrievalSettings)
    agent: AgentSettings = field(default_factory=AgentSettings)
    # Resource guidance (bytes). Used for warnings, not hard enforcement.
    memory_target_mb: int = 6144

    # ---- derived paths -------------------------------------------------
    @property
    def db_path(self) -> Path:
        return self.data_dir / "airag.db"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def workspaces_dir(self) -> Path:
        return self.data_dir / "workspaces"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def patch_backups_dir(self) -> Path:
        return self.data_dir / "patch-backups"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    def ensure_dirs(self) -> None:
        for p in (
            self.data_dir,
            self.uploads_dir,
            self.workspaces_dir,
            self.backups_dir,
            self.patch_backups_dir,
            self.logs_dir,
            self.tmp_dir,
        ):
            p.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(p, 0o700)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------


def _coerce(value: Any, target_type: Any, name: str) -> Any:
    origin = getattr(target_type, "__origin__", None)
    if target_type is bool or target_type == "bool":
        if isinstance(value, bool):
            return value
        s = str(value).strip().lower()
        if s in TRUE_VALUES:
            return True
        if s in FALSE_VALUES:
            return False
        raise ConfigError(f"{name}: expected boolean, got {value!r}")
    if target_type is int or target_type == "int":
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{name}: expected integer, got {value!r}") from exc
    if target_type is float or target_type == "float":
        try:
            return float(value)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"{name}: expected number, got {value!r}") from exc
    if target_type is Path or target_type == "Path":
        return Path(str(value))
    if origin is list or (isinstance(target_type, str) and target_type.startswith("list")):
        if isinstance(value, list):
            return [str(v) for v in value]
        return [v.strip() for v in str(value).split(",") if v.strip()]
    if target_type is str or target_type == "str":
        return str(value)
    return value


def _apply(obj: Any, values: dict[str, Any], prefix: str) -> None:
    hints = {f.name: f.type for f in dataclasses.fields(obj)}
    for key, value in values.items():
        if key not in hints:
            raise ConfigError(f"unknown configuration key: {prefix}{key}")
        current = getattr(obj, key)
        if dataclasses.is_dataclass(current):
            if not isinstance(value, dict):
                raise ConfigError(f"{prefix}{key}: expected a table")
            _apply(current, value, prefix=f"{prefix}{key}.")
            continue
        setattr(obj, key, _coerce(value, hints[key], f"{prefix}{key}"))


def _env_overrides(obj: Any, env: dict[str, str], prefix: str) -> None:
    for f in dataclasses.fields(obj):
        current = getattr(obj, f.name)
        if dataclasses.is_dataclass(current):
            _env_overrides(current, env, prefix=f"{prefix}{f.name.upper()}__")
            continue
        key = f"{prefix}{f.name.upper()}"
        if key in env:
            setattr(obj, f.name, _coerce(env[key], f.type, key))


def unknown_variables(env: dict[str, str] | None = None) -> list[str]:
    """``AIRAG_*`` variables that no setting reads, with the most similar name: a misspelt setting is ignored silently otherwise."""
    env = dict(os.environ) if env is None else env
    known = {"AIRAG_CONFIG", "AIRAG_STATIC_DIR", "AIRAG_COMMIT", "AIRAG_BROKER_HOST", "AIRAG_BROKER_PORT",
             "AIRAG_HOST_DATA_DIR", "AIRAG_UI_PORT", "AIRAG_SANDBOX_BACKEND", "AIRAG_UID", "AIRAG_GID", "AIRAG_MEM_LIMIT",
             "AIRAG_CPUS", "AIRAG_IMAGE", "AIRAG_BUILD_CA"}  # from AIRAG_HOST_DATA_DIR on: compose.yaml and airagctl

    def walk(obj: Any, prefix: str) -> None:
        for f in dataclasses.fields(obj):
            value = getattr(obj, f.name)
            if dataclasses.is_dataclass(value):
                walk(value, f"{prefix}{f.name.upper()}__")
            else:
                known.add(prefix + f.name.upper())

    walk(Settings(), "AIRAG_")
    out = []
    for name in sorted(env):
        # Names of credentials are chosen by the owner and referred to from the configuration.
        if name.startswith("AIRAG_") and name not in known and not name.endswith(("_KEY", "_TOKEN", "_SECRET", "_PASSWORD")) \
                and not name.startswith(("AIRAG_KEY_", "AIRAG_LIVE_")):
            close = difflib.get_close_matches(name, known, 1)
            out.append(name + (f" (did you mean {close[0]}?)" if close else ""))
    return out


def load_settings(env: dict[str, str] | None = None, config_file: str | None = None) -> Settings:
    """Load settings from defaults, optional TOML file and environment."""
    env = dict(os.environ) if env is None else env
    settings = Settings()
    path = config_file or env.get("AIRAG_CONFIG", "")
    if path:
        p = Path(path)
        if not p.is_file():
            raise ConfigError(f"configuration file not found: {path}")
        try:
            with p.open("rb") as fh:
                data = tomllib.load(fh)
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
            raise ConfigError(f"{path} is not valid TOML: {exc}") from exc
        except OSError as exc:
            raise ConfigError(f"{path} cannot be read: {exc.strerror}") from exc
        _apply(settings, data, prefix="")
    _env_overrides(settings, env, prefix="AIRAG_")
    settings.data_dir = settings.data_dir.expanduser().resolve()
    validate_settings(settings)
    return settings


def validate_settings(s: Settings) -> list[str]:
    """Validate settings. Raises ConfigError on fatal problems; returns warnings."""
    errors: list[str] = []
    warnings: list[str] = []
    if not (1 <= s.port <= 65535):
        errors.append("port must be between 1 and 65535")
    if not (1 <= s.worker_port <= 65535):
        errors.append("worker_port must be between 1 and 65535")
    if s.port == s.worker_port and s.host == s.worker_host:
        errors.append("port and worker_port must differ (worker API is a separate listener)")
    for cidr in s.trusted_proxies:
        try:
            ipaddress.ip_network(cidr, strict=False)
        except ValueError:
            errors.append(f"trusted_proxies: invalid network {cidr!r}")
    for h in s.allowed_hosts:
        # One colon means host:port; IPv6 literals have several.
        if h != "*" and (not h or any(c in h for c in "/@ ") or h.strip("[]").count(":") == 1):
            errors.append(f"allowed_hosts: {h!r} must be a bare host name or IP (no scheme, port or path)")
    if "*" in s.allowed_hosts:
        warnings.append("allowed_hosts contains '*': Host header checking (DNS-rebinding protection) is disabled")
    if s.connections not in CONNECTIONS:
        errors.append(f"connections must be one of {', '.join(CONNECTIONS)}")
    if s.sandbox.backend not in {"disabled", "docker", "broker"}:
        errors.append("sandbox.backend must be one of disabled, docker, broker")
    if s.sandbox.network not in {"none", "bridge"}:
        errors.append("sandbox.network must be 'none' or 'bridge'")
    if s.sandbox.network != "none" and not s.sandbox.allow_network:
        errors.append("sandbox.network != 'none' requires sandbox.allow_network = true")
    if s.sandbox.uid < 1:
        errors.append("sandbox.uid must not be 0: sandboxed code never runs as root")
    if s.sandbox.memory_mb > s.sandbox.max_memory_mb:
        errors.append("sandbox.memory_mb exceeds sandbox.max_memory_mb")
    if s.sandbox.cpus > s.sandbox.max_cpus:
        errors.append("sandbox.cpus exceeds sandbox.max_cpus")
    if s.sandbox.image not in s.sandbox.allowed_images:
        errors.append("sandbox.image must be listed in sandbox.allowed_images")
    if s.retrieval.embedder not in {"hash", "openai_compatible", "none"}:
        errors.append("retrieval.embedder must be hash, openai_compatible or none")
    if s.retrieval.embedder == "openai_compatible" and not s.retrieval.embedding_provider:
        errors.append("retrieval.embedding_provider is required for the openai_compatible embedder")
    r = s.retrieval
    if min(r.keyword_weight, r.vector_weight, r.path_boost) < 0 or not (0.0 <= r.min_vector_score < 1.0):
        errors.append("retrieval weights must be >= 0 and min_vector_score in [0, 1)")
    if len(r.embedding_doc_prefix) > 200 or len(r.embedding_query_prefix) > 200 or len(r.embedding_revision) > 200:
        errors.append("retrieval embedding prefixes and revision are limited to 200 characters")
    if r.embedding_dim < 0 or r.embedding_max_chars < 200:
        errors.append("retrieval.embedding_dim must be >= 0 and embedding_max_chars >= 200")
    if s.retrieval.chunk_overlap_chars >= s.retrieval.chunk_chars:
        errors.append("retrieval.chunk_overlap_chars must be smaller than chunk_chars")
    if s.agent.max_concurrent < 1 or s.agent.max_project_files < 1 or s.agent.max_project_mb < 1:
        errors.append("agent.max_concurrent, max_project_files and max_project_mb must be at least 1")
    from .agent.budget import BudgetError, defaults, validate  # here, because that module reads this one
    try:
        validate(defaults(s.agent), {})
    except BudgetError as exc:
        errors.append(f"agent: {exc}")
    if s.session_idle_hours > s.session_ttl_hours:
        errors.append("session_idle_hours cannot exceed session_ttl_hours")
    if s.max_upload_mb <= 0 or s.max_request_body_mb < s.max_upload_mb:
        errors.append("max_request_body_mb must be >= max_upload_mb > 0")
    if s.host not in {"127.0.0.1", "::1", "localhost"}:
        warnings.append(
            f"host={s.host}: the UI listener is not loopback-only. Ensure a firewall, "
            "reverse proxy and application authentication protect it."
        )
    if s.public_base_url.startswith("https://") and not s.secure_cookies:
        warnings.append("public_base_url uses https but secure_cookies is false")
    if s.log_prompts:
        warnings.append("log_prompts is enabled: confidential prompts will be written to logs")
    if s.chat_max_output_chars < 1000:
        errors.append("chat_max_output_chars must be at least 1000")
    if s.public_base_url and not s.trusted_proxies:
        warnings.append("trusted_proxies is empty: behind a reverse proxy or tunnel every client appears with the"
                        " proxy's address, so login throttling and audit logs cannot tell clients apart."
                        " Set trusted_proxies to the proxy's network (see docs/DEPLOYMENT.md)")
    if errors:
        raise ConfigError("; ".join(errors))
    return warnings


def resolve_secret(ref: str | None, env: dict[str, str] | None = None) -> str | None:
    """Resolve a secret reference.

    Supported forms: ``env:NAME`` (environment variable), ``file:/path``
    (e.g. Docker secrets). Plain values are rejected so that secrets are never
    stored in the database or configuration files.
    """
    if not ref:
        return None
    env = dict(os.environ) if env is None else env
    if ref.startswith("env:"):
        value = env.get(ref[4:])
        return value or None
    if ref.startswith("file:"):
        p = Path(ref[5:])
        try:
            return p.read_text(encoding="utf-8").strip() or None
        except OSError:
            return None
    raise ConfigError("secret references must use 'env:NAME' or 'file:/path' form")


def is_valid_secret_ref(ref: str) -> bool:
    """Is ``ref`` a reference, and not the secret itself? ``env:`` in front of a key would store it for everybody to read."""
    kind, _, name = ref.partition(":")
    if kind == "file":
        return bool(name) and not contains_secret(name)
    return ref == "" or kind == "env" and _VARIABLE.fullmatch(name) is not None and not looks_like_key(name) \
        and not name.upper().startswith("AIRAG_SANDBOX")  # the token of the sandbox is nobody else's


_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")


def looks_like_key(name: str) -> bool:
    """A long run of mixed letters and digits is no name that a person gives to a variable."""
    return contains_secret(name) or any(
        len(w) >= 20 and re.search("[a-z]", w) and re.search("[A-Z]", w) and re.search("[0-9]", w) for w in name.split("_"))
