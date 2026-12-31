"""Independent consistency check of an AIRAG data directory. Reads only; everything that needs writing runs on a copy of the database.

Checks: integrity_check, foreign_key_check, references that the schema does not declare (JSON, plain columns), full-text index and
vectors against the documents, files on disk against rows in both directions. It uses none of the application's code.

    python check_data_dir.py DATA_DIR [--json]        exit code 1 if there is an ERROR
As a module: check(Path) -> [(level, code, text)], level ERROR (wrong), WARN (left over / dangling), INFO.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
import tempfile
from pathlib import Path


def _js(text, default):
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default


def check(data: Path) -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []

    def say(level: str, code: str, items) -> None:
        items = [str(i) for i in items]
        if items:
            out.append((level, code, f"{len(items)}: " + ", ".join(items[:4]) + (" ..." if len(items) > 4 else "")))

    db_file = data / "airag.db"
    with tempfile.TemporaryDirectory() as tmp:
        src = sqlite3.connect(f"{db_file.resolve().as_uri()}?mode=rw", uri=True, timeout=30)
        c = sqlite3.connect(Path(tmp) / "copy.db", isolation_level=None)
        src.backup(c)
        src.close()
        c.row_factory = sqlite3.Row

        def q(sql, *a):
            return c.execute(sql, a).fetchall()

        def ids(sql, *a):
            return [r[0] for r in q(sql, *a)]

        say("ERROR", "integrity_check", [r[0] for r in q("PRAGMA integrity_check") if r[0] != "ok"])
        say("ERROR", "foreign_key_check", [tuple(r) for r in q("PRAGMA foreign_key_check")])
        for how in ("('integrity-check')", None):
            try:
                c.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('integrity-check')" if how else "INSERT INTO chunks_fts(chunks_fts, rank) VALUES ('integrity-check', 1)")
            except sqlite3.DatabaseError as exc:
                say("ERROR", "full-text index", [f"{how or 'compared with chunks'}: {exc}"])
        n_fts, n_chunks = ids("SELECT COUNT(*) FROM chunks_fts_docsize")[0], ids("SELECT COUNT(*) FROM chunks")[0]
        if n_fts != n_chunks:
            say("ERROR", "full-text rows", [f"{n_fts} indexed, {n_chunks} chunks"])

        # -- retrieval -----------------------------------------------------------------------------------------------------------
        say("ERROR", "chunk_count wrong", ids("SELECT d.id FROM documents d WHERE d.chunk_count != (SELECT COUNT(*) FROM chunks c WHERE c.document_id=d.id)"))
        say("ERROR", "chunks of a document that is not indexed", ids("SELECT DISTINCT d.id FROM documents d JOIN chunks c ON c.document_id=d.id WHERE d.status != 'indexed'"))
        say("ERROR", "chunk/embedding in another project than its document", ids(
            "SELECT c.id FROM chunks c JOIN documents d ON d.id=c.document_id LEFT JOIN embeddings e ON e.chunk_id=c.id"
            " WHERE c.project_id != d.project_id OR COALESCE(e.project_id, d.project_id) != d.project_id"))
        say("ERROR", "chunk ordinals", ids("SELECT document_id FROM chunks GROUP BY document_id HAVING MIN(ordinal) != 0 OR MAX(ordinal) != COUNT(*)-1 OR COUNT(DISTINCT ordinal) != COUNT(*)"))
        say("ERROR", "document says embedded, a passage has no such vector", ids(
            "SELECT DISTINCT d.id FROM documents d JOIN chunks c ON c.document_id=d.id LEFT JOIN embeddings e ON e.chunk_id=c.id AND e.model_key=d.embedding_key"
            " WHERE d.status='indexed' AND d.embedding_key != '' AND d.embedding_key NOT LIKE 'skip:%' AND d.embedding_key NOT LIKE 'fail:%' AND e.chunk_id IS NULL"))
        say("ERROR", "vector of another model than its document says", ids(
            "SELECT DISTINCT d.id FROM embeddings e JOIN chunks c ON c.id=e.chunk_id JOIN documents d ON d.id=c.document_id WHERE e.model_key != d.embedding_key"))
        say("ERROR", "vector length", ids("SELECT chunk_id FROM embeddings WHERE length(vector) != 4*dim"))
        say("ERROR", "document of an upload that does not exist", ids(
            "SELECT id FROM documents WHERE source='upload' AND source_ref NOT IN (SELECT id FROM files WHERE kind='document')"))
        say("ERROR", "document in another project than its file", ids("SELECT d.id FROM documents d JOIN files f ON d.source='upload' AND f.id=d.source_ref WHERE f.project_id IS NOT d.project_id"))
        say("INFO", "documents whose workspace file is gone (until the next index run)", [
            r["id"] for r in q("SELECT id, project_id, source_ref FROM documents WHERE source='workspace'") if not (data / "workspaces" / r["project_id"] / r["source_ref"]).is_file()])

        # -- conversations -------------------------------------------------------------------------------------------------------
        messages = {r["id"]: r for r in q("SELECT m.*, c.owner_id FROM messages m JOIN conversations c ON c.id=m.conversation_id")}
        files = {r["id"]: r for r in q("SELECT * FROM files")}
        say("ERROR", "replaced_by leads nowhere or to another conversation", [
            m["id"] for m in messages.values() if (m["replaced_by"] is not None or m["replaced_at"] is not None)
            and (m["replaced_by"] not in messages or messages[m["replaced_by"]]["conversation_id"] != m["conversation_id"])])
        used: set[str] = set()
        lost = []
        for m in messages.values():
            for a in _js(m["attachments_json"], []):
                if not isinstance(a, dict) or a.get("workspace") or a.get("web"):
                    continue
                used.add(a.get("id"))
                if a.get("id") not in files:
                    lost.append(f"{m['id']} -> {a.get('id')}")
                elif files[a["id"]]["owner_id"] != m["owner_id"]:
                    say("ERROR", "attachment of somebody else", [m["id"]])
        say("WARN", "messages whose attachment is gone", lost)
        say("WARN", "attachments that no message uses", [f["id"] for f in files.values() if f["kind"] == "attachment" and f["id"] not in used])
        say("WARN", "summaries of messages that are gone", [r["conversation_id"] for r in q("SELECT * FROM conversation_summaries")
                                                             if any(i not in messages for i in _js(r["message_ids_json"], []))])
        say("INFO", "answers still marked as streaming", [m["id"] for m in messages.values() if m["status"] == "streaming"])
        say("WARN", "notebook jobs without their message", ids("SELECT id FROM batch_jobs WHERE message_id NOT IN (SELECT id FROM messages)"))
        say("WARN", "worker jobs (with the prompt) whose message is gone", ids(
            "SELECT id FROM inference_jobs WHERE message_id LIKE 'm\\_%' ESCAPE '\\' AND message_id NOT IN (SELECT id FROM messages)"))

        # -- agent, patches, reviews ---------------------------------------------------------------------------------------------
        say("ERROR", "scratch projects without their run", ids("SELECT id FROM projects WHERE kind='agent_copy' AND description NOT IN (SELECT id FROM agent_runs)"))
        for col, table in (("copy_id", "projects"), ("test_copy_id", "projects"), ("part_id", "roadmap_parts"), ("item_id", "agent_items")):
            say("WARN", f"agent_runs.{col} leads nowhere", ids(f"SELECT id FROM agent_runs WHERE {col} IS NOT NULL AND {col} NOT IN (SELECT id FROM {table})"))
        say("WARN", "hidden agent conversations without their run", ids("SELECT id FROM conversations WHERE mode='agent' AND title NOT IN (SELECT id FROM agent_runs)"))
        say("WARN", "workflow_runs.again_of leads nowhere", ids("SELECT id FROM workflow_runs WHERE again_of IS NOT NULL AND again_of NOT IN (SELECT id FROM workflow_runs)"))
        say("WARN", "memory from a run that is gone", ids("SELECT id FROM project_memory WHERE run_id IS NOT NULL AND run_id != '' AND run_id NOT IN (SELECT id FROM agent_runs)"))
        say("INFO", "patches in the middle of being applied", ids("SELECT id FROM patches WHERE status='applying'"))

        # -- files -> rows and rows -> files -------------------------------------------------------------------------------------
        names = {f["storage_name"]: f for f in files.values()}
        on_disk = {p.name: p for p in (data / "uploads").iterdir()} if (data / "uploads").is_dir() else {}
        say("ERROR", "uploads: row without file", [n for n in names if n not in on_disk])
        say("WARN", "uploads: file without row", [n for n in on_disk if n not in names])
        say("ERROR", "uploads: content differs from the row", [
            n for n, p in on_disk.items() if n in names and (p.stat().st_size != names[n]["size"] or hashlib.sha256(p.read_bytes()).hexdigest() != names[n]["sha256"])])
        projects = {r["id"]: r for r in q("SELECT * FROM projects")}
        patches = {r["id"]: r for r in q("SELECT id, project_id, status, backup_ref FROM patches")}
        dirs = {p.name for p in (data / "workspaces").iterdir()} if (data / "workspaces").is_dir() else set()
        say("WARN", "workspaces: directory without project", dirs - set(projects))
        say("INFO", "projects without a workspace directory", [p for p in projects if p not in dirs])
        kept = {p.name for p in (data / "patch-backups").iterdir()} if (data / "patch-backups").is_dir() else set()
        say("WARN", "patch-backups: directory without patch", kept - set(patches))
        say("ERROR", "applied patch whose earlier files are gone, though its project is still there", [
            i for i, p in patches.items() if p["status"] == "applied" and i not in kept and p["project_id"] in dirs and projects[p["project_id"]]["kind"] == "user"])
        evals = {r["id"]: r["status"] for r in q("SELECT id, status FROM evaluations")}
        ev = [p.name for p in (data / "evaluation").iterdir()] if (data / "evaluation").is_dir() else []
        say("WARN", "evaluation: directory of an evaluation that is over or gone", [n for n in ev if evals.get(n, "gone") in ("gone", "completed", "cancelled")])
        say("WARN", "tmp: something left", [p.name for p in (data / "tmp").iterdir()] if (data / "tmp").is_dir() else [])
        half = re.compile(r"\.airag-tmp-[0-9a-f]{12}")
        say("WARN", "workspaces: half-written files", [str(p.relative_to(data)) for p in (data / "workspaces").rglob(".airag-tmp-*") if half.fullmatch(p.name)] if dirs else [])
        for table, state in (("index_state", "status='indexing'"), ("provider_requests", "state='in_flight'"), ("inference_jobs", "status IN ('queued','leased')"),
                             ("agent_steps", "status='running'"), ("executions", "status IN ('queued','running')")):
            say("INFO", f"{table}: {state}", ids(f"SELECT COUNT(*) FROM {table} WHERE {state} HAVING COUNT(*) > 0"))
        c.close()
    return out


if __name__ == "__main__":
    found = check(Path(sys.argv[1]))
    if "--json" in sys.argv:
        print(json.dumps([dict(zip(("level", "code", "text"), f, strict=True)) for f in found], indent=1))
    else:
        for level, code, text in found:
            print(f"{level:5} {code}: {text}")
        print("no errors" if not any(f[0] == "ERROR" for f in found) else "ERRORS found", f"({len(found)} remarks)")
    sys.exit(any(f[0] == "ERROR" for f in found))
