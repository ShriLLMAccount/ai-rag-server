"""Patch proposals with explicit human approval.

A patch records, for every file it touches, the SHA-256 of the file as it was
when the patch was generated (``base_sha256``; ``None`` for new files) and the
proposed new content. Applying a patch:

1. Re-verifies every base hash. If anything changed since generation, the
   patch is marked ``stale`` and nothing is written.
2. Backs up all affected originals under ``<data>/patch-backups/<patch_id>``.
3. Writes each file atomically; on any failure, already-written files are
   restored from the backup (best-effort atomic multi-file apply).
4. Records an audit entry.

Model-generated content is never applied without an explicit approval call.
"""

from __future__ import annotations

import difflib
import json
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from ..core.audit import audit
from ..db import Database, dumps, loads, new_id, now
from . import safefs
from .safefs import PathError
from .service import MAX_EDIT_BYTES, WorkspaceError, WorkspaceService, sha256

MAX_PATCH_FILES = 200


class PatchError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def unified_diff(path: str, old: str | None, new: str | None) -> str:
    a = (old or "").splitlines(keepends=True)
    b = (new or "").splitlines(keepends=True)
    if a and not a[-1].endswith("\n"):
        a[-1] += "\n\\ No newline at end of file\n"
    if b and not b[-1].endswith("\n"):
        b[-1] += "\n\\ No newline at end of file\n"
    fa = "/dev/null" if old is None else f"a/{path}"
    fb = "/dev/null" if new is None else f"b/{path}"
    return "".join(difflib.unified_diff(a, b, fa, fb, n=3))


# ---------------------------------------------------------------------------
# Unified diff parsing / application (strict context matching)
# ---------------------------------------------------------------------------
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_unified_diff(text: str) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    hunk: dict[str, Any] | None = None
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            old = ln[4:].split("\t")[0].strip()
            new = lines[i + 1][4:].split("\t")[0].strip()
            cur = {"old": None if old == "/dev/null" else re.sub(r"^a/", "", old),
                   "new": None if new == "/dev/null" else re.sub(r"^b/", "", new), "hunks": []}
            files.append(cur)
            hunk = None
            i += 2
            continue
        m = _HUNK.match(ln)
        if m and cur is not None:
            hunk = {"old_start": int(m.group(1)), "lines": []}
            cur["hunks"].append(hunk)
        elif hunk is not None and ln[:1] in (" ", "+", "-"):
            hunk["lines"].append(ln)
        elif hunk is not None and ln == "":
            hunk["lines"].append(" ")
        elif ln.startswith("\\ No newline"):
            if hunk is not None and hunk["lines"]:
                hunk["lines"][-1] = hunk["lines"][-1] + "\\NONL"
        i += 1
    return files


def apply_hunks(original: str, hunks: list[dict[str, Any]]) -> str:
    src = original.split("\n")
    trailing_nl = original.endswith("\n")
    if trailing_nl:
        src = src[:-1]
    out: list[str] = []
    pos = 0
    no_nl_end = False
    for h in hunks:
        old_block = [ln[1:].replace("\\NONL", "") for ln in h["lines"] if ln[:1] in (" ", "-")]
        new_block = [ln[1:].replace("\\NONL", "") for ln in h["lines"] if ln[:1] in (" ", "+")]
        if any(ln.endswith("\\NONL") and ln[:1] in (" ", "+") for ln in h["lines"]):
            no_nl_end = True
        start = max(0, h["old_start"] - 1) if old_block else h["old_start"]
        # Find the block at the declared position, else search nearby (fuzz on offset only).
        found = -1
        for delta in range(0, 200):
            for cand in (start + delta, start - delta):
                if pos <= cand <= len(src) - len(old_block) and src[cand:cand + len(old_block)] == old_block:
                    found = cand
                    break
            if found >= 0:
                break
        if found < 0:
            raise PatchError("diff does not apply: context mismatch", 409)
        out += src[pos:found]
        out += new_block
        pos = found + len(old_block)
    out += src[pos:]
    text = "\n".join(out)
    if (trailing_nl or out) and not no_nl_end:
        text += "\n"
    return text


