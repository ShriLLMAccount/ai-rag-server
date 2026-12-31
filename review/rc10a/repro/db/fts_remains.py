"""Demonstrates an existing defect: the text of a deleted document can be read back from the database file, and from every later backup.

SQLite's full-text index only marks the entries of a deleted row; the words and their positions stay in chunks_fts_data until SQLite merges
the segments, which can take very long. This script deletes a document the way the page does ("deleted from this server, with everything a
search knew of it"), then puts its sentences together again from chunks_fts_data alone, also out of a new backup archive. It also measures
how many further documents have to be indexed until the remains are gone, and that 'optimize' would remove them.

    AIRAG_SRC=<repo> python fts_remains.py
"""

from __future__ import annotations

import sqlite3
import tarfile
from pathlib import Path

from dbcommon import app, done, new_project, note, ok, settings, temp_data, upload, verdict

TEXT = "Patient Zelmira Quandt was treated for a broken wrist on the ninth of March and owes 412 crowns."


def varint(b: bytes, i: int) -> tuple[int, int]:
    v = 0
    for n in range(9):
        c = b[i + n]
        if n == 8:
            return v << 8 | c, i + 9
        v = v << 7 | c & 0x7F
        if not c & 0x80:
            return v, i + n + 1
    raise ValueError


def words_of(db: Path) -> dict[int, dict[int, str]]:
    """rowid of a passage -> position -> word, read from the leaf pages of the index (first column only)."""
    out: dict[int, dict[int, str]] = {}
    conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    rows = conn.execute("SELECT id, block FROM chunks_fts_data WHERE id > 1000 ORDER BY id").fetchall()
    conn.close()
    for rid, b in rows:
        if (rid >> 31) & 0x3F:  # not a leaf
            continue
        end = int.from_bytes(b[2:4], "big")
        at, i, offs = 0, end, []
        while i < len(b):
            d, i = varint(b, i)
            at += d
            offs.append(at)
        term = b""
        for n, off in enumerate(offs):
            stop = offs[n + 1] if n + 1 < len(offs) else end
            i, keep = off, 0
            if n:
                keep, i = varint(b, i)
            size, i = varint(b, i)
            term = term[:keep] + b[i:i + size]
            i += size
            rowid = 0
            try:
                while i < stop:
                    d, i = varint(b, i)
                    rowid += d
                    length, i = varint(b, i)
                    last, pos, col = i + length // 2, 0, 0
                    while i < last:
                        v, i = varint(b, i)
                        if v == 1:
                            col, i = varint(b, i)
                            pos = 0
                        else:
                            pos += v - 2
                            if col == 0:
                                out.setdefault(rowid, {})[pos] = term[1:].decode("utf-8", "replace")
            except IndexError:
                continue
    return out


def readable(db: Path) -> str:
    texts = [" ".join(w for _, w in sorted(p.items())) for p in words_of(db).values()]
    return next((t for t in texts if "zelmira quandt was treated for a broken wrist" in t), "")


def main() -> None:
    with temp_data() as data:
        with app(data) as (c, ctx):
            p = new_project(c)
            f = upload(c, "letter.md", f"# Letter\n\n{TEXT}\n", project_id=p, kind="document")
            for i in range(20):
                upload(c, f"o{i}.md", f"# Other {i}\n\n" + f"Something about pottery number {i}. " * 60, project_id=p, kind="document")
            ok(c.post(f"/api/projects/{p}/index"))
            ok(c.delete(f"/api/files/{f['id']}"))
            ok(c.post(f"/api/projects/{p}/index"))
            hits = ok(c.post(f"/api/projects/{p}/search", json={"query": "Zelmira Quandt"}))["results"]
            verdict(not any("Zelmira" in h["text"] for h in hits), "the search does not find the deleted document any more")
        text = readable(data / "airag.db")
        verdict(not text, "after an orderly stop the text of the deleted document cannot be read from airag.db" + (f" -> read back: {text!r}" if text else ""))
        from airag.ops.backup import create_backup

        archive = data.parent / "b.tar.gz"
        create_backup(settings(data), archive)
        with tarfile.open(archive) as t:
            copy = data.parent / "from-backup.db"
            copy.write_bytes(t.extractfile("data/airag.db").read())
        text = readable(copy)
        verdict(not text, "a backup made after the deletion does not contain it" + (f" -> read back: {text!r}" if text else ""))
        more = 0
        with app(data) as (c, ctx):
            for batch in range(8):
                for i in range(25):
                    upload(c, f"m{batch}-{i}.md", f"# More {batch} {i}\n\n" + f"Another text on glaze {batch * 25 + i}. " * 60, project_id=p, kind="document")
                    more += 1
                ok(c.post(f"/api/projects/{p}/index"))
                snap = data.parent / "snap.db"
                snap.unlink(missing_ok=True)
                ctx.db.backup_to(snap)
                if not readable(snap):
                    break
            note(f"documents indexed afterwards until the remains were gone: {more if not readable(snap) else f'more than {more}'}")
        conn = sqlite3.connect(copy)
        conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('optimize')")
        conn.commit()
        conn.close()
        note(f"after 'optimize' on a copy they are {'still there' if readable(copy) else 'gone'}")
    done()


if __name__ == "__main__":
    main()
