"""Puts mistakes into a copy of the code, one at a time, and looks whether the tests of RC10D.3A notice. Nothing here changes the repository.

    python tests/rc10d3a_mutations.py [--at-once 3] [--only 3,7] [--work DIR]

A mistake that nothing notices is a finding about the tests. It is no proof that the code is right."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
A, JS, WALK = "backend/airag", "frontend/static/js", "walk"
AUTH, POLICY, RESTORED, BROKER = f"{A}/auth/service.py", f"{A}/ops/policy.py", f"{A}/ops/restored.py", f"{A}/workers/broker.py"
# what is wrong, file, what is replaced, by what, tests: test_rc10d3a_*.py, or the walk in the browser
MUTATIONS: list[tuple[str, str, str, str, str]] = [
    # who waits after a restore
    ("nobody waits on a fresh machine", RESTORED, "            policy.hold_sign_in(new)\n", "", "recovery"),
    ("only administrators wait", POLICY, 'conn.execute("SELECT id, password_hash FROM users").fetchall()])', 'conn.execute("SELECT id, password_hash FROM users WHERE is_admin = 1").fetchall()])', "recovery"),
    ("a waiting password works", AUTH, "        if passwords.held(row[\"password_hash\"]):\n            audit(", "        if False:\n            audit(", "recovery"),
    ("an account with the same name counts as the same one", POLICY, "        p = here.get(uid)\n", "        p = here.get(uid) or next((r for r in here.values() if r[0] == name.lower()), None)\n", "recovery"),
    ("damaged accounts are believed", POLICY, 'undamaged = str(old.execute("PRAGMA integrity_check(users)").fetchone()[0]) == "ok"', "undamaged = True", "recovery"),
    ("a present password that waits itself is good enough", POLICY, "passwords.readable(p[1]) and not passwords.held(p[1])", "passwords.readable(p[1])", "recovery"),
    ("a restore brings the earlier password back", POLICY, "put_in = p[1] if good else passwords.hold(mine)\n        elif not undamaged", "put_in = mine if good else passwords.hold(mine)\n        elif not undamaged", "recovery"),
    ("undoing does not ask what was put in place", POLICY, "began = began_with(base) if undone else None", "began = None", "recovery"),
    ("undoing brings a password back that was changed since", POLICY, "(began.get(uid) == _print(p[1]) if p is not None else", "(True if p is not None else", "recovery"),
    ("an account that was deleted since comes back when a restore is undone", POLICY, "else uid not in began and name.lower() not in names)", "else True)", "recovery"),
    ("after a restore by an older version the later time decides", POLICY, "put_in = mine if p is not None and p[1] == mine else passwords.hold(p[1] if good and p[2] >= at else mine)", "put_in = p[1] if good and p[2] >= at else mine", "recovery"),
    ("a deleted account whose name is taken comes back", RESTORED, 'after["users"][name] = after["users"][name] | {"disabled": True}', "pass", "recovery"),
    ("what a restore has put in place is not written down", RESTORED, ' | {"sign_in": policy.prints(new)}', "", "recovery"),
    ("reconciling confirms the passwords too", f"{A}/ops/reconcile.py", '        c.execute("DELETE FROM settings WHERE key = ?", (policy.HOLD,))\n',
     '        c.execute("DELETE FROM settings WHERE key = ?", (policy.HOLD,))\n        c.execute("UPDATE users SET password_hash = replace(password_hash, \'held$\', \'\')")\n', "recovery"),
    ("confirming releases the reconciliation too", AUTH, '                done.append(row["username"])\n', '                done.append(row["username"])\n                c.execute("DELETE FROM settings WHERE key = \'recovery_hold\'")\n', "recovery"),
    ("confirming lets a disabled account in", AUTH, '"UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?", (passwords.released(', '"UPDATE users SET disabled = 0, password_hash = ?, updated_at = ? WHERE id = ?", (passwords.released(', "recovery"),
    ("all are confirmed without a question", f"{A}/cli.py", 'if not _sure(args, f"Let these', 'if False and not _sure(args, f"Let these', "recovery"),
    ("the command does not say that somebody waits", f"{A}/cli.py", 'if waits := info["sign_in_waits"]:', "if waits := []:", "recovery"),
    # signing in and sessions
    ("an account is not looked at again before a session is made", AUTH, "            if u is None or u[\"disabled\"] or u[\"password_hash\"] != row[\"password_hash\"]:\n                return None", "            if False:\n                return None", "sign_in"),
    ("a disabled account gets a session", AUTH, 'u["disabled"] or u["password_hash"] != row', 'u["password_hash"] != row', "sign_in"),
    ("the session that the browser had stays", AUTH, "            if instead_of:\n", "            if False:\n", "sign_in"),
    ("one's own change of the password wins over a reset", AUTH, 'if still is None or still["disabled"] or still["password_hash"] != row["password_hash"]:', "if False:", "sign_in"),
    ("a clock that was set back keeps sessions alive", AUTH, "or ahead or row", "or row", "sign_in"),
    ("an address is stopped for failing often with one name", f"{A}/auth/ratelimit.py", "                seen[thing] = t\n", '                seen[f"{thing}{t}"] = t\n', "sign_in"),
    ("an address is never stopped", f"{A}/auth/ratelimit.py", "return len(self._prune(key, time.monotonic())) >= self.limit", "return False", "sign_in"),
    ("a right password forgives every name", f"{A}/api/routes_auth.py", 'ctx.login_limiter.reset(f"ip:{ip}", uname)', 'ctx.login_limiter._seen.clear()', "sign_in"),
    ("asking about a name leaves something behind", f"{A}/auth/ratelimit.py", "            return deque()\n", "            q = self._events[key] = deque()\n            return q\n", "sign_in"),
    ("a large body is read from anybody", f"{A}/api/middleware.py", "if (large or b\"transfer-encoding\" in headers) and not await", "if False and not await", "sign_in"),
    ("who waits is told so without the right password", AUTH, 'return row if verify_password(password, passwords.released(row["password_hash"])) and not row["disabled"] else None', 'return row if (verify_password(password, passwords.released(row["password_hash"])) or passwords.held(row["password_hash"])) and not row["disabled"] else None', "recovery"),
    ("a page of somebody else goes on", f"{A}/api/deps.py", "if page and page != session.user.id:", "if False:", "sign_in"),
    # accounts
    ("the last administrator can be lost", AUTH, '            raise LastAdministrator(f"', '            LastAdministrator(f"', "accounts"),
    ("an administrator who waits counts as one", AUTH, 'return not row["disabled"] and not passwords.held(row["password_hash"]) and', 'return not row["disabled"] and', "accounts"),
    ("an account is removed with everything it owns", AUTH, "if own and transfer_to is None:", "if False:", "accounts"),
    ("an account that is not disabled is removed", AUTH, '            if not row["disabled"]:\n                raise AuthError(f"{name} is not', '            if False:\n                raise AuthError(f"{name} is not', "accounts"),
    ("an account whose work goes on is removed", AUTH, "if any(c.execute(f\"{sql} LIMIT 1\", (uid,)).fetchone() for sql in UNFINISHED.values()):", "if False:", "accounts"),
    ("only projects are transferred", AUTH, "                for t in own:\n", '                for t in [x for x in own if x == "projects"]:\n', "accounts"),
    ("anybody pushes with the credential of the server", AUTH, '(bool(row["is_admin"]) or user_id in self._pushers())', "True", "accounts"),
    ("a permission is asked for only at the start of a push", f"{A}/gitops/service.py", "            permitted()\n", "", "accounts: withdrawn"),
    ("an evaluation goes on without the rights for it", f"{A}/core/context.py", "WHERE u.is_admin = 0 AND u.disabled = 0 AND e.status", "WHERE 0 AND e.status", "accounts"),
    ("the command line leaves no trace", AUTH, 'audit(self.db, by, "admin_granted" if is_admin', '(lambda *a, **k: None)(self.db, by, "admin_granted" if is_admin', "accounts"),
    # workers
    ("a worker that was revoked while it waited gets the question", BROKER, "            if not self._let_in(c, w.id):\n                return None", "            if False:\n                return None", "workers"),
    ("what a revoked worker sends is taken", BROKER, "        if not self._let_in(c, w.id):\n            raise JobConflict", "        if False:\n            raise JobConflict", "workers"),
    ("a quiet worker is not revoked with its enrollment", BROKER, "WHERE enrollment_id = ? AND status IN ('active','stale')\"", "WHERE enrollment_id = ? AND status = 'active'\"", "workers: quiet"),
    ("coming back undoes a revocation", BROKER, "            if not self._let_in(self.db.conn, r[\"id\"]):\n", "            if False:\n", "workers: coming_back"),
    ("the tokens of a former administrator last", AUTH, "            withdrawn = 0 if is_admin else self._withdraw_workers(c, row[\"id\"])\n", "            withdrawn = 0\n", "workers"),
    ("a clock that was set back keeps workers", BROKER, 'if r["registered_at"] > t + AHEAD_S:', "if False:", "workers"),
    ("the main port reads what an unknown worker sends", f"{A}/api/app.py", "    if ctx.settings.worker_api_on_main:\n        app.add_middleware(KnownBefore", "    if False:\n        app.add_middleware(KnownBefore", "workers"),
    # the page
    ("the drafts of the one before stay in the tab", f"{JS}/app.js", "  sessionStorage.clear();\n", "", WALK),
    ("an open dialog stays when the session ends", f"{JS}/app.js", '["view", "modal-root", "toasts"', '["view", "toasts"', WALK),
    ("signing out that failed looks as if it had worked", f"{JS}/app.js", "    if (e.status !== 401) {\n      const again", "    if (false) {\n      const again", WALK),
    ("a page does not say whose it is", f"{JS}/api.js", '...(userId ? { "X-AIRAG-User": userId } : {}), ', "", WALK),
    ("a server in trouble is called a wrong password", f"{JS}/app.js", "That is not about your password: the server is in trouble.", "This name and this password do not go together.", WALK),
]


def trial(n: int, work: Path) -> tuple[int, str, str, float]:
    _, file, old, new, tests = MUTATIONS[n]
    there, start = work / f"m{n}", time.monotonic()
    shutil.copytree(ROOT, there, symlinks=True, ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", "node_modules", ".pytest_cache"))
    try:
        p = there / file
        text = p.read_text(encoding="utf-8")
        if text.count(old) != 1 or old == new:
            return n, "NOT APPLIED", f"found {text.count(old)} times", 0.0
        p.write_text(text.replace(old, new), encoding="utf-8")
        name, _, only = tests.partition(": ")
        which = ["tests/e2e/test_browser.py", "-k", "two_people"] if name == WALK else [f"tests/integration/test_rc10d3a_{name}.py", *(["-k", only] if only else [])]
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--basetemp", str(work / f"t{n}"), *which], cwd=there, capture_output=True, text=True, check=False)
        failed = [x.split("::")[1].split(" ")[0] for x in r.stdout.splitlines() if x.startswith("FAILED")]
        if name == WALK:
            failed = [x[10:90] for x in r.stdout.splitlines() if x.startswith("E") and "  FAIL " in x] or failed
        return n, "noticed" if r.returncode == 1 and failed else "NOT NOTICED", ", ".join(failed) or r.stdout[-300:], time.monotonic() - start
    finally:
        shutil.rmtree(there, ignore_errors=True)
        shutil.rmtree(work / f"t{n}", ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--at-once", type=int, default=3)
    ap.add_argument("--only", default="")
    ap.add_argument("--work", type=Path)
    args = ap.parse_args()
    if args.work:
        args.work.mkdir(parents=True, exist_ok=True)
    which = [int(x) for x in args.only.split(",")] if args.only else list(range(len(MUTATIONS)))
    bad = 0
    with tempfile.TemporaryDirectory(dir=args.work) as tmp, ThreadPoolExecutor(args.at_once) as pool:
        for n, result, detail, seconds in pool.map(lambda n: trial(n, Path(tmp)), which):
            bad += result != "noticed"
            print(f"{n:2} {result}: {MUTATIONS[n][0]} ({seconds:.0f} s): {detail}", flush=True)
    print(f"{len(which) - bad} of {len(which)} noticed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
