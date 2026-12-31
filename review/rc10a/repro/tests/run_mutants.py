"""Bounded mutation testing: applies one mutant after the other to a disposable copy, runs only the plausible test files, restores the file.

Purpose: find changes of behaviour that no test notices. Demonstrates gaps of the test suite, not defects of the application.
Run:  AIRAG_SRC=/path/to/DISPOSABLE/copy python run_mutants.py results.jsonl [--baseline] [--only C01,C02] [--group FILES,...] [--timeout 240] [--env TZ=Asia/Kolkata]
The copy is written to (and restored); never give it a checkout that you want to keep.
"""
import argparse
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from mutants import M  # noqa: E402

SRC = pathlib.Path(os.environ["AIRAG_SRC"]).resolve()
I, U, X = "tests/integration/test_", "tests/unit/test_", "tests/security/test_"
G = {
 "COST": [I+"rc9_costs", I+"rc9_review_costs", I+"rc8_review_costs", I+"rc9_late_review"],
 "CONN": [I+"rc9_connections", I+"rc9_research", I+"rc9_review_deployment"],
 "NET": [I+"rc8_review_providers", I+"rc8_final_review", I+"rc8_late_review", X+"audit_rc2_security", X+"git_hardening", I+"rc9_connections"],
 "PRIV": [U+"privacy_and_routing", I+"rc8_review_providers", I+"rc8_provider_protocols", I+"rc9_routing", I+"worker_protocol", I+"rc9_connections", I+"rc8_embeddings"],
 "AUTH": [X+"web_security", I+"rc4_second_review", I+"audit_rc2_reliability", I+"rc7_reviews", U+"retrieval_units"],
 "MW": [X+"web_security", X+"audit_rc2_security", I+"rc4_third_review", I+"rc9_review_security"],
 "SAFE": [X+"workspace_attacks", X+"audit_rc2_security", I+"rc9_review_workspace", I+"rc9_workspace", I+"audit_rc2_reliability", I+"rc5_review_state"],
 "PATCH": [I+"patches", U+"rc5_review_units", U+"rc5_hostile_text", I+"rc9_review_workspace", I+"rc9_workspace", I+"audit_rc2_reliability", I+"rc5_review_state", I+"rc5_older_defects"],
 "SEARCH": [U+"retrieval_units", U+"vector_cache", I+"retrieval_eval", I+"retrieval_eval_rc3", I+"rc3_embedding_consistency", I+"chat_and_retrieval", I+"rc8_embeddings", I+"rc8_review_retrieval", I+"rc4_review_fixes"],
 "CHUNK": [U+"retrieval_units", I+"rc9_documents", I+"retrieval_eval", I+"retrieval_eval_rc3", I+"rc4_review_fixes"],
 "CHAT": [I+"chat_and_retrieval", I+"rc9_conversations", I+"rc9_review_workspace", I+"grounding_modes", I+"rc9_routing", I+"rc9_review_routing", I+"rc8_embeddings", I+"rc4_review_fixes", I+"rc9_workspace", X+"web_security"],
 "RED": [U+"retrieval_units", I+"rc4_third_review", U+"rc5_hostile_text", I+"audit_rc2_reliability", I+"rc4_second_review", I+"rc5_older_defects", X+"secret_scan"],
 "BACK": [I+"backup_restore", I+"rc7_archives", I+"rc7_last_review", I+"rc7_data_safety", I+"rc7_upgrade", I+"rc7_reviews", I+"audit_rc2_reliability"],
 "REST": [I+"rc9_review_deployment", I+"rc7_after_restore", I+"rc9_late_review", I+"rc7_archives", I+"backup_restore", I+"rc7_reviews"],
 "DB": [I+"audit_rc2_faults", I+"rc6_migration", I+"rc7_upgrade", I+"rc7_reviews", I+"rc7_faults", I+"rc4_second_review"],
 "ARB": [U+"rc6_parts", I+"rc6_review_state", I+"rc6_flow"],
 "ACC": [U+"rc6_parts", I+"rc6_review_evidence", I+"rc6_review_state", I+"rc6_flow"],
 "AGENT": [I+"agent_runs", I+"rc5_review_state", I+"rc5_review_requests", I+"agent_recovery", I+"rc7_after_restore", I+"agent_review", I+"rc9_workspace", I+"rc6_flow"],
 "GRADE": [I+"rc9_evaluation", I+"rc9_review_evaluation", U+"grounding_draft", U+"rag_e2e_grader"],
 "WORK": [I+"worker_protocol", I+"worker_e2e", I+"rc9_connections", I+"rc4_second_review", I+"audit_rc2_reliability", I+"rc9_review_routing"],
 "SPEC": [X+"git_hardening", I+"rc7_sandbox", I+"sandbox_broker", I+"executions", I+"rc7_reviews", X+"audit_rc2_security"],
}


