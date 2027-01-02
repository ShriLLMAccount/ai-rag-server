"""What the administration page shows about the running installation, and backups that are started there.

Restoring, deleting a backup and upgrading are not offered: they need a stopped server and belong to the shell of the machine.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import __version__
from ..core import resources
from . import backup, checks, datadir
from . import storage as disk

if TYPE_CHECKING:
    from ..core.context import AppContext

log = logging.getLogger("airag.ops")
MEASURE_AGAIN_S = 60.0  # adding up the files of a large installation takes a while
# A backup is not a reason against an upgrade (the upgrade makes one), and these are not about the machine.
_NOT_ABOUT_UPGRADES = {"backup", "after a restore", "configuration", "credentials", "sandbox", "git"}


class Busy(Exception):
    pass


class Operations:
    """One backup or check at a time, in a thread that ends with the process. What a kill leaves is removed at the next start."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self._lock = threading.Lock()
        self.running: dict[str, Any] | None = None
        self.last: dict[str, Any] | None = None
        self._storage: tuple[float, dict[str, Any]] = (0.0, {})
        self._measuring = threading.Lock()

    def start(self, what: str, work: Callable[[], dict[str, Any]], **about: Any) -> dict[str, Any]:
        with self._lock:
            if self.running is not None:
                raise Busy(f"{self.running['what']} is still running")
            self.running = job = {"what": what, "since": time.time(), **about}

        def run() -> None:
            try:
                done = {"ok": True, **work()}
            except (datadir.DataDirError, OSError, sqlite3.Error) as exc:
                log.warning("%s failed: %s", what, exc)
                done = {"ok": False, "error": str(exc)}
            except Exception as exc:
                log.exception("%s failed", what)
                done = {"ok": False, "error": f"unexpected error: {type(exc).__name__}"}
            with self._lock:
                self.last, self.running = {**job, "until": time.time(), **done}, None
                self._storage = (0.0, {})  # it changed

        threading.Thread(target=run, name="airag-operation", daemon=True).start()
        return job

    def present(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        with self._lock:
            return self.running, self.last

    def make_backup(self) -> dict[str, Any]:
        def work() -> dict[str, Any]:
            info = backup.run_backup(self.ctx.settings)
            return {"name": Path(info["path"]).name, "problems": len(info["problems"]), "missing": info["missing"], "damaged": info["damaged"],
                    "state": "degraded" if info["missing"] or info["damaged"] else "healthy"}
        return self.start("backup", work)

    def check_backup(self, name: str) -> dict[str, Any]:
        s = self.ctx.settings
        if name not in {b["name"] for b in backup.list_backups(s.backups_dir)}:
            raise KeyError(name)

        def work() -> dict[str, Any]:
            try:
                info = backup.verify_backup(s.backups_dir / name, scratch=s.tmp_dir)
            except backup.BackupError as exc:
                backup.note_failed_check(s, name, exc)
                raise
            backup.note_check(s, name, True, info=info)
            return {"name": name, "restorable_here": info["restorable_here"], "problems": len(info["problems"]), "state": info["state"], "missing": info["missing"], "damaged": info["damaged"]}
        return self.start("check", work, name=name)

    def storage(self) -> dict[str, Any]:
        """The files are measured every now and then, the free space is always the present one."""
        with self._measuring:  # several open pages wait for one measurement
            at, known = self._storage
            if time.monotonic() - at > MEASURE_AGAIN_S or not known:
                data = self.ctx.settings.data_dir
                known = {**resources.storage_usage(data), "measured_at": time.time(),
                         "previous_data_bytes": sum(resources.dir_size(p) for p in data.glob(datadir.ASIDE + "*") if p.is_dir())}
                self._storage = (time.monotonic(), known)
        du = shutil.disk_usage(self.ctx.settings.data_dir)
        return {**known, "disk_total": du.total, "disk_free": du.free, "disk_used": du.used, "state": disk.state(self.ctx.settings.data_dir),
                # what was done and could not be written down, and patches whose files could not all be put back. The server tries both every few seconds
                "waiting": {"audit_entries": len(self.ctx.db.unaudited), "patches": self.ctx.patches.unfinished()}}


def _waits_for_storage(waiting: dict[str, int]) -> list[dict[str, str]]:
    out = []
    if n := waiting["audit_entries"]:
        out.append({"name": "audit log", "status": checks.WARN, "message": f"{n} entr{'y waits' if n == 1 else 'ies wait'} in memory, because the storage did not take"
                    f" {'it' if n == 1 else 'them'}. Make room and do not end the server before: what waits is lost if it is killed (its log names them)"})
    if n := waiting["patches"]:
        out.append({"name": "patches", "status": checks.WARN, "message": f"{n} interrupted patch{'' if n == 1 else 'es'} could not be brought in order yet; see the page"
                    " Patches of the project. The server tries it again by itself"})
    return out


def _still_that_file(last: dict[str, Any]) -> dict[str, Any]:
    """``unchanged``: ``None`` if an older version has not written down which file it was."""
    try:
        now_ = backup.identity(Path(str(last.get("path"))).stat())
    except OSError:
        return {"there": False, "unchanged": None}
    return {"there": True, "unchanged": now_ == last["file"] if isinstance(last.get("file"), list) else None}


def _backups(ctx: AppContext) -> dict[str, Any]:
    running, last_result = ctx.operations.present()  # first: whoever reads "nothing is running" must also get what the last one wrote
    s, state = ctx.settings, datadir.read_state(ctx.settings.data_dir)
    found = backup.list_backups(s.backups_dir)
    last = state.get("last_backup") or {}
    return {"files": found[:20], "count": len(found), "bytes": sum(b["bytes"] for b in found),
            "last": {k: last.get(k) for k in ("created_at", "seconds", "bytes", "files", "point_in_time", "verified", "missing", "damaged")}
            | _still_that_file(last) if last else None,
            "running": running, "last_result": last_result}


def _waiting(ctx: AppContext) -> dict[str, int]:
    """What does not go on without a person."""
    count = lambda sql: int(ctx.db.scalar(sql) or 0)  # noqa: E731
    return {
        "commands": count("SELECT COUNT(*) FROM executions WHERE status='pending_approval'"),
        "runs": count("SELECT COUNT(*) FROM agent_runs WHERE state LIKE 'AWAITING%'"),
        "stopped_runs": count("SELECT COUNT(*) FROM agent_runs WHERE state IN ('PAUSED','BLOCKED')"),
        "patches": count("SELECT COUNT(*) FROM patches WHERE status='proposed'"),
        "reviews": count("SELECT COUNT(*) FROM workflow_runs WHERE status='paused'"),
        "evaluations": count("SELECT COUNT(*) FROM evaluations WHERE status IN ('paused','waiting')"),
    }


def _going_on(ctx: AppContext) -> dict[str, int]:
    from ..agent.states import ACTIVE

    count = lambda sql: int(ctx.db.scalar(sql) or 0)  # noqa: E731
    return {
        "answers": len(ctx.generations.active()),
        "indexing": count("SELECT COUNT(*) FROM index_state WHERE status='indexing'"),
        "runs": count(f"SELECT COUNT(*) FROM agent_runs WHERE state IN ({','.join(repr(x.value) for x in ACTIVE)})"),  # noqa: S608
        "commands": count("SELECT COUNT(*) FROM executions WHERE status IN ('queued','running')"),
        "reviews": count("SELECT COUNT(*) FROM workflow_runs WHERE status IN ('pending','running')"),
        "evaluations": count("SELECT COUNT(*) FROM evaluations WHERE status IN ('queued','running')"),
        "jobs": count("SELECT COUNT(*) FROM inference_jobs WHERE status IN ('queued','leased')"),
    }


def overview(ctx: AppContext) -> dict[str, Any]:
    """Blocking: call it in a thread. Values that cannot be measured are None, never a guess."""
    s = ctx.settings
    storage = ctx.operations.storage()
    found = checks.preflight(s, previous_data_bytes=storage["previous_data_bytes"]) + _waits_for_storage(storage["waiting"])
    lim, sysmem, cpu = resources.limits(), resources.system_memory(), resources.process_cpu()
    against = [c for c in found if c["name"] not in _NOT_ABOUT_UPGRADES and (c["status"] == checks.FAIL or c["name"] in ("free space", "restore")
                                                                              and c["status"] != checks.OK)]
    versions = [v for v in backup._schema_versions(s.db_path) if v.isdigit()]
    uptime = cpu["uptime_s"]
    return {
        "version": __version__,
        "schema": {"now": max(map(int, versions), default=None), "newest": backup.newest_schema()},
        "started_at": ctx.started_at, "uptime_s": uptime,
        "database_ok": ctx.db.readable(),
        "application": {  # this process, and the container when there is one
            "container": lim["container"], "memory_bytes": resources.process_memory().get("vmrss_kb", 0) * 1024 or None,
            "container_memory_bytes": lim.get("memory_used_bytes"), "memory_limit_bytes": lim["memory_limit_bytes"], "cpu_limit": lim["cpu_limit"],
            "cpu_percent_since_start": round(100 * (cpu["user_s"] + cpu["system_s"]) / uptime, 1) if uptime > 5 else None},
        "machine": {  # read from /proc, which shows the whole machine also inside a container
            "memory_bytes": lim["machine_memory_bytes"], "available_bytes": sysmem["memavailable_kb"] * 1024 if "memavailable_kb" in sysmem else None,
            "cpus": lim["machine_cpus"], "load": resources.load_average()},
        "storage": storage,
        "backups": _backups(ctx),
        "checks": found,
        "waiting": _waiting(ctx), "going_on": _going_on(ctx),
        "upgrade": {"ready": not against, "reasons": [c["message"] for c in against]},
    }
