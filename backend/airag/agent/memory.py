"""Project memory: short statements that outlive a run, each with its origin.

``user``: written or confirmed by the user. ``verified``: a fact the application checked itself (a test command that ran, a file
that exists). ``observed``: noted by the application, true at that time. ``suggested``: a model said so. ``assumed``: nobody checked.
Only the first two are given to a model as facts. The rest is shown to people and is used only after the user confirms it.
"""

from __future__ import annotations

import re
from typing import Any

from ..core.redaction import redact
from ..db import Database, new_id, now
from ..retrieval.chunking import estimate_tokens

KINDS = {
    "requirement": "Requirement",
    "convention": "Coding convention",
    "architecture": "Architecture",
    "decision": "Decision",
    "limitation": "Known limitation",
    "task": "Outstanding task",
    "failed": "Failed approach",
    "command": "Test or build command",
    "term": "Term",
    "history": "Completed work",
}
PROVENANCE = {
    "user": "stated by the user",
    "verified": "checked by the application",
    "observed": "noted by the application",
    "suggested": "suggested by a model",
    "assumed": "assumption, not checked",
}
TRUSTED = ("user", "verified")
MAX_TEXT = 4000
CHAT_TOKENS = 500  # so much of the memory goes along with a question in a conversation; a run of the agent has room for more
MAX_ENTRIES = 2000


TESTS_RUN_WITH = "The tests run with: "


class MemoryStoreError(ValueError):
    pass


