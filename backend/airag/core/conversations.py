"""Conversations as a whole: finding them, going on from an earlier point, earlier versions of a turn, moving to a project."""

from __future__ import annotations

import re
from typing import Any

from .. import privacy
from ..db import Database, dumps, loads, new_id, now
from . import forget
from .basis import basis
from .files import FileStore, hand_over

JSON_FIELDS = ("routing_json", "citations_json", "attachments_json", "usage_json", "grounding_json")
MAX_WORDS = 8
EXCERPT = 160


class ConversationError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


def conversation_out(r: Any) -> dict[str, Any]:
    d = dict(r)
    d["settings"] = loads(d.pop("settings_json"), {})
    return d


def _excerpt(text: str, word: str) -> str:
    at = max(0, text.lower().find(word.lower()))
    start = max(0, at - EXCERPT // 3)
    cut = re.sub(r"\s+", " ", text[start:start + EXCERPT]).strip()
    return ("… " if start else "") + cut + (" …" if start + EXCERPT < len(text) else "")


class Conversations:
    def __init__(self, db: Database) -> None:
        self.db = db

    # -- reading ------------------------------------------------------------------------------------------------------------------
    def list(self, owner_id: str, *, project_id: str | None = None, mode: str | None = None, text: str = "") -> list[dict[str, Any]]:
        """Pinned ones first, then by last use. ``text``: every word has to occur in the title or in a message (not in one that was replaced)."""
        sql = "SELECT c.*, p.name AS project_name FROM conversations c LEFT JOIN projects p ON p.id = c.project_id WHERE c.owner_id = ?"
        params: list[Any] = [owner_id]
        if project_id:
            sql += " AND c.project_id = ?"
            params.append(project_id)
        sql += " AND c.mode = ?" if mode else " AND c.mode != 'agent'"  # that one carries the notebook jobs of an agent run, shown there
        params += [mode] if mode else []
        words = text.split()[:MAX_WORDS]
        for w in words:
            sql += (" AND (c.title LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.id AND m.replaced_at IS NULL"
                    " AND m.content LIKE ? ESCAPE '\\'))")
            params += [_like(w)] * 2
        out = [conversation_out(r) for r in self.db.query(sql + " ORDER BY c.pinned_at IS NULL, c.pinned_at DESC, c.updated_at DESC LIMIT 500", params)]
        for c in out[:100] if words else []:
            for w in words:
                r = self.db.one("SELECT id, content FROM messages WHERE conversation_id = ? AND replaced_at IS NULL AND content LIKE ? ESCAPE '\\'"
                                " ORDER BY created_at LIMIT 1", (c["id"], _like(w)))
                if r is not None:
                    c["found"] = {"message_id": r["id"], "text": _excerpt(r["content"], w)}
                    break
        return out

    def messages(self, conversation_id: str) -> list[dict[str, Any]]:
        """The conversation as it stands now, oldest first."""
        return self._rows("conversation_id = ? AND replaced_at IS NULL", (conversation_id,))

    def _rows(self, where: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        out = []
        for r in self.db.query(f"SELECT * FROM messages WHERE {where} ORDER BY created_at, rowid", params):  # noqa: S608 - fixed text
            d = dict(r)
            for k in JSON_FIELDS:
                d[k[:-5]] = loads(d.pop(k), None)
            out.append(d)
        return out

    def version_counts(self, conversation_id: str) -> dict[str, int]:
        """How many earlier versions stand behind each message of the conversation."""
        parent = {r["id"]: r["replaced_by"] for r in self.db.query(
            "SELECT id, replaced_by FROM messages WHERE conversation_id = ? AND replaced_by IS NOT NULL", (conversation_id,))}
        out: dict[str, int] = {}
        for by in set(parent.values()):
            top, seen = by, set()
            while top in parent and top not in seen:
                seen.add(top)
                top = parent[top]
            out[top] = out.get(top, 0) + 1
        return out

    def versions(self, conversation_id: str, message_id: str) -> list[dict[str, Any]]:
        """What this message and those after it took the place of, newest first."""
        out: list[dict[str, Any]] = []
        todo, seen = [message_id], set()
        while todo:
            by = todo.pop(0)
            if by in seen:
                continue
            seen.add(by)
            rows = self._rows("conversation_id = ? AND replaced_by = ?", (conversation_id, by))
            if rows:
                out.append({"replaced_at": rows[0]["replaced_at"], "messages": [{**m, "basis": basis(m)} for m in rows]})
                todo += [m["id"] for m in rows]
        return sorted(out, key=lambda v: -v["replaced_at"])

    # -- changing -----------------------------------------------------------------------------------------------------------------
    def set_aside(self, conversation_id: str, message_ids: list[str], by: str, t: float) -> None:
        """Part of the transaction that stores the new turn. Fails if somebody else has changed the conversation since it was read."""
        ids = [r["id"] for r in self.db.query(
            "SELECT id FROM messages WHERE conversation_id = ? AND replaced_at IS NULL ORDER BY created_at, rowid", (conversation_id,))]
        if set(ids[len(ids) - len(message_ids):]) != set(message_ids):
            raise ConversationError("this conversation was changed meanwhile, for example in another window; look at it again first", 409)
        for mid in message_ids:
            # A notebook job for an answer that is replaced has nowhere to go any more.
            self.db.execute("UPDATE batch_jobs SET status = 'cancelled' WHERE message_id = ? AND status = 'exported'", (mid,))
            self.db.execute("UPDATE messages SET replaced_at = ?, replaced_by = ? WHERE id = ?", (t, by, mid))

    def delete_message(self, message: dict[str, Any], store: FileStore) -> dict[str, Any]:
        """Delete a message with its earlier versions. A question takes its answer along: an answer without its question misleads
        whoever reads on, and a model as well. What was made of these messages goes with them: a summary that covers one, the text of jobs for
        workers and notebooks, and attachments that no other message uses. ``left``: contents that could not be removed from the disk yet."""
        gone = [message["id"]]
        if message["role"] == "user" and message["replaced_at"] is None:
            current = self.messages(message["conversation_id"])
            at = next((i for i, m in enumerate(current) if m["id"] == message["id"]), len(current))
            for m in current[at + 1:]:
                if m["role"] == "user":
                    break
                gone.append(m["id"])
        with self.db.tx():
            if any(self.db.scalar("SELECT status FROM messages WHERE id = ?", (i,)) == "streaming" for i in gone):
                raise ConversationError("cannot delete a message that is still streaming", 409)
            todo, every, attached, since = list(gone), [], [], now()
            while todo:
                i = todo.pop()
                todo += [r["id"] for r in self.db.query("SELECT id FROM messages WHERE replaced_by = ?", (i,))]
                every.append(i)
                if (m := self.db.one("SELECT attachments_json, created_at FROM messages WHERE id = ?", (i,))) is not None:
                    attached += [str(a["id"]) for a in loads(m["attachments_json"], []) or [] if a.get("id")]
                    since = min(since, m["created_at"])
                self.db.execute("DELETE FROM messages WHERE id = ?", (i,))
            conversation_id = message["conversation_id"]
            forget.summary(self.db, conversation_id, every)
            forget.batch_jobs(self.db, conversation_id, every, since)
            forget.worker_jobs(self.db, every)
            owner = self.db.scalar("SELECT owner_id FROM conversations WHERE id = ?", (conversation_id,))
            files = store.release_from(owner, conversation_id, attached)
        return {"deleted": gone, "attachments": len(files), "left": store.remove_contents(files)}

    def fork(self, owner_id: str, message_id: str) -> str:
        """A new conversation with everything up to this message, as it was when the message was written. The old one stays as it is."""
        with self.db.tx():  # the original can be deleted at any moment: its attachments stay only if the copy is stored before that
            m = self.db.one("SELECT m.* FROM messages m JOIN conversations c ON c.id = m.conversation_id WHERE m.id = ? AND c.owner_id = ?",
                            (message_id, owner_id))
            if m is None:
                raise ConversationError("message not found", 404)
            conv = self.db.one("SELECT * FROM conversations WHERE id = ?", (m["conversation_id"],))
            rows = self.db.query("SELECT * FROM messages WHERE conversation_id = ? AND (created_at < ? OR id = ?) AND"
                                 " (replaced_at IS NULL OR replaced_at > ?) ORDER BY created_at, rowid",
                                 (m["conversation_id"], m["created_at"], message_id, m["created_at"]))
            if any(r["status"] == "streaming" for r in rows):
                raise ConversationError("an answer is still being written; wait for it, or stop it first", 409)
            cid, t = new_id("c_"), now()
            self.db.execute(
                "INSERT INTO conversations(id, owner_id, project_id, mode, title, classification, system_prompt, provider_id, model, settings_json,"
                " forked_from, created_at, updated_at) SELECT ?, owner_id, project_id, mode, ?, classification, system_prompt, provider_id, model,"
                " settings_json, id, ?, ? FROM conversations WHERE id = ?", (cid, f"{conv['title'][:180]} (continued)", t, t, conv["id"]))
            for r in rows:
                pending = (loads(r["grounding_json"], None) or {}).get("outcome") == "pending"  # its result can only go to the original
                self.db.execute(
                    "INSERT INTO messages(id, conversation_id, role, content, status, provider_id, model, routing_json, citations_json, attachments_json,"
                    " usage_json, grounding_json, error, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (new_id("m_"), cid, r["role"], "" if pending else r["content"], "cancelled" if pending else r["status"], r["provider_id"], r["model"],
                     r["routing_json"], r["citations_json"], r["attachments_json"], r["usage_json"],
                     dumps({"outcome": "not_checked"}) if pending else r["grounding_json"],
                     "the notebook job for this answer belongs to the original conversation" if pending else r["error"], r["created_at"], r["updated_at"]))
        return cid

    def move(self, conv: dict[str, Any], project: dict[str, Any] | None) -> dict[str, Any]:
        """To another project, or out of one. Nothing becomes less protected by it: the protection that came from the old project stays with
        the conversation, because what was written there may repeat it."""
        if conv["mode"] != "chat":
            raise ConversationError("a code conversation belongs to its project: its proposed changes are about those files")
        with self.db.tx():
            if self.db.one("SELECT 1 FROM messages WHERE conversation_id = ? AND status = 'streaming'", (conv["id"],)) is not None:
                raise ConversationError("an answer is still being written; wait for it, or stop it first", 409)
            old = self.db.scalar("SELECT classification FROM projects WHERE id = ?", (conv["project_id"],)) if conv["project_id"] else None
            cls = privacy.most_restrictive([conv["classification"], old])
            to = project["id"] if project else None
            self.db.execute("UPDATE conversations SET project_id = ?, classification = ? WHERE id = ?", (to, cls, conv["id"]))
            for f in self.db.query("SELECT * FROM files WHERE conversation_id = ? AND kind = 'attachment'", (conv["id"],)):
                hand_over(self.db, f, conv["id"], to)
        return {"project_id": to, "classification": cls}


def _like(word: str) -> str:
    return "%" + re.sub(r"([\\%_])", r"\\\1", word) + "%"
