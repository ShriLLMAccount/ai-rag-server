"""The sandbox as it really runs: broker boundary (token, limits, image, environment) and the container as Docker reports it, plus what a
command inside can see and do. Needs a Docker daemon and the image airag-sandbox:latest; starts and removes its own containers only.
Reusable check. Prints as DEFECT where the broker does not hold its own configured limits (pids_limit, tmpfs_mb), see findings.
Run (as a user that may use Docker): AIRAG_SRC=<repo root> python sandbox_policy.py
"""
import asyncio, json, os, sys, tempfile
from pathlib import Path

SRC = Path(os.environ.get("AIRAG_SRC") or next((p for p in Path(__file__).resolve().parents if (p / "backend" / "airag").is_dir()), "."))
sys.path.insert(0, str(SRC / "backend"))
import httpx                                              # noqa: E402
from airag.config import load_settings                    # noqa: E402
from airag.sandbox.backends import DockerSandbox          # noqa: E402
from airag.sandbox.broker import create_broker_app        # noqa: E402
from airag.sandbox.spec import build_spec                 # noqa: E402

TOKEN = "synthetic-token-" + "x" * 32
PROBE = r"""
id; grep -E 'CapEff|NoNewPrivs|Seccomp:' /proc/self/status; ls /sys/class/net; cat /proc/net/route | wc -l
touch /x 2>&1; touch /etc/x 2>&1; touch /workspace/w && echo workspace-writable; touch /workspace/.git/x 2>&1; touch /tmp/t && echo tmp-writable
ls /var/run/docker.sock 2>&1; env | sort; df -m /tmp | tail -1; ulimit -a | grep -E 'processes|file size|open'
python3 -c "import socket; s=socket.create_connection(('192.0.2.1',53),2)" 2>&1 | tail -1
"""


async def main():
    bad = 0
    def ok(c, t, more=""):
        nonlocal bad
        bad += not c; print("PASS  " if c else "DEFECT", t, more)
    with tempfile.TemporaryDirectory() as tmp:
        s = load_settings(env={"AIRAG_DATA_DIR": f"{tmp}/d", "AIRAG_SANDBOX__UID": "1000", "AIRAG_KEY_X": "synthetic"}); s.ensure_dirs()
        os.chmod(tmp, 0o755); os.chmod(f"{tmp}/d", 0o755); os.chmod(s.workspaces_dir, 0o755)
        pid = "p_" + "a" * 32; ws = s.workspaces_dir / pid; (ws / ".git").mkdir(parents=True)
        for p in (ws, ws / ".git"): os.chown(p, 1000, 1000)
        sb = DockerSandbox(s.sandbox, str(s.workspaces_dir)); bodies = []
        create = sb.engine.create
        async def spy(body, name=None):
            cid = await create(body, name); bodies.append((body, await sb.engine.inspect(cid))); return cid
        sb.engine.create = spy
        app = create_broker_app(s, sb, TOKEN)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://b", timeout=60) as c:
            H = {"Authorization": f"Bearer {TOKEN}"}
            base = build_spec(s.sandbox, execution_id="x_" + "b" * 32, project_id=pid, argv=["/bin/sh", "-c", PROBE]).to_dict()
            for m, p in (("GET", "/v1/health"), ("POST", "/v1/run"), ("POST", "/v1/kill/x_" + "b" * 32), ("POST", "/v1/cleanup")):
                ok((await c.request(m, p)).status_code == 401 and (await c.request(m, p, headers={"Authorization": "Bearer " + "y" * 48})).status_code == 401, f"{m} {p} without / with a wrong token: 401")
            def spec(**k): return {**base, **k}
            for what, sp in {"other image": spec(image="python:3"), "project id with a path": spec(project_id="../../etc"), "network": spec(network="bridge"), "host network": spec(network="host"),
                             "LD_PRELOAD": spec(env={"LD_PRELOAD": "x"}), "DOCKER_HOST": spec(env={"DOCKER_HOST": "x"}), "no argv": spec(argv=[])}.items():
                r = await c.post("/v1/run", json=sp, headers=H); ok(r.status_code == 400, f"refused by the broker: {what}", r.text[:90])
            r = await c.post("/v1/run", json=spec(timeout_s=10**6, memory_mb=10**6, cpus=99, max_output_bytes=10**9), headers=H)
            out = "".join(json.loads(x).get("data", "") for x in r.text.splitlines()); print("----- inside\n" + out + "-----")
            b, i = bodies[-1]; h = i["HostConfig"]
            ok(h["Memory"] == s.sandbox.max_memory_mb << 20 and h["NanoCpus"] <= s.sandbox.max_cpus * 1e9, "too high limits for memory and processors are lowered", f"{h['Memory']>>20} MB, {h['NanoCpus']/1e9} cpus")
            ok(h["NetworkMode"] == "none" and h["ReadonlyRootfs"] and h["CapDrop"] == ["ALL"] and not h["Privileged"] and "no-new-privileges:true" in h["SecurityOpt"] and h["MemorySwap"] == h["Memory"] and h["PidsLimit"] == 256
               and i["Config"]["User"] == "1000:1000", "as Docker reports it: no network, read-only system, no capabilities, no new privileges, no swap, 256 processes, uid 1000")
            ok([(m["Destination"], m["RW"]) for m in sorted(i["Mounts"], key=lambda m: m["Destination"])] == [("/workspace", True), ("/workspace/.git", False)], "mounts: workspace rw, .git ro, nothing else")
            ok("synthetic" not in out and "AIRAG" not in out, "no variable of the application inside")
            ok("workspace-writable" in out and "Read-only file system" in out and "CapEff:\t0000000000000000" in out and "Seccomp:\t2" in out, "seen from inside: as configured, seccomp on")
            r = await c.post("/v1/run", json=spec(execution_id="x_" + "c" * 32, argv=["true"], pids_limit=4096, tmpfs_mb=100_000), headers=H)
            h = bodies[-1][1]["HostConfig"]
            ok(h["PidsLimit"] <= s.sandbox.pids_limit and "size=512m" in str(h["Tmpfs"]), "the broker also holds its own limits for processes and /tmp", f"asked 4096 / 100000 MB, got {h['PidsLimit']} / {h['Tmpfs']}")
        await sb.aclose()
    print(bad, "deviation(s)")

asyncio.run(main())