# ---------------------------------------------------------------------------
# Extract proposed edits from model output
# ---------------------------------------------------------------------------
_DIFF_FENCE = re.compile(r"```(?:diff|patch)\s*\n(.*?)```", re.S)

CODE_MODE_INSTRUCTIONS = (
    "When proposing code changes, output each changed file in full using exactly this format:\n"
    "<<<FILE relative/path/to/file.ext\n<entire new file content>\nFILE>>>\n"
    "To delete a file use <<<DELETE relative/path>>>. Alternatively provide a unified diff in a ```diff block. "
    "Changes are only proposals: the user reviews a diff and must approve before anything is written. "
    "Never propose changes to files outside the project, to .git internals or to credentials."
)


def _file_blocks(text: str) -> Iterator[tuple[str, str]]:
    """Yield (path, content) for ``<<<FILE path\\n...\\nFILE>>>`` blocks in one linear pass.

    Model output is untrusted: a regex with a lazy ``(.*?)`` rescans the whole remainder for every unterminated
    opener (quadratic; 128 KB took 13 s with the GIL held). Here a missing terminator ends the scan, because no
    later opener can have one either, and a malformed header only skips ahead.
    """
    n = len(text)
    pos = 0
    while True:
        i = text.find("<<<FILE", pos)
        if i < 0:
            return
        j = i + 7
        k = j
        while k < n and text[k].isspace():
            k += 1
        if k == j or k >= n:
            pos = i + 1
            continue
        nl = text.find("\n", k)
        if nl < 0:
            return  # no header can be completed any more
        gt = text.find(">", k, nl)
        if gt >= 0:
            pos = gt + 1  # openers before the '>' on this line would fail the same way
            continue
        name = text[k:nl].strip()
        end = text.find("\nFILE>>>", nl + 1)
        if end < 0:
            return  # unterminated: neither this nor any later block can be closed
        if name:
            yield name, text[nl + 1:end]
        pos = end + 8


def _delete_blocks(text: str) -> Iterator[str]:
    """Yield paths of ``<<<DELETE path>>>`` markers in one linear pass."""
    n = len(text)
    pos = 0
    while True:
        i = text.find("<<<DELETE", pos)
        if i < 0:
            return
        j = i + 9
        k = j
        while k < n and text[k].isspace():
            k += 1
        if k == j or k >= n:
            pos = i + 1
            continue
        m = k
        while m < n and text[m] not in "\n>":
            m += 1
        if m >= n:
            return
        if text[m] == "\n":
            pos = m + 1
            continue
        if text.startswith(">>>", m) and text[k:m].strip():
            yield text[k:m].strip()
            pos = m + 3
        else:
            pos = m + 1


def extract_edits(text: str) -> tuple[dict[str, str | None], list[dict[str, Any]]]:
    """Return (full-file edits {path: content|None for delete}, parsed diffs)."""
    edits: dict[str, str | None] = {}
    for path, body in _file_blocks(text):
        edits[path] = body + "\n"
    for path in _delete_blocks(text):
        edits[path] = None
    diffs: list[dict[str, Any]] = []
    for m in _DIFF_FENCE.finditer(text):
        diffs += parse_unified_diff(m.group(1))
    return edits, diffs


