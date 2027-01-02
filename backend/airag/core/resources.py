"""Lightweight resource measurement using /proc (no psutil dependency)."""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from typing import Any

_START = time.time()


def process_memory() -> dict[str, int]:
    out: dict[str, int] = {}
    try:
        with open("/proc/self/status", encoding="ascii") as fh:
            for line in fh:
                if line.startswith(("VmRSS:", "VmHWM:", "VmSize:")):
                    k, v = line.split(":", 1)
                    out[k.lower() + "_kb"] = int(v.strip().split()[0])
    except OSError:
        pass
    return out


def process_cpu() -> dict[str, float]:
    t = os.times()
    return {"user_s": round(t.user, 3), "system_s": round(t.system, 3), "uptime_s": round(time.time() - _START, 1)}


def system_memory() -> dict[str, int]:
    out: dict[str, int] = {}
    try:
        with open("/proc/meminfo", encoding="ascii") as fh:
            for line in fh:
                k, v = line.split(":", 1)
                if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                    out[k.lower() + "_kb"] = int(v.strip().split()[0])
    except OSError:
        pass
    return out


def _number(*names: str) -> int | None:
    """The first readable number; None for "max", which is no limit."""
    for name in names:
        try:
            with open(name, encoding="ascii") as fh:
                first = fh.read().split()[0]
            return int(first) if first.lstrip("-").isdigit() else None
        except (OSError, IndexError):
            continue
    return None


def here(command: str) -> str:
    """How a person at this machine types an ``airag`` command that ``airagctl`` has under the same name: on the host of a container there is no ``airag``."""
    return f"{'./airagctl' if in_container() else 'airag'} {command}"


def in_container() -> bool:
    return os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")


def limits() -> dict[str, Any]:
    """What this process may use: the limits of its control group (a container has its own), else the whole machine.

    /proc/meminfo and the load average describe the machine even inside a container.
    """
    cg = "/sys/fs/cgroup/"
    memory = _number(cg + "memory.max", cg + "memory/memory.limit_in_bytes")
    machine = system_memory().get("memtotal_kb", 0) * 1024
    if memory is not None and (memory <= 0 or (machine and memory >= machine)):
        memory = None
    cpus: float | None = None
    try:
        with open(cg + "cpu.max", encoding="ascii") as fh:
            quota, period = fh.read().split()
        cpus = None if quota == "max" else int(quota) / int(period)
    except (OSError, ValueError):
        q, period_us = _number(cg + "cpu/cpu.cfs_quota_us"), _number(cg + "cpu/cpu.cfs_period_us")
        cpus = q / period_us if q and period_us and q > 0 else None
    out: dict[str, Any] = {"container": in_container(), "memory_limit_bytes": memory, "cpu_limit": round(cpus, 2) if cpus else None,
                           "machine_memory_bytes": machine or None, "machine_cpus": len(os.sched_getaffinity(0))}
    if memory is not None or out["container"]:
        used = _number(cg + "memory.current", cg + "memory/memory.usage_in_bytes")
        cache = 0
        for name in (cg + "memory.stat", cg + "memory/memory.stat"):
            try:
                with open(name, encoding="ascii") as fh:
                    cache = next((int(ln.split()[1]) for ln in fh if ln.startswith(("inactive_file ", "total_inactive_file "))), 0)
                break
            except OSError:
                continue
        out["memory_used_bytes"] = max(0, used - cache) if used is not None else None  # as `docker stats` counts: without file cache
    return out


def load_average() -> list[float]:
    try:
        return [round(x, 2) for x in os.getloadavg()]
    except OSError:
        return []


def dir_size(path: Path) -> int:
    """Looks at every file: a second or more for hundreds of thousands of them, so answers to a browser use a value that is kept."""
    total = 0
    for root, _dirs, files in os.walk(path, followlinks=False):
        for f in files:
            try:
                st = os.lstat(os.path.join(root, f))
                total += st.st_size
            except OSError:
                continue
    return total


def storage_usage(data_dir: Path) -> dict[str, Any]:
    du = shutil.disk_usage(data_dir)
    out: dict[str, Any] = {"disk_total": du.total, "disk_free": du.free, "disk_used": du.used}
    for name in ("uploads", "workspaces", "backups", "patch-backups", "logs"):
        p = data_dir / name
        out[name.replace("-", "_") + "_bytes"] = dir_size(p) if p.is_dir() else 0
    db = data_dir / "airag.db"
    out["database_bytes"] = sum((db.parent / (db.name + s)).stat().st_size
                                for s in ("", "-wal", "-shm") if (db.parent / (db.name + s)).exists())
    return out