def run(files, timeout, extra):
    env = {**os.environ, "PYTHONPATH": str(SRC / "backend"), "PYTHONDONTWRITEBYTECODE": "1", **extra}
    env.pop("AIRAG_SRC", None)
    with tempfile.TemporaryDirectory(prefix="mut-") as tmp:
        p = subprocess.Popen([sys.executable, "-m", "pytest", "-x", "-q", "-n", "2", "--dist", "worksteal", "-p", "no:cacheprovider", "-p", "no:randomly", "--no-header",
                              "--tb=line", "--durations=0", f"--basetemp={tmp}/b", "--deselect", "tests/security/test_secret_scan.py::test_this_repository_is_clean", *files], cwd=SRC, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, start_new_session=True)
        try:
            out, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            return "timeout", "", 0
    return p.returncode, out, 0


def main():
    a = argparse.ArgumentParser()
    a.add_argument("out")
    a.add_argument("--only", default="")
    a.add_argument("--group", default="")
    a.add_argument("--timeout", type=int, default=300)
    a.add_argument("--baseline", action="store_true")
    a.add_argument("--part", default="1-80", help="positions in the fixed order that takes the areas in turn")
    a.add_argument("--env", action="append", default=[])
    a = a.parse_args()
    extra = dict(e.split("=", 1) for e in a.env)
    if a.baseline:
        for name, files in G.items():
            t = time.time()
            rc, out, _ = run([f + ".py" for f in files], a.timeout, extra)
            print(json.dumps({"group": name, "rc": rc, "seconds": round(time.time() - t, 1), "tail": out.strip().split("\n")[-1:]}), flush=True)
            pathlib.Path(a.out).with_name(f"baseline-{name}.txt").write_text(out)
        return
    only = set(filter(None, a.only.split(",")))
    done = {json.loads(ln)["id"] for ln in open(a.out)} if os.path.exists(a.out) else set()
    groups = {}
    for m in M:
        groups.setdefault(m[5], []).append(m)
    turn = sorted((i / len(ms), g, m) for g, ms in groups.items() for i, m in enumerate(ms))  # all areas advance together: a run may be stopped at any time
    first, last = (int(x) for x in a.part.split("-"))
    for _, _, (mid, rel, line, old, new, group, what) in turn[first - 1:last]:
        if mid in done or only and mid not in only:
            continue
        path = SRC / "backend" / "airag" / rel
        orig = path.read_bytes()
        lines = orig.decode().split("\n")
        assert lines[line - 1].count(old) == 1, mid
        lines[line - 1] = lines[line - 1].replace(old, new)
        text = "\n".join(lines)
        compile(text, rel, "exec")
        files = [f + ".py" for f in G[group]] if not a.group else a.group.split(",")
        t = time.time()
        try:
            path.write_text(text)
            for part in filter(None, (files[:2], files[2:])):  # the closest files first
                rc, out, _ = run(part, a.timeout, extra)
                if rc != 0:
                    break
        finally:
            path.write_bytes(orig)
        failed = [ln for ln in out.split("\n") if ln.startswith(("FAILED", "ERROR"))]
        res = {"id": mid, "file": rel, "line": line, "old": old, "new": new, "what": what, "rc": rc, "result": "timeout" if rc == "timeout" else "survived" if rc == 0 else
               "killed" if rc == 1 or rc == 2 else f"rc{rc}", "killed_by": failed[:2], "tests": files, "seconds": round(time.time() - t, 1), "tail": out.strip().split("\n")[-1:]}
        with open(a.out, "a") as fh:
            fh.write(json.dumps(res) + "\n")
        print(mid, res["result"], res["seconds"], (failed or [""])[0][:150], flush=True)


main()
