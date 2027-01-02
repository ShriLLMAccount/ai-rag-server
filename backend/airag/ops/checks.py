"""Checks before and during operation, and a report for asking others for help.

:func:`preflight` answers whether the application can run here and what an operator should look after. It changes nothing.
:func:`diagnostics` collects the same facts without names, addresses, texts or credentials.
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import sqlite3
import sys
import time
from collections import Counter
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from .. import __version__
from ..config import ConfigError, Settings, unknown_variables, validate_settings
from ..core import resources
from ..core.redaction import redact
from . import datadir

OK, WARN, FAIL = "ok", "warn", "fail"
MB = 1024 * 1024
DAY = 86400
MIN_MEMORY = 1024 * MB      # below this, indexing a large document ends in an out-of-memory kill
MIN_FREE = 512 * MB
LOW_FREE = 2048 * MB
BACKUP_AGE_DAYS = 7

# SQLite needs working locks and shared memory; a network or FAT file system gives neither reliably.
_BAD_FILE_SYSTEMS = {"nfs", "nfs4", "cifs", "smb3", "smbfs", "9p", "sshfs", "fuse.sshfs", "davfs", "fuse.rclone", "glusterfs", "ceph"}
_NO_PERMISSIONS = {"vfat", "exfat", "msdos", "ntfs", "ntfs3", "fuseblk"}


def command(airagctl: str, airag: str) -> str:
    """How a person runs this here: on the host of a container there is no ``airag``."""
    return f"./airagctl {airagctl}" if resources.in_container() else f"airag {airag}"


def file_system(path: Path) -> str:
    """Type of the file system that holds ``path``; "" if it cannot be told."""
    best, kind = "", ""
    real = str(path.resolve())
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                before, _, after = line.partition(" - ")
                mount = before.split()[4].replace("\\040", " ")
                if (real == mount or real.startswith(mount.rstrip("/") + "/")) and len(mount) >= len(best):
                    best, kind = mount, after.split()[0]
    except (OSError, IndexError):
        return ""
    return kind


def _machine(settings: Settings) -> Iterator[tuple[str, str, str]]:
    v = sys.version_info
    yield "python", OK if v >= (3, 11) else FAIL, f"Python {platform.python_version()} on {platform.machine()}" + (
        "" if v >= (3, 11) else "; 3.11 or newer is needed")
    fts = sqlite3.connect(":memory:")
    try:
        fts.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        yield "sqlite", OK, f"SQLite {sqlite3.sqlite_version} with full-text search"
    except sqlite3.OperationalError:
        yield "sqlite", FAIL, f"SQLite {sqlite3.sqlite_version} has no full-text search (FTS5), which document search needs"
    finally:
        fts.close()
    lim = resources.limits()
    memory = lim["memory_limit_bytes"] or lim["machine_memory_bytes"]
    if memory:
        text = f"{memory // MB} MB of memory" + (" (limit of the container)" if lim["memory_limit_bytes"] else "")
        yield "memory", OK if memory >= MIN_MEMORY else WARN, text + ("" if memory >= MIN_MEMORY else
                                                                      "; at least 1 GB is advised, 2 GB for large documents")
        if settings.retrieval.vector_cache_mb * MB > memory // 3:
            yield "vector cache", WARN, (f"retrieval.vector_cache_mb = {settings.retrieval.vector_cache_mb} is more than a third of the memory;"
                                         f" {max(32, memory // MB // 8)} fits better")
    yield "processors", OK, f"{lim['cpu_limit'] or lim['machine_cpus']} processor(s)" + (" (limit of the container)" if lim["cpu_limit"] else "")
    if shutil.which("git"):
        yield "git", OK, "git is installed"
    else:
        yield "git", WARN, "git is not installed: repositories in workspaces and coding runs that use them are not available"


def _data(settings: Settings, previous_data_bytes: int | None) -> Iterator[tuple[str, str, str]]:
    from .upgrade import UpgradeError, inspect

    data = settings.data_dir
    place = data
    while not place.exists() and place != place.parent:
        place = place.parent
    if not data.exists():
        usable = os.access(place, os.W_OK | os.X_OK)
        yield "data directory", OK if usable else FAIL, f"{data} does not exist yet" + (
            " and will be created" if usable else f", and user {os.geteuid()} cannot create it in {place}")
    else:
        st = data.stat()
        if not os.access(data, os.W_OK | os.X_OK | os.R_OK):
            yield "data directory", FAIL, f"{data} belongs to user {st.st_uid} and user {os.geteuid()}, who runs the application, cannot use it"
        elif reason := datadir.not_writable(data):
            yield "data directory", FAIL, reason
        elif st.st_mode & 0o077:
            yield "data directory", WARN, f"{data} is open to other users of this machine; the server makes it private when it starts (chmod 700)"
        else:
            yield "data directory", OK, f"{data} is private to user {st.st_uid}"
    kind = file_system(place)
    if kind in _BAD_FILE_SYSTEMS:
        yield "file system", FAIL, f"the data is on {kind}, a network file system: SQLite's locks do not work reliably there. Use a local disk"
    elif kind in _NO_PERMISSIONS:
        yield "file system", FAIL, f"the data is on {kind}, which has no permissions and links as they are needed. Use ext4, xfs or btrfs"
    else:
        yield "file system", OK, kind or "unknown"
    free = shutil.disk_usage(place).free
    size = settings.db_path.stat().st_size if settings.db_path.is_file() else 0
    need = max(MIN_FREE, 2 * size)
    yield "free space", FAIL if free < MIN_FREE else WARN if free < max(LOW_FREE, need) else OK, f"{free // MB} MB free" + (
        "" if free >= max(LOW_FREE, need) else "; a backup and an upgrade need about twice the size of the data")
    if not data.exists():
        return
    if (data / datadir.JOURNAL).exists():
        yield "restore", WARN, "a restore was interrupted; the next start finishes it"
    try:
        st2 = inspect(settings)
    except (UpgradeError, OSError) as exc:
        yield "database", FAIL, str(exc)
        return
    state = st2["state"]
    if state == "new" and datadir.has_files(data):
        yield "database", FAIL, "there are uploads or workspaces, but no database: restore a backup, or choose an empty directory"
    elif state == "new":
        yield "database", OK, "none yet; it is created by the first start or the first user"
    elif state == "current":
        yield "database", OK, f"schema {st2['schema']}, up to date, {size // MB} MB"
    elif state == "pending":
        yield "database", WARN, f"schema {st2['schema']} of an older version; the next start makes a backup and upgrades it to {st2['newest']}"
    elif state == "newer":
        yield "database", FAIL, f"schema {st2['schema']} of a newer version; this version knows {st2['newest']}"
    else:
        yield "database", FAIL, f"it cannot be used: {st2.get('error')}"
    aside = [p for p in data.glob(datadir.ASIDE + "*") if p.is_dir()]
    if aside:
        taken = sum(map(resources.dir_size, aside)) if previous_data_bytes is None else previous_data_bytes
        yield "previous data", WARN, (f"{len(aside)} copy(ies) of data from before a restore take {taken // MB} MB;"
                                      f" {command('cleanup --previous-data', 'cleanup --previous-data')} removes them,"
                                      f" {command('undo-restore', 'backup undo-restore')} brings the last one back")


def _care(settings: Settings, now: float) -> Iterator[tuple[str, str, str]]:
    """What time does to an installation."""
    state = datadir.read_state(settings.data_dir)
    started = float((state.get("last_start") or {}).get("at") or 0)
    if started > now + 3600:
        yield "clock", WARN, "the clock is behind the last start of the server. Set it before going on: sign-ins and schedules depend on it"
    if not settings.db_path.is_file():
        return
    from .backup import identity, list_backups
    from .policy import clock_is_behind

    with contextlib.suppress(sqlite3.Error, OSError), contextlib.closing(sqlite3.connect(f"{settings.db_path.resolve().as_uri()}?mode=ro", uri=True)) as conn:
        if clock_is_behind(conn):
            yield "clock", WARN, ("requests are counted on days that are still to come, so the clock is behind, or was ahead for some time. Until those days have passed these"
                                  " requests count as used today, and no limit begins anew")

    backups = [b for b in list_backups(settings.backups_dir) if b["kind"] in ("backup", "imported")]
    last = state.get("last_backup") or {}
    bad = [b["name"] for b in backups if b["condition"] == "damaged"]
    unseen = [b["name"] for b in backups if b["kind"] == "imported" and b["condition"] == "not checked"]  # nobody knows yet what it is
    changed = [b["name"] for b in backups if b["changed_since_check"]]
    usable = [b for b in backups if b["name"] not in (*bad, *unseen, *changed) and (b["check"] or {}).get("includes_workspaces") is not False]
    good = [b["created_at"] for b in usable]
    # One that was written to another place counts too, as long as it is there; what was moved away cannot be known.
    if (p := str(last.get("path") or "")) and Path(p).parent != settings.backups_dir.absolute() and last.get("includes_workspaces") and Path(p).is_file() \
            and last.get("file", identity(Path(p).stat())) == identity(Path(p).stat()):
        good.append(float(last.get("created_at") or 0))
    newest = max(good, default=0.0)
    if bad:
        yield "backup", WARN, f"{len(bad)} backup(s) did not pass the last check: {', '.join(bad[:3])}"
    if changed:
        yield "backup", WARN, (f"{len(changed)} backup(s) changed since they were checked, or other files are in their place: {', '.join(changed[:3])}. What the check found does not hold for"
                               f" them; {command('verify NAME', 'backup verify NAME')}")
    if not newest:
        yield "backup", WARN, "there is no usable backup" if bad or changed else "the only backup(s) have another name and have not been checked" if unseen else "there is no backup yet" if not last else "the backups that were made are not here any more"
    elif now - newest > BACKUP_AGE_DAYS * DAY:
        yield "backup", WARN, f"the last backup is {int((now - newest) / DAY)} days old"
    else:
        yield "backup", OK, f"the last backup is {(now - newest) / 3600:.0f} hours old"
    if usable and usable[0]["created_at"] == newest and usable[0]["condition"] == "not checked":
        yield "backup", WARN, f"the last backup, {usable[0]['name']}, has not been checked by this version, so nobody knows whether it is good; {command('verify NAME', 'backup verify NAME')}"
    if unseen:
        yield "backup", WARN, f"{len(unseen)} file(s) among the backups have another name and have not been checked: {', '.join(unseen[:3])}; {command('verify NAME', 'backup verify NAME')}"
    of = (usable[0]["check"] or {}) if usable and usable[0]["created_at"] == newest else last if newest else {}
    if of.get("missing"):
        yield "backup", WARN, (f"the last backup lacks {of['missing']} upload(s) or workspace(s) that the database knows, because they are missing"
                               f" on the disk. An older backup may have them; {command('verify', 'backup verify')} says what a backup lacks")
    if of.get("damaged"):
        yield "backup", WARN, (f"in the last backup {of['damaged']} file(s) are damaged: they are not what was uploaded, and were like that on the disk already. An older backup may"
                               f" have them undamaged; {command('verify', 'backup verify')} names them")


def _held(settings: Settings) -> Iterator[tuple[str, str, str]]:
    """After a restore that could not learn what has happened since."""
    from .restored import held, waiting

    if not settings.db_path.is_file():
        return
    try:
        why, waits = held(settings.db_path), waiting(settings.db_path)
    except (sqlite3.Error, ValueError, OSError):  # said elsewhere
        return
    if why:
        yield "after a restore", WARN, (f"nothing leaves your own network until you have reconciled it, because {why[0]}."
                                        f" {command('reconcile', 'reconcile')} shows what is known and how to go on")
    if waits:
        yield "after a restore", WARN, (f"{len(waits)} account(s) cannot sign in until somebody at the machine has confirmed their password or set a new one."
                                        f" {command('user confirm', 'user confirm')} shows who they are")


def _configuration(settings: Settings) -> Iterator[tuple[str, str, str]]:
    from .backup import _credentials_used

    loopback = "not loopback-only"
    for w in validate_settings(settings):
        if loopback in w and resources.in_container():
            continue  # inside a container it has to listen on all addresses; compose.yaml publishes it on 127.0.0.1 of the host
        yield "configuration", WARN, w
    for n in unknown_variables():
        yield "configuration", WARN, f"unknown setting {n} is ignored"
    if settings.sandbox.backend == "broker" and len(os.environ.get(settings.sandbox.broker_token_env, "")) < 32:
        yield "sandbox", FAIL, f"the sandbox is on, but {settings.sandbox.broker_token_env} is missing or shorter than 32 characters"
    else:
        yield "sandbox", OK, "off: generated code is never run" if settings.sandbox.backend == "disabled" else f"on ({settings.sandbox.backend})"
    if settings.db_path.is_file():
        from ..config import resolve_secret

        try:
            refs = _credentials_used(settings, settings.db_path)
        except sqlite3.Error:
            return
        missing = []
        for ref in refs:
            try:
                if not resolve_secret(ref):
                    missing.append(ref)
            except ConfigError:
                missing.append(ref)
        for pid, why in sorted(other_providers(settings).items()):
            yield "providers", WARN, f"{pid}: {why}"
        if missing:
            yield "credentials", WARN, "providers refer to credentials that are not set here: " + ", ".join(missing)


def other_providers(settings: Settings) -> dict[str, str]:
    """Providers that an earlier version stored and this one cannot use, or uses in another way."""
    from ..providers.registry import not_as_stored

    try:
        conn = sqlite3.connect(f"{settings.db_path.absolute().as_uri()}?mode=ro", uri=True, timeout=10)
    except sqlite3.Error:
        return {}
    try:
        conn.row_factory = sqlite3.Row
        return not_as_stored(conn)
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def preflight(settings: Settings, *, now: float | None = None, previous_data_bytes: int | None = None) -> list[dict[str, str]]:
    """``[{"name", "status": ok|warn|fail, "message"}]``. "fail" means that the application would not work.
    ``previous_data_bytes``: known already, so that nothing has to be measured."""
    out = []
    for part in (_machine(settings), _data(settings, previous_data_bytes), _configuration(settings), _held(settings), _care(settings, time.time() if now is None else now)):
        out += [{"name": n, "status": s, "message": m} for n, s, m in part]
    return out


# -- a report without private things ---------------------------------------------------------------------------------
_PRIVATE = [
    (re.compile(r"(?i)\b[a-z][a-z0-9+.-]{1,20}://[^\s\"'<>]+"), "<address>"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "<e-mail>"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "<address>"),
    (re.compile(r"(?<![\w<])/(?:[^\s/\"':;,)]+/)*[^\s/\"':;,)]+"), "<path>"),
    (re.compile(r"\b[a-z]{1,3}_[0-9a-f]{16,}\b"), "<id>"),
    (re.compile(r"(?i)\b(?:[a-z0-9-]+\.)+(?:internal|local|lan|home|corp|invalid|com|net|org|io|dev|ai|ts\.net)\b"), "<host>"),
    (re.compile(r"'[^'\n]{1,300}'|\"[^\"\n]{1,300}\""), "<text>"),
]


def _six(m: re.Match[str]) -> str:
    try:
        return "<address>" if ipaddress.ip_address(m[0].rstrip(".")).version == 6 else m[0]
    except ValueError:
        return m[0]  # a time


def without_private_things(text: str, names: Iterable[str] = ()) -> str:
    """For texts that leave the machine. More is removed than would be needed; the kind of the problem stays readable.

    ``names``: what is known to be private here and has no form by which it could be recognised.
    """
    for n in sorted({n for n in names if len(n) > 1}, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(n)}(?!\w)", "<name>", text)
    text = re.sub(r"(?i)(?<![\w.])[0-9a-f:.]*:[0-9a-f:.]*:[0-9a-f:.]*", _six, redact(text)[0])
    for pattern, instead in _PRIVATE:
        text = pattern.sub(instead, text)
    return text


def summarize_log(lines: Iterable[str], keep: int = 30) -> dict[str, Any]:
    """Warnings and errors of the JSON log, without private things and without repetitions."""
    levels: Counter[str] = Counter()
    seen: dict[tuple[str, str, str], dict[str, Any]] = {}
    for line in lines:
        try:
            rec = json.loads(line[line.index("{"):])
            level, logger = str(rec["level"]), str(rec["logger"])
        except (ValueError, KeyError, TypeError):
            levels["other"] += 1
            continue
        levels[level] += 1
        if level not in ("WARNING", "ERROR", "CRITICAL"):
            continue
        if not isinstance(shape := rec.get("shape"), str):
            text = "(the text was left out: the version that wrote it did not mark the names in it)"
        else:
            text = without_private_things(shape)[:300]
        if rec.get("exc"):
            last = str(rec["exc"]).strip().splitlines()[-1]
            kind, number = re.match(r"[\w.]+", last), re.search(r"\[Errno \d+\]", last)
            text += f" | {kind[0] if kind else 'error'}{' ' + number[0] if number else ''}"
        entry = seen.setdefault((level, logger, text), {"level": level, "logger": logger, "message": text, "times": 0})
        entry["times"] += 1
        entry["last"] = rec.get("ts")
    return {"lines_by_level": dict(levels), "problems": sorted(seen.values(), key=lambda e: float(e["last"] or 0))[-keep:]}


def _known_names(settings: Settings) -> set[str]:
    """Names of this installation that may stand in the message of a check."""
    out = {str(settings.data_dir), str(settings.data_dir.resolve()), settings.data_dir.name, str(settings.providers_file or ""), socket.gethostname(),
           settings.public_base_url, settings.host, settings.worker_host, *settings.allowed_hosts, *settings.allowed_origins, *settings.trusted_proxies}
    if settings.db_path.is_file():
        with contextlib.suppress(sqlite3.Error):
            conn = sqlite3.connect(f"{settings.db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=10)
            try:
                for sql in ("SELECT id, display_name FROM providers", "SELECT username, id FROM users", "SELECT name, id FROM projects"):
                    out |= {str(x) for r in conn.execute(sql) for x in r}
            finally:
                conn.close()
    return out


def diagnostics(settings: Settings, log_lines: Iterable[str] = ()) -> dict[str, Any]:
    """Facts for a problem report. No names, texts, addresses, paths or credentials; read it before you pass it on all the same."""
    from .backup import describe_settings, list_backups

    counts: dict[str, Any] = {}
    providers: list[dict[str, Any]] = []
    integrity = "no database"
    if settings.db_path.is_file():
        try:
            conn = sqlite3.connect(f"{settings.db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=10)
            try:
                integrity = str(conn.execute("PRAGMA quick_check(1)").fetchone()[0])
                for table in ("users", "projects", "conversations", "messages", "documents", "chunks", "files", "providers"):
                    counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608 - fixed names
                for table in ("agent_runs", "executions", "workflow_runs", "inference_jobs", "workers", "index_state"):
                    column = "state" if table == "agent_runs" else "status"
                    counts[table] = dict(conn.execute(f"SELECT {column}, COUNT(*) FROM {table} GROUP BY 1").fetchall())  # noqa: S608
                providers = [{"kind": k, "enabled": bool(e), "locality": loc} for k, e, loc in
                             conn.execute("SELECT kind, enabled, locality FROM providers ORDER BY kind")]
            finally:
                conn.close()
        except sqlite3.Error as exc:
            integrity = f"{type(exc).__name__}: {without_private_things(str(exc))}"
    usage = resources.storage_usage(settings.data_dir) if settings.data_dir.is_dir() else {}
    changed = describe_settings(settings)
    known = _known_names(settings)

    def said(c: dict[str, str]) -> str:
        if c["name"] == "credentials":
            return f"{c['message'].count(', ') + 1} credential(s) that providers refer to are not set here"
        return without_private_things(c["message"], known)
    state = datadir.read_state(settings.data_dir)
    keep = ("at", "created_at", "ok", "bytes", "files", "seconds", "verified", "point_in_time", "changed_count", "app_version", "from_schema",
            "to_schema", "applied", "schema")
    out = {
        "made_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "version": __version__,
        "platform": {"python": platform.python_version(), "machine": platform.machine(), "system": platform.system(),
                     "kernel": platform.release(), "sqlite": sqlite3.sqlite_version, "file_system": file_system(settings.data_dir)
                     if settings.data_dir.exists() else ""},
        "limits": resources.limits(),
        "server_running": datadir.server_runs(settings.data_dir) if settings.data_dir.is_dir() else False,
        "checks": [{**c, "message": said(c)} for c in preflight(settings)],
        "database": {"integrity": integrity, "counts": counts},
        "providers": providers,
        "storage": usage,
        "backups": [{k: b[k] for k in ("created_at_utc", "bytes", "kind")} for b in list_backups(settings.backups_dir)[:10]],
        "last": {name: {k: v for k, v in value.items() if k in keep} for name, value in state.items() if isinstance(value, dict)},
        # Values only of numbers and switches: a text may be a name.
        "changed_settings": {k: v if isinstance(v, bool | int | float) else "<set>" for k, v in changed["changed"].items()}
        | dict.fromkeys(changed["set_again"], "<set>"),
        "log": summarize_log(log_lines),
    }
    return out
