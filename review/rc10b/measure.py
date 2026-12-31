"""Sequential scale probe, JSON Lines checkpoints. Use PYTHONPATH=backend."""
# Import time is part of this measurement.
# ruff: noqa: E402
import time

begin = time.perf_counter()
import asyncio
import json
import resource
import secrets
import statistics
import sys
import tempfile
from pathlib import Path

import psutil

from airag.config import Settings
from airag.core.chat import SendOptions
from airag.core.context import build_context
from airag.ops.backup import create_backup, restore_backup

proc = psutil.Process()
clock = time.perf_counter


def rss():
    return round(proc.memory_info().rss / 2**20, 2)


async def measure(root, count):
    start = clock()
    s = Settings(data_dir=root / "src", connections="this_computer")
    c = build_context(s)
    await c.startup()
    result = dict(n=count, startup_ms=round(1000*(clock()-start), 2), idle_mb=rss())
    result["cpu"] = sum(proc.cpu_times()[:2])
    await asyncio.sleep(1)
    result["idle_cpu_s"] = round(sum(proc.cpu_times()[:2])-result.pop("cpu", 0), 3)
    user = c.auth.create_user("tester", secrets.token_hex(16)).id
    c.db.execute("INSERT INTO projects(id,owner_id,name,created_at,updated_at) VALUES ('p',?,'Bench',1,1)", (user,))
    c.db.execute("INSERT INTO conversations(id,owner_id,title,provider_id,created_at,updated_at) VALUES ('c',?,'Bench','simulated',1,1)", (user,))
    folder = s.workspaces_dir / "p"
    folder.mkdir(exist_ok=True)
    for i in range(count):
        body = (f"Station station{i:06d} is inspected every 13 days. " * 8).encode()
        (folder / f"{i}.txt").write_bytes(body)
    result["bytes"] = count*len(body)
    t = clock()
    cpu = time.process_time()
    stats = await c.retrieval.index_project("p")
    assert stats["indexed"] == count
    result.update(index_s=round(clock()-t,3), cpu_s=round(time.process_time()-cpu,3), chunks=stats["chunks"])
    result["db_wal_bytes"] = sum(p.stat().st_size for p in s.data_dir.glob("airag.db*"))
    async def search(i, mode):
        t = clock()
        hits, _ = await c.retrieval.search(["p"], f"station{i:06d}", mode=mode, top_k=5)
        assert hits
        return round((clock()-t)*1000, 3)
    for mode in ["keyword", "hybrid"]:
        first = await search(0, mode)
        times = [await search((j*37)%count, mode) for j in range(40)]
        result[mode] = [first, round(statistics.median(times),3), sorted(times)[37]]
    result["rss_search"] = rss()
    t = clock()
    await asyncio.gather(*(search(i, "hybrid") for i in range(4)))
    result["four_ms"] = round((clock()-t)*1000,2)
    times = []
    for _ in range(10):
        t = clock()
        msg = await c.chat.send(user, "c", "Hello", SendOptions(grounding="general", local_only=True))
        await c.generations.get(msg["message_id"]).task
        assert c.db.scalar("SELECT status FROM messages WHERE id=?", (msg["message_id"],)) == "complete"
        times.append((clock()-t)*1000)
    result["echo_ms"] = round(statistics.median(times),2)
    result["rss_end"] = rss()
    await c.shutdown()
    t = clock()
    archive = create_backup(s)
    result.update(backup_s=round(clock()-t,3), archive_bytes=archive.stat().st_size)
    t = clock()
    restore_backup(archive, root / "moved")
    result.update(restore_s=round(clock()-t,3), peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return result


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        imported = round((clock()-begin)*1000,2)
        print(json.dumps(dict(import_ms=imported, **asyncio.run(measure(Path(tmp), int(sys.argv[1]))))), flush=True)