class ProjectMemory:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add(
        self,
        project_id: str,
        kind: str,
        text: str,
        provenance: str,
        *,
        run_id: str | None = None,
        source_path: str = "",
        source_sha256: str = "",
        created_by: str = "",
    ) -> dict[str, Any]:
        text = redact(text.strip())[0]
        if kind not in KINDS or provenance not in PROVENANCE:
            raise MemoryStoreError("unknown kind or origin")
        if not text or len(text) > MAX_TEXT:
            raise MemoryStoreError(f"an entry needs 1 to {MAX_TEXT} characters")
        same = self.db.one(
            "SELECT * FROM project_memory WHERE project_id=? AND kind=? AND text=? AND status!='retired'",
            (project_id, kind, text),
        )
        t = now()
        if same is not None:
            if provenance in TRUSTED and same["provenance"] not in TRUSTED:  # confirmed; never the other way round
                self.db.execute(
                    "UPDATE project_memory SET provenance=?, updated_at=? WHERE id=?", (provenance, t, same["id"])
                )
            elif source_sha256 and same["source_sha256"] != source_sha256 and same["provenance"] != "user":
                self.db.execute(
                    "UPDATE project_memory SET source_sha256=?, status='active', updated_at=? WHERE id=?",
                    (source_sha256, t, same["id"]),
                )
            return self.get(project_id, same["id"])
        if self.db.scalar("SELECT COUNT(*) FROM project_memory WHERE project_id=?", (project_id,)) >= MAX_ENTRIES:
            raise MemoryStoreError(f"a project can have {MAX_ENTRIES} entries; delete some first")
        mid = new_id("pm_")
        self.db.execute(
            "INSERT INTO project_memory(id, project_id, kind, text, provenance, run_id, source_path, source_sha256, created_by,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (mid, project_id, kind, text, provenance, run_id, source_path[:500], source_sha256, created_by, t, t),
        )
        return self.get(project_id, mid)

    def get(self, project_id: str, entry_id: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM project_memory WHERE id=? AND project_id=?", (entry_id, project_id))
        if r is None:
            raise KeyError(entry_id)
        return dict(r)

    def list(self, project_id: str, *, include_retired: bool = False) -> list[dict[str, Any]]:
        return [
            {**dict(r), "too_long": estimate_tokens(r["text"]) + 40 > CHAT_TOKENS}
            for r in self.db.query(
                "SELECT * FROM project_memory WHERE project_id=? AND (? OR status!='retired') ORDER BY kind, created_at",
                (project_id, int(include_retired)),
            )
        ]

    def update(
        self,
        project_id: str,
        entry_id: str,
        *,
        text: str | None = None,
        status: str | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """A person's correction. Whatever a person writes or confirms becomes a statement of the user."""
        e = self.get(project_id, entry_id)
        if status is not None and status not in ("active", "retired"):
            raise MemoryStoreError("status must be active or retired")
        if text is not None:
            text = redact(text.strip())[0]
            if not text or len(text) > MAX_TEXT:
                raise MemoryStoreError(f"an entry needs 1 to {MAX_TEXT} characters")
        mine = confirm or (text is not None and text != e["text"])
        self.db.execute(
            "UPDATE project_memory SET text=?, status=?, provenance=?, source_path=?, source_sha256=?, updated_at=? WHERE id=?",
            (
                text or e["text"],
                status or ("active" if confirm or (mine and e["status"] == "stale") else e["status"]),  # what a person has just written is not out of date
                "user" if mine else e["provenance"],
                "" if mine else e["source_path"],
                "" if mine else e["source_sha256"],
                now(),
                entry_id,
            ),
        )
        return self.get(project_id, entry_id)

    def delete(self, project_id: str, entry_id: str) -> None:
        if (
            self.db.execute("DELETE FROM project_memory WHERE id=? AND project_id=?", (entry_id, project_id)).rowcount
            != 1
        ):
            raise KeyError(entry_id)

    def refresh(self, project_id: str, hash_of: Any) -> int:
        """Mark entries whose source file changed as stale (and back, if it has its old content again)."""
        changed = 0
        for e in self.db.query(
            "SELECT id, source_path, source_sha256, status FROM project_memory WHERE project_id=? AND source_sha256!=''"
            " AND status IN ('active','stale')",
            (project_id,),
        ):
            status = "active" if hash_of(e["source_path"]) == e["source_sha256"] else "stale"
            if status != e["status"]:
                self.db.execute(
                    "UPDATE project_memory SET status=?, updated_at=? WHERE id=?", (status, now(), e["id"])
                )
                changed += 1
        return changed

    def given(self, entry_ids: list[str]) -> None:
        """Count that these entries were part of a request. An entry that is never used, or used often, is worth a look."""
        with self.db.tx() as c:
            c.executemany("UPDATE project_memory SET used=used+1, used_at=? WHERE id=?", [(now(), i) for i in entry_ids])

    def test_command(self, project_id: str) -> str:
        """The command with which the tests of this project passed last, if nothing it depends on has changed since."""
        r = self.db.one(
            "SELECT text FROM project_memory WHERE project_id=? AND kind='command' AND status='active' AND provenance IN ('user','verified')"
            " AND text LIKE ? ORDER BY provenance='user' DESC, updated_at DESC LIMIT 1",
            (project_id, TESTS_RUN_WITH + "%"),
        )
        return r["text"][len(TESTS_RUN_WITH) :].strip() if r else ""

    def select(self, project_id: str, about: str, budget_tokens: int, *, also_long: bool = False) -> list[dict[str, Any]]:
        """Trusted, current entries for one request: conventions and requirements first, then what shares words with ``about``.
        What the application noted itself has to share words: there can be much of it, and most of it is about something else.

        ``also_long``: also those that are longer than the budget by themselves. The prompt leaves them out and says so."""
        want = _words(about)
        rows = [
            dict(r)
            for r in self.db.query(
                "SELECT * FROM project_memory WHERE project_id=? AND status='active' AND provenance IN ('user','verified')",
                (project_id,),
            )
        ]

        def score(e: dict[str, Any]) -> float:
            words = _words(e["text"])
            if e["created_by"] == "app" and e["kind"] in ("requirement", "decision"):
                named = _words(" ".join(re.findall(r"`([^`]+)`", e["text"])))
                if not named & want and len(words & want) < 2:
                    return 0.0
            return {"convention": 2.0, "requirement": 1.5, "limitation": 1.0, "decision": 1.0}.get(
                e["kind"], 0.0
            ) + 4 * len(words & want) / (1 + len(words)) ** 0.5

        out, used = [], 0
        for e in sorted(rows, key=lambda e: (-score(e), -e["updated_at"])):
            cost = estimate_tokens(e["text"]) + 4
            if score(e) > 0 and used + cost <= budget_tokens:
                out.append(e)
                used += cost
            elif score(e) > 0 and also_long and cost > budget_tokens:
                out.append(e)
        return out


def _words(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[^\W\d_]\w{2,}", text)} - _COMMON


_COMMON = frozenset(
    "the and for with that this are was were not use used from into when then than must should have has all any can will only each "
    "which its but our your you they them there been being also".split()
)
