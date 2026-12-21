"""Execution request specification and validation (shared by app and broker)."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

from ..config import SandboxSettings

_PROJECT = re.compile(r"^p_[0-9a-f]{32}$")
_EXEC = re.compile(r"^x_[0-9a-f]{32}$")
_ENV_KEY = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
_DENY_ENV = {"LD_PRELOAD", "LD_LIBRARY_PATH", "LD_AUDIT", "DOCKER_HOST", "HOME", "USER"}

SANDBOX_UID = 1000


class SpecError(ValueError):
    pass


@dataclass
class RunSpec:
    execution_id: str
    project_id: str
    argv: list[str]
    timeout_s: int
    cpus: float
    memory_mb: int
    pids_limit: int
    tmpfs_mb: int
    network: str = "none"
    env: dict[str, str] = field(default_factory=dict)
    image: str = ""
    max_output_bytes: int = 1_000_000

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def build_spec(s: SandboxSettings, *, execution_id: str, project_id: str, argv: list[str],
               timeout_s: int | None = None, cpus: float | None = None, memory_mb: int | None = None,
               network: bool = False, env: dict[str, str] | None = None) -> RunSpec:
    """Create a spec with limits clamped to the configured maxima."""
    if network and not s.allow_network:
        raise SpecError("network access is disabled for the sandbox (sandbox.allow_network = false)")
    spec = RunSpec(
        execution_id=execution_id,
        project_id=project_id,
        argv=list(argv),
        timeout_s=min(int(timeout_s or s.default_timeout_s), s.max_timeout_s),
        cpus=min(float(cpus or s.cpus), s.max_cpus),
        memory_mb=min(int(memory_mb or s.memory_mb), s.max_memory_mb),
        pids_limit=s.pids_limit,
        tmpfs_mb=s.tmpfs_mb,
        network="bridge" if (network and s.allow_network) else "none",
        env=dict(env or {}),
        image=s.image,
        max_output_bytes=s.max_output_bytes,
    )
    validate_spec(spec, s)
    return spec


def validate_spec(spec: RunSpec, s: SandboxSettings) -> RunSpec:
    if not _EXEC.match(spec.execution_id):
        raise SpecError("invalid execution id")
    if not _PROJECT.match(spec.project_id):
        raise SpecError("invalid project id")
    if not spec.argv or len(spec.argv) > 128:
        raise SpecError("argv must contain 1-128 arguments")
    for a in spec.argv:
        if not isinstance(a, str) or "\x00" in a or len(a) > 8192:
            raise SpecError("invalid argument")
    if spec.image not in s.allowed_images:
        raise SpecError("image is not in the allowed list")
    if not (1 <= spec.timeout_s <= s.max_timeout_s):
        raise SpecError("timeout out of range")
    if not (0.1 <= spec.cpus <= s.max_cpus):
        raise SpecError("cpus out of range")
    if not (64 <= spec.memory_mb <= s.max_memory_mb):
        raise SpecError("memory out of range")
    if not (16 <= spec.pids_limit <= 4096):
        raise SpecError("pids limit out of range")
    if spec.network not in ("none", "bridge"):
        raise SpecError("invalid network mode")
    if spec.network != "none" and not s.allow_network:
        raise SpecError("network access is disabled for the sandbox")
    if len(spec.env) > 32:
        raise SpecError("too many environment variables")
    for k, v in spec.env.items():
        if not _ENV_KEY.match(k) or k in _DENY_ENV or k.startswith(("AIRAG_", "DOCKER_")):
            raise SpecError(f"environment variable {k!r} is not allowed")
        if "\x00" in v or len(v) > 4096:
            raise SpecError("invalid environment value")
    return spec


def container_body(spec: RunSpec, host_workspace: str, *, git_dir_exists: bool, runtime: str = "",
                   uid: int = SANDBOX_UID, fsize_bytes: int = 0) -> dict[str, Any]:
    """Docker Engine ``containers/create`` body enforcing the isolation policy."""
    if uid == 0:
        raise SpecError("refusing to run sandboxed code as root")
    mem = spec.memory_mb * 1024 * 1024
    env = {
        "HOME": "/tmp/home",  # noqa: S108 - path inside the container tmpfs
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PIP_NO_INPUT": "1",
        "CI": "1",
        "TERM": "dumb",
        **spec.env,
    }
    mounts: list[dict[str, Any]] = [
        {"Type": "bind", "Source": host_workspace, "Target": "/workspace", "ReadOnly": False,
         "BindOptions": {"Propagation": "rprivate"}},
    ]
    if git_dir_exists:
        # .git is visible for `git status`/history but cannot be modified (hooks/config injection).
        mounts.append({"Type": "bind", "Source": f"{host_workspace}/.git", "Target": "/workspace/.git",
                       "ReadOnly": True})
    host_config: dict[str, Any] = {
        "Mounts": mounts,
        "NetworkMode": spec.network,
        "Memory": mem,
        "MemorySwap": mem,
        "NanoCpus": int(spec.cpus * 1e9),
        "PidsLimit": spec.pids_limit,
        "ReadonlyRootfs": True,
        "Tmpfs": {"/tmp": f"rw,nosuid,nodev,size={spec.tmpfs_mb}m,mode=1777"},  # noqa: S108 - container path
        "CapDrop": ["ALL"],
        "SecurityOpt": ["no-new-privileges:true"],
        "Privileged": False,
        "IpcMode": "private",
        "Init": True,
        "AutoRemove": False,
        "Ulimits": [
            {"Name": "nofile", "Soft": 1024, "Hard": 1024},
            {"Name": "nproc", "Soft": spec.pids_limit, "Hard": spec.pids_limit},
            {"Name": "core", "Soft": 0, "Hard": 0},
            # No single file can exceed the workspace quota (the project directory is a read-write bind mount
            # that Docker cannot size-limit; the broker also watches the total, see DockerSandbox.run).
            *([{"Name": "fsize", "Soft": fsize_bytes, "Hard": fsize_bytes}] if fsize_bytes > 0 else []),
        ],
        "LogConfig": {"Type": "json-file", "Config": {"max-size": "5m", "max-file": "1"}},
    }
    if runtime:
        host_config["Runtime"] = runtime
    return {
        "Image": spec.image,
        "Cmd": spec.argv,
        "WorkingDir": "/workspace",
        "User": f"{uid}:{uid}",
        "Env": [f"{k}={v}" for k, v in env.items()],
        "Labels": {"airag.execution": spec.execution_id, "airag.project": spec.project_id},
        "NetworkDisabled": spec.network == "none",
        "AttachStdin": False,
        "OpenStdin": False,
        "Tty": False,
        "StopTimeout": 2,
        "HostConfig": host_config,
    }