class PatchService:
    def __init__(self, db: Database, ws: WorkspaceService, backups_dir: Path) -> None:
        self.db = db
        self.ws = ws
        self.backups_dir = backups_dir

    # -- creation ----------------------------------------------------------------------------
    def _current_text(self, project_id: str, rel: str) -> tuple[str | None, str | None]:
        try:
            data = self.ws.read_bytes(project_id, rel, MAX_EDIT_BYTES)
        except WorkspaceError as exc:
            if exc.status == 404:
                return None, None
            raise PatchError(exc.message, exc.status) from exc
        if b"\x00" in data[:8192]:
            raise PatchError(f"{rel} is binary and cannot be patched", 400)
        return data.decode("utf-8", errors="strict"), sha256(data)

    def propose(self, project_id: str, edits: dict[str, str | None], *, title: str, description: str = "",
                origin: str = "user", created_by: str = "", conversation_id: str | None = None,
                diffs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        files: list[dict[str, Any]] = []
        diff_parts: list[str] = []
        all_edits = dict(edits)
        for d in diffs or []:
            path = d["new"] or d["old"]
            if path is None:
                continue
            if d["new"] is None:
                all_edits[path] = None
                continue
            try:
                src = safefs.normalize_rel(d["old"]) if d["old"] else None
            except PathError as exc:
                raise PatchError(f"invalid path {d['old']!r}: {exc}") from exc
            cur, _ = self._current_text(project_id, src) if src else (None, None)
            all_edits[path] = apply_hunks(cur or "", d["hunks"])
        if not all_edits:
            raise PatchError("no file changes found")
        if len(all_edits) > MAX_PATCH_FILES:
            raise PatchError("too many files in one patch")
        for raw_path, new in all_edits.items():
            try:
                rel = safefs.normalize_rel(raw_path)
            except PathError as exc:
                raise PatchError(f"invalid path {raw_path!r}: {exc}") from exc
            if new is not None and len(new.encode()) > MAX_EDIT_BYTES:
                raise PatchError(f"{rel} is too large")
            old, base = self._current_text(project_id, rel)
            if old is None and new is None:
                continue
            if old == new:
                continue
            op = "create" if old is None else ("delete" if new is None else "modify")
            files.append({"path": rel, "op": op, "base_sha256": base, "new_content": new})
            diff_parts.append(unified_diff(rel, old, new))
        if not files:
            raise PatchError("proposed changes are identical to the current files")
        pid = new_id("pt_")
        self.db.execute(
            "INSERT INTO patches(id, project_id, conversation_id, title, description, status, files_json, diff_text,"
            " origin, created_by, created_at) VALUES (?,?,?,?,?,'proposed',?,?,?,?,?)",
            (pid, project_id, conversation_id, title[:200] or "Proposed change", description[:5000], dumps(files),
             "".join(diff_parts), origin, created_by, now()),
        )
        audit(self.db, created_by or origin, "patch_proposed", "patch", pid, project_id=project_id, origin=origin,
              files=[f["path"] for f in files])
        return self.get(project_id, pid)

    def get(self, project_id: str, patch_id: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM patches WHERE id = ? AND project_id = ?", (patch_id, project_id))
        if r is None:
            raise PatchError("patch not found", 404)
        d = dict(r)
        files = loads(d.pop("files_json"), [])
        d["files"] = [{k: v for k, v in f.items() if k != "new_content"} for f in files]
        return d

    def list(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT id, title, status, origin, created_at, decided_at, applied_at, error,"
                             " files_json FROM patches WHERE project_id = ? ORDER BY created_at DESC LIMIT 200",
                             (project_id,))
        out = []
        for r in rows:
            d = dict(r)
            d["files"] = [{"path": f["path"], "op": f["op"]} for f in loads(d.pop("files_json"), [])]
            out.append(d)
        return out

    # -- decisions ---------------------------------------------------------------------------
    def check_stale(self, project_id: str, patch_id: str) -> list[str]:
        r = self.db.one("SELECT files_json FROM patches WHERE id = ? AND project_id = ?", (patch_id, project_id))
        if r is None:
            raise PatchError("patch not found", 404)
        changed = []
        for f in loads(r["files_json"], []):
            if self.ws.current_hash(project_id, f["path"]) != f["base_sha256"]:
                changed.append(f["path"])
        return changed

    def reject(self, project_id: str, patch_id: str, user_id: str) -> dict[str, Any]:
        with self.db.tx() as c:
            cur = c.execute("UPDATE patches SET status='rejected', decided_at=?, decided_by=? WHERE id=? AND"
                            " project_id=? AND status='proposed'", (now(), user_id, patch_id, project_id))
            if cur.rowcount != 1:
                raise PatchError("patch is not awaiting a decision", 409)
        audit(self.db, user_id, "patch_rejected", "patch", patch_id, project_id=project_id)
        return self.get(project_id, patch_id)

    def apply(self, project_id: str, patch_id: str, user_id: str) -> dict[str, Any]:
        # Claim the patch atomically so concurrent approvals cannot double-apply.
        with self.db.tx() as c:
            r = c.execute("SELECT * FROM patches WHERE id=? AND project_id=?", (patch_id, project_id)).fetchone()
            if r is None:
                raise PatchError("patch not found", 404)
            if r["status"] != "proposed":
                raise PatchError(f"patch is {r['status']}, not proposed", 409)
            c.execute("UPDATE patches SET status='applying', decided_at=?, decided_by=? WHERE id=?",
                      (now(), user_id, patch_id))
        files = loads(r["files_json"], [])
        stale = [f["path"] for f in files if self.ws.current_hash(project_id, f["path"]) != f["base_sha256"]]
        if stale:
            self.db.execute("UPDATE patches SET status='stale', error=? WHERE id=?",
                            (f"files changed since the patch was generated: {', '.join(stale)[:500]}", patch_id))
            audit(self.db, user_id, "patch_stale", "patch", patch_id, files=stale)
            raise PatchError("patch is stale: files changed since it was generated", 409)
        root = self.ws.ensure(project_id)
        bdir = self.backups_dir / patch_id
        try:
            if bdir.exists():
                shutil.rmtree(bdir)
            bdir.mkdir(parents=True)
            manifest = []
            drifted: list[str] = []
            for i, f in enumerate(files):
                if f["op"] != "create":
                    data = self.ws.read_bytes(project_id, f["path"], MAX_EDIT_BYTES * 4)
                    if sha256(data) != f["base_sha256"]:
                        drifted.append(f["path"])  # edited after the staleness check: never overwrite it
                    (bdir / f"{i}.orig").write_bytes(data)
                manifest.append({"i": i, "path": f["path"], "op": f["op"]})
            (bdir / "manifest.json").write_text(json.dumps(manifest))
            if drifted:
                shutil.rmtree(bdir, ignore_errors=True)
                self.db.execute("UPDATE patches SET status='stale', error=? WHERE id=?",
                                (f"files changed while the patch was being applied: {', '.join(drifted)[:500]}",
                                 patch_id))
                audit(self.db, user_id, "patch_stale", "patch", patch_id, files=drifted)
                raise PatchError("patch is stale: files changed while it was being applied; nothing was written", 409)
        except PatchError:
            raise
        except Exception as exc:
            shutil.rmtree(bdir, ignore_errors=True)
            self.db.execute("UPDATE patches SET status='failed', error=? WHERE id=?",
                            (f"could not back up files before applying: {type(exc).__name__}", patch_id))
            raise PatchError("could not back up files; nothing was changed", 500) from exc
        done: list[dict[str, Any]] = []
        try:
            for i, f in enumerate(files):
                if f["op"] == "delete":
                    safefs.delete(root, f["path"])
                else:
                    # A file that appeared after the base check must not be silently replaced when creating.
                    safefs.write_file(root, f["path"], f["new_content"].encode("utf-8"),
                                      overwrite=f["op"] != "create")
                done.append({"i": i, **f})
        except Exception as exc:
            unrestored = self._rollback(root, bdir, done)
            if unrestored:
                msg = (f"apply failed ({type(exc).__name__}: {str(exc)[:200]}) and the rollback is incomplete:"
                       f" {', '.join(unrestored)[:300]} could not be restored (originals kept in the patch backup)")
            else:
                msg = f"apply failed and was rolled back: {type(exc).__name__}: {str(exc)[:300]}"
            self.db.execute("UPDATE patches SET status='failed', error=? WHERE id=?", (msg, patch_id))
            audit(self.db, user_id, "patch_failed", "patch", patch_id, error=type(exc).__name__)
            raise PatchError("failed to apply patch; changes were rolled back", 500) from exc
        self.db.execute("UPDATE patches SET status='applied', applied_at=?, backup_ref=? WHERE id=?",
                        (now(), patch_id, patch_id))
        audit(self.db, user_id, "patch_applied", "patch", patch_id, project_id=project_id,
              files=[f["path"] for f in files])
        return self.get(project_id, patch_id)

    def recover_on_startup(self) -> int:
        """Roll back patches left in 'applying' by a crash, using the pre-apply backups.

        A file is restored only when it still holds exactly what the patch wrote (or, for deletions,
        is absent); anything else is left untouched and reported, so manual edits are never overwritten.
        """
        rows = self.db.query("SELECT * FROM patches WHERE status='applying'")
        for r in rows:
            pid, project_id = r["id"], r["project_id"]
            files = loads(r["files_json"], [])
            bdir = self.backups_dir / pid
            conflicts: list[str] = []
            try:
                root = self.ws.ensure(project_id)
                for i, f in enumerate(files):
                    cur = self.ws.current_hash(project_id, f["path"])
                    if cur == f["base_sha256"]:
                        continue  # never written
                    written = None if f["op"] == "delete" else sha256(f["new_content"].encode("utf-8"))
                    if cur != written:
                        conflicts.append(f["path"])
                        continue
                    if f["op"] == "create":
                        safefs.delete(root, f["path"])
                    else:
                        backup = bdir / f"{i}.orig"
                        if not backup.exists():
                            conflicts.append(f["path"])
                            continue
                        safefs.write_file(root, f["path"], backup.read_bytes())
            except (OSError, PathError, WorkspaceError) as exc:
                conflicts.append(f"<error: {type(exc).__name__}>")
            msg = "interrupted while applying (server restart); changes were rolled back"
            if conflicts:
                msg += f"; could not roll back automatically: {', '.join(conflicts)[:400]} (backups kept)"
            else:
                shutil.rmtree(bdir, ignore_errors=True)
            self.db.execute("UPDATE patches SET status='failed', error=? WHERE id=?", (msg, pid))
            audit(self.db, "system", "patch_recovered", "patch", pid, project_id=project_id, conflicts=conflicts)
        return len(rows)

    def _rollback(self, root: str, bdir: Path, done: list[dict[str, Any]]) -> list[str]:
        """Undo already-written files; return the paths that could not be restored."""
        failed: list[str] = []
        for f in reversed(done):
            try:
                if f["op"] == "create":
                    safefs.delete(root, f["path"])
                else:
                    safefs.write_file(root, f["path"], (bdir / f"{f['i']}.orig").read_bytes())
            except (OSError, PathError):
                failed.append(f["path"])
        return failed

    def revert(self, project_id: str, patch_id: str, user_id: str) -> dict[str, Any]:
        """Undo an applied patch if the files still match what the patch wrote."""
        r = self.db.one("SELECT * FROM patches WHERE id=? AND project_id=?", (patch_id, project_id))
        if r is None:
            raise PatchError("patch not found", 404)
        if r["status"] != "applied":
            raise PatchError("only applied patches can be reverted", 409)
        files = loads(r["files_json"], [])
        for f in files:
            cur = self.ws.current_hash(project_id, f["path"])
            expected = None if f["op"] == "delete" else sha256(f["new_content"].encode("utf-8"))
            if cur != expected:
                raise PatchError(f"{f['path']} changed after the patch was applied; revert manually", 409)
        root = self.ws.ensure(project_id)
        bdir = self.backups_dir / patch_id
        for i, f in enumerate(files):
            if f["op"] == "create":
                safefs.delete(root, f["path"])
            else:
                safefs.write_file(root, f["path"], (bdir / f"{i}.orig").read_bytes())
        self.db.execute("UPDATE patches SET status='reverted' WHERE id=?", (patch_id,))
        audit(self.db, user_id, "patch_reverted", "patch", patch_id, project_id=project_id)
        shutil.rmtree(bdir, ignore_errors=True)
        return self.get(project_id, patch_id)
