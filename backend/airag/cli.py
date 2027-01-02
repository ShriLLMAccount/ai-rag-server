"""Command-line administration: ``airag <command>``.

There is deliberately no web-based first-run setup: the first administrator
is created from the server's shell, so nobody on the network can claim it.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import getpass
import json
import logging
import os
import signal
import sqlite3
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import __version__
from .config import CONNECTIONS, ConfigError, load_settings, unknown_variables, validate_settings
from .db.migrate import MigrationError

log = logging.getLogger("airag.cli")


def _read_password(args: argparse.Namespace) -> str:
    if getattr(args, "password_stdin", False):
        return sys.stdin.readline().rstrip("\n")
    pw = getpass.getpass("Password: ")
    if pw != getpass.getpass("Repeat password: "):
        raise SystemExit("passwords do not match")
    return pw


def _show(value: Any) -> None:
    print(json.dumps(value, indent=2, default=str))


@contextlib.contextmanager
def _ctx(args: argparse.Namespace, *, create: bool = False) -> Iterator[Any]:
    """The application for one command. Only ``serve``, ``upgrade`` and (with ``create``) the first user make or change a database."""
    from .core.audit import last_attempt
    from .core.context import build_context
    from .ops import datadir, upgrade

    s = load_settings(config_file=args.config)
    if not create and not s.db_path.is_file() and not (s.data_dir / datadir.JOURNAL).exists():
        raise datadir.DataDirError(f"there is no installation in {s.data_dir}. Check AIRAG_DATA_DIR and --config; a new installation begins"
                                   " with: airag user create --admin <name>")
    s.ensure_dirs()
    datadir.finish_interrupted_restore(s.data_dir)
    st = upgrade.inspect(s)
    if st["state"] == "pending":
        raise datadir.DataDirError(f"the data is from an older version (database schema {st['schema']}, needed: {st['newest']})."
                                   " Run airag upgrade, or start the server, which does the same")
    if st["state"] != "current":
        upgrade.bring_up_to_date(s)
    with datadir.use(s.data_dir):
        ctx = build_context(s)
        ctx.providers.costs.holder = f"cli:{os.getpid()}"  # a restart of the server does not end what this command has sent
        try:
            yield ctx
        finally:
            last_attempt(ctx.db)
            ctx.db.close()


def cmd_serve(args: argparse.Namespace) -> int:
    from .core.logging import setup_logging
    from .ops import storage

    settings = load_settings(config_file=args.config)
    setup_logging(settings.log_level, settings.log_json,
                  settings.log_file or "", settings.log_retention_days)
    for w in validate_settings(settings):
        print(f"WARNING: {w}", file=sys.stderr)
    for name in unknown_variables():
        print(f"WARNING: unknown setting {name} is ignored", file=sys.stderr)
    while True:
        held: list[Any] = []
        try:
            return _serve(settings, args, held)
        except Exception as exc:
            why = storage.exhausted(settings.data_dir, exc)
            if not why:
                raise
            log.error("the start failed: %s: %s", type(exc).__name__, exc)
        finally:
            for lock in reversed(held):
                lock.release()
        # Without the locks: whoever makes room with a command of AIRAG needs them.
        if not storage.wait_for_room(settings, why):
            return 0
        log.warning("there is room again: starting")


def _serve(settings: Any, args: argparse.Namespace, held: list[Any]) -> int:
    """``held``: locks that the caller releases when this ends, however it ends."""
    import uvicorn

    from .api.app import create_app, create_worker_app
    from .core.context import build_context
    from .ops import datadir, upgrade

    if reason := datadir.not_writable(settings.data_dir):
        raise datadir.DataDirError(reason)
    settings.ensure_dirs()
    # Held until the process ends. First of all: a second server would mark the work of the first one as interrupted.
    held.append(datadir.server(settings.data_dir, wait_s=5.0))
    datadir.finish_interrupted_restore(settings.data_dir)
    upgrade.bring_up_to_date(settings)
    held.append(datadir.use(settings.data_dir))
    ctx = build_context(settings)
    try:
        _tidy(ctx)
    except BaseException:
        ctx.db.close()
        raise
    if ctx.auth.user_count() == 0:
        print("WARNING: no users exist yet. Create one with: airag user create --admin <name>", file=sys.stderr)
    app = create_app(ctx, manage_lifecycle=False)
    worker_app = create_worker_app(ctx)

    async def main() -> None:
        try:
            await ctx.startup()
        except BaseException:
            try:
                await ctx.shutdown()
            except Exception:
                log.exception("closing after a start that failed")
            raise
        common = {"log_config": None, "proxy_headers": bool(settings.trusted_proxies),
                  "forwarded_allow_ips": ",".join(settings.trusted_proxies) or None,
                  "server_header": False, "date_header": False, "timeout_graceful_shutdown": 10}
        servers = [uvicorn.Server(uvicorn.Config(app, host=settings.host, port=settings.port, **common))]
        if not args.no_worker_api:
            servers.append(uvicorn.Server(uvicorn.Config(worker_app, host=settings.worker_host,
                                                         port=settings.worker_port, **common)))
        for s in servers:
            s.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        loop = asyncio.get_running_loop()

        def stop() -> None:
            for s in servers:
                s.should_exit = True

        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop)
        try:
            await asyncio.gather(*(s.serve() for s in servers))
        finally:
            await ctx.shutdown()

    asyncio.run(main())
    return 0


def _tidy(ctx: Any) -> None:
    """At the start of the server: remove what interrupted operations left behind."""
    from .ops import datadir

    ctx.auth.purge_expired()
    ctx.tidy()
    datadir.note_state(ctx.settings.data_dir, last_start={"at": time.time(), "app_version": __version__})


def _when(t: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else "-"


def _sure(args: argparse.Namespace, question: str) -> bool:
    """Nobody is there to answer in a script or a timer; then only ``--yes`` counts."""
    return args.yes or (sys.stdin.isatty() and input(f"{question} Type yes: ").strip().lower() == "yes")


def _rights(a: dict[str, Any]) -> str:
    """What somebody gets who signs in with this account."""
    rights = ["administrator: providers, costs, workers and backups"] if a["is_admin"] else ["may push with the git credential of the server"] if a["may_push"] else []
    return "; ".join([*rights, *(["disabled, and stays so"] if a["disabled"] else []), *(["its password came back damaged: set a new one"] if a["unreadable"] else [])]) or "its own projects only"


def _confirm_sign_in(ctx: Any, args: argparse.Namespace) -> int:
    from .core import resources

    waits = ctx.auth.waiting()
    if not waits and not args.username:
        print("no account waits for a confirmation")
        return 0
    if not args.username and not args.all:
        print("These accounts came back with a restore, with the password of the backup. Nobody can tell whether it was changed since because somebody else knew it. Until you confirm it, or set"
              " a new one, it lets nobody in:\n")
        for a in waits:
            print(f"  {a['username']}\t{_rights(a)}")
        print(f"\nThe password is still the right one: {resources.here('user confirm NAME')}   (several names, or --all)"
              f"\nYou are not sure:                    {resources.here('user set-password NAME')}"
              "\nThis has nothing to do with providers and costs. What waits there is released with: " + resources.here("reconcile"))
        return 0
    if args.all:
        names = [a["username"] for a in waits if not a["disabled"] and not a["unreadable"]]
        left = [a["username"] for a in waits if a["username"] not in names]
        for a in waits:
            if a["username"] in names:
                print(f"  {a['username']}\t{_rights(a)}")
        if left:
            print(f"left out, because they are disabled or damaged: {', '.join(left)}")
        if not names:
            return 1
        if not _sure(args, f"Let these {len(names)} account(s) sign in with the password of the backup?"):
            print("nothing was changed. To confirm all of them without a question: --all --yes", file=sys.stderr)
            return 3
    else:
        names = args.username
    done = ctx.auth.confirm(names)
    print(f"confirmed: {', '.join(done)}. They can sign in with the password of the backup")
    if off := [a["username"] for a in waits if a["username"] in done and a["disabled"]]:
        print(f"still disabled: {', '.join(off)}")
    if rest := ctx.auth.waiting():
        print(f"{len(rest)} account(s) still wait")
    return 0


def cmd_user(args: argparse.Namespace) -> int:
    from .auth.passwords import PasswordPolicyError
    from .auth.service import AuthError, LastAdministrator
    from .core import resources

    cmd = args.user_cmd
    try:
        with _ctx(args, create=cmd == "create") as ctx:
            auth = ctx.auth
            if cmd == "create":
                u = auth.create_user(args.username, _read_password(args), is_admin=args.admin)
                print(f"created user {u.username} (admin={u.is_admin})")
            elif cmd == "set-password":
                auth.set_password(args.username, _read_password(args))
                print("password updated; existing sessions revoked")
                if any(a["disabled"] for a in auth.accounts() if a["username"].lower() == args.username.strip().lower()):
                    print(f"the account is still disabled. To let them in: {resources.here('user enable')} {args.username}")
            elif cmd in ("disable", "enable"):
                auth.set_disabled(args.username, cmd == "disable", **({"force": args.force} if cmd == "disable" else {}))
                print(f"user {args.username} {cmd}d" + ("; a server that runs ends the work of this account within a few seconds" if cmd == "disable" else ""))
                if cmd == "enable" and any(a["username"].lower() == args.username.strip().lower() for a in auth.waiting()):
                    print(f"its password still waits for a confirmation after a restore: {resources.here('user confirm')} {args.username}, or {resources.here('user set-password')} {args.username}")
            elif cmd in ("grant-admin", "revoke-admin"):
                auth.set_admin(args.username, cmd == "grant-admin", **({"force": args.force} if cmd == "revoke-admin" else {}))
                print(f"{args.username} is {'an administrator now' if cmd == 'grant-admin' else 'no administrator any more'}; this counts from the next request on")
            elif cmd in ("allow-push", "deny-push"):
                auth.set_push(args.username, cmd == "allow-push")
                print(f"{args.username} {'may push with the git credential of the server now' if cmd == 'allow-push' else 'may not push any more, unless as an administrator'}")
            elif cmd == "confirm":
                return _confirm_sign_in(ctx, args)
            elif cmd == "sessions":
                for x in auth.sessions(args.username):
                    print(f"{x['id']}\tsince {_when(x['created_at'])}\tlast used {_when(x['last_seen_at'])}\t{ascii(x['client_ip'])[1:-1]}\t{ascii(x['user_agent'])[1:-1][:80]}")
            elif cmd == "end-sessions":
                if bool(args.username) == args.everybody or (args.session and args.everybody):
                    raise AuthError("name one account, or say --everybody")
                print(f"{auth.end_sessions(args.username, session=args.session)} session(s) ended")
            elif cmd == "remove":
                name, own = args.username, auth.belongings(args.username)
                if own and args.transfer_to:
                    print(f"{args.transfer_to} gets, and can read from then on: {', '.join(f'{n} {t}' for t, n in own.items())}")
                if not _sure(args, f"Remove the account {name} for good?"):
                    print("nothing was changed. To remove it without a question: --yes", file=sys.stderr)
                    return 3
                auth.remove(name, transfer_to=args.transfer_to)
                print(f"removed {name}. What the audit log says about it stays")
            elif cmd == "list":
                for a in auth.accounts():
                    more = [x for x, there in (("push=True", a["may_push"] and not a["is_admin"]), ("sign-in=waits for a confirmation", a["waits"]), ("password=damaged", a["unreadable"])) if there]
                    print("\t".join([a["username"], f"admin={a['is_admin']}", f"disabled={a['disabled']}", *more]))
    except LastAdministrator as exc:
        print(f"error: {exc}. Make another one first: {resources.here('user grant-admin NAME')}. To do it all the same: --force", file=sys.stderr)
        return 1
    except (AuthError, PasswordPolicyError) as exc:
        print(f"error: {str(exc).replace('airag user', resources.here('user'))}", file=sys.stderr)
        return 1
    return 0


def cmd_worker_token(args: argparse.Namespace) -> int:
    from .core.audit import audit

    try:
        with _ctx(args) as ctx:
            if args.wt_cmd == "create":
                token, info = ctx.broker.create_enrollment(args.pool, label=args.label, ttl_hours=args.ttl_hours,
                                                           max_uses=args.max_uses, created_by="cli")
                audit(ctx.db, "cli", "worker_enrollment_created", "pool", args.pool, enrollment=info["id"], ttl_hours=args.ttl_hours, max_uses=args.max_uses)
                print(json.dumps({**info, "token": token}, indent=2))
                print("Store the token as a notebook secret. It is shown only once.", file=sys.stderr)
            elif args.wt_cmd == "revoke":
                done = ctx.broker.revoke_enrollment(args.enrollment_id)
                audit(ctx.db, "cli", "worker_enrollment_revoked", "enrollment", args.enrollment_id)
                print("revoked" if done else "not found / already revoked")
            elif args.wt_cmd == "list":
                for r in ctx.db.query("SELECT id, pool_id, label, expires_at, uses, max_uses, revoked_at"
                                      " FROM worker_enrollments ORDER BY created_at DESC"):
                    print(json.dumps(dict(r)))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_check_config(args: argparse.Namespace) -> int:
    try:
        s = load_settings(config_file=args.config)
        warnings = validate_settings(s)
        if s.providers_file:
            from .providers.registry import file_entries

            warnings += [f"provider {p['id']}: {why}" for p, _, why in file_entries(s.providers_file) if why]
    except (ConfigError, OSError) as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    for w in [*warnings, *(f"unknown setting {n} is ignored" for n in unknown_variables())]:
        print(f"WARNING: {w}")
    print(f"ok: data_dir={s.data_dir} ui={s.host}:{s.port} worker_api={s.worker_host}:{s.worker_port}"
          f" sandbox={s.sandbox.backend} embedder={s.retrieval.embedder}")
    return 0


def cmd_upgrade(args: argparse.Namespace) -> int:
    from .ops import datadir, upgrade

    s = load_settings(config_file=args.config)
    if not s.db_path.is_file() and not (s.data_dir / datadir.JOURNAL).exists():
        if args.cmd == "upgrade":
            raise datadir.DataDirError(f"there is no installation in {s.data_dir}; nothing to upgrade")
        s.ensure_dirs()  # ``migrate`` has always created a new database
    if getattr(args, "dry_run", False):
        found = upgrade.rehearse(s, accept_incomplete=args.accept_incomplete_backup)
        _show(found)
        for p in found.get("lacking") or []:
            print(f"ACCEPTED: the backup before the upgrade will be incomplete: {p}", file=sys.stderr)
        for pid, why in (found.get("providers") or {}).items():
            print(f"NOTE: provider {pid}: {why}", file=sys.stderr)
        return 0
    datadir.finish_interrupted_restore(s.data_dir)
    st = upgrade.bring_up_to_date(s, accept_incomplete=getattr(args, "accept_incomplete_backup", False))
    print(f"applied: {st['applied'] or 'none'}; schema version {st['schema']}")
    if st.get("backup"):
        print(f"the state before the upgrade is in {st['backup']}")
    for p in st.get("cannot_be_brought_back") or []:
        print(f"WARNING: you have accepted that this cannot be brought back from it: {p}", file=sys.stderr)
    for pid, why in _not_as_stored(s).items():
        print(f"NOTE: provider {pid}: {why}", file=sys.stderr)
    return 0


def cmd_reconcile(args: argparse.Namespace) -> int:
    from .ops import reconcile

    with _ctx(args) as ctx:
        if args.confirm:
            done = reconcile.confirm(ctx, spent_today=args.spent_today, spent_month=args.spent_month, requests_today=args.requests_today)
            for line in done["noted"]:
                print(f"noted: {line}")
            print(f"reconciled. In force now: {ctx.connections.to_dict()['label']}" if done["was_held"] else "noted; nothing was waiting for a reconciliation")
            return 0
        found = reconcile.report(ctx)
        if args.json:
            _show(found)
            return 0
        if not found["held"]:
            print("nothing is waiting for a reconciliation")
            return 0
        print("Nothing leaves your own network at present, because")
        for why in found["held"]["why"]:
            print(f"  - {why}")
        print("\nWhat this installation knows (days and months in UTC). Compare it with your accounts there:")
        for line in found["lines"]:
            print(f"  {line}")
        if not found["lines"]:
            print("  no provider or search service outside your network is set up")
        print("\nWhat was used in the meantime can be added, for example: --spent-today NAME=1.50 --spent-month NAME=20 --requests-today NAME=40"
              "\nCorrect what should not be allowed any more under Admin, Providers. When everything is right: airag reconcile --confirm")
    return 0


def _not_as_stored(s: Any) -> dict[str, str]:
    from .db import Database
    from .providers.registry import not_as_stored

    db = Database(s.db_path)
    try:
        return not_as_stored(db.conn)
    finally:
        db.close()


def cmd_preflight(args: argparse.Namespace) -> int:
    from .ops import checks

    found = checks.preflight(load_settings(config_file=args.config))
    if args.json:
        _show(found)
    else:
        for c in found:
            print(f"{c['status']:4}  {c['name']}: {c['message']}")
    return 1 if any(c["status"] == checks.FAIL for c in found) else 0


def cmd_diagnostics(args: argparse.Namespace) -> int:
    from .ops import checks

    lines: Any = sys.stdin if args.log == "-" else ()
    if args.log and args.log != "-":
        with open(args.log, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    _show(checks.diagnostics(load_settings(config_file=args.config), lines))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    from .core import resources
    from .ops import datadir
    from .providers import costs
    from .providers.registry import not_as_stored

    with _ctx(args) as ctx:
        state, notes = datadir.read_state(ctx.settings.data_dir), not_as_stored(ctx.db.conn)
        out = {
            "version": __version__,
            "server_running": datadir.server_runs(ctx.settings.data_dir),
            "connections": ctx.connections.mode(),
            "integrity": ctx.db.integrity_check(),
            "storage": resources.storage_usage(ctx.settings.data_dir),
            "providers": [{"id": c.id, "kind": c.kind, "enabled": c.enabled, "approved": c.approved_classifications, "costs": costs.rule_of(c),
                           **({"note": notes[c.id]} if c.id in notes else {})} for c in ctx.providers.list_configs()],
            "workers": {r["status"]: r["n"] for r in ctx.db.query(
                "SELECT status, COUNT(*) AS n FROM workers GROUP BY status")},
            "jobs": {r["status"]: r["n"] for r in ctx.db.query(
                "SELECT status, COUNT(*) AS n FROM inference_jobs GROUP BY status")},
            **{k: state.get(k) for k in ("last_backup", "last_restore", "last_upgrade")},
        }
        _show(out)
    return 0


def cmd_provider_check(args: argparse.Namespace) -> int:
    from .providers.diagnostics import diagnose, format_report, summarize

    async def run(ctx: Any) -> int:
        cfg = ctx.providers.get_config(args.provider_id)
        provider = ctx.providers.get(args.provider_id) if cfg is not None else None
        if cfg is None or provider is None:
            print(f"error: no provider {args.provider_id!r}", file=sys.stderr)
            return 2
        try:
            steps = await diagnose(provider, model=args.model, generate=args.generate, embed_model=args.embed_model,
                                   timeout_s=args.timeout)
        finally:
            await ctx.providers.aclose()
        if args.json:
            print(json.dumps({"steps": [s.to_dict() for s in steps], "summary": summarize(steps)}, indent=2))
        else:
            print(format_report(steps))
        sm = summarize(steps)
        return 1 if sm["failed"] or (args.generate and not sm["inference_verified"]) else 0

    with _ctx(args) as ctx:
        return asyncio.run(run(ctx))


def cmd_connections(args: argparse.Namespace) -> int:
    """Show or choose where the application may connect to. A running server follows at once."""
    from .core.audit import audit

    with _ctx(args) as ctx:
        if args.mode:
            ctx.connections.choose(args.mode)
            audit(ctx.db, "cli", "connections_changed", "settings", "connections", mode=args.mode, in_force=ctx.connections.mode())
        c = ctx.connections.to_dict()
        print(f"{c['mode']}: {c['label']}")
        if c["mode"] != c["chosen"]:
            print(f"  chosen: {c['chosen']}; the configuration (connections, AIRAG_CONNECTIONS) demands {c['configured']}")
    return 0


def cmd_try(args: argparse.Namespace) -> int:
    from .db import Database
    from .ops import trial
    from .providers import costs

    with _ctx(args) as ctx:
        get = ctx.providers.get_config
        chat, embedder = get(args.provider_id), get(args.embed_provider or args.provider_id) if args.embed_model else None
        for name, cfg in ((args.provider_id, chat), *(((args.embed_provider or args.provider_id, embedder),) if args.embed_model else ())):
            if cfg is None:
                print(f"error: no provider {name!r}. Add it first: Admin > Providers", file=sys.stderr)
                return 2
            if cfg.kind in ("batch_export", "worker_pool"):
                print(f"error: {name} makes no direct requests. See docs/rc8/BATCH_WORKFLOW.md", file=sys.stderr)
                return 2
            if why := ctx.providers.stopped(cfg):
                print(f"error: nothing is sent to {name}: {why}. Look at your account there, and confirm that under Admin, Costs", file=sys.stderr)
                return 2
            if why := ctx.providers.no_connection(cfg) or (costs.UNDECIDED if costs.rule_of(cfg) == "undecided" else ""):
                print(f"error: nothing is sent to {name}: {why}", file=sys.stderr)
                return 2
        outside = {c.display_name or c.id: c for c in (chat, embedder) if c is not None and c.locality != "local"}
        if outside and not args.yes:
            n = trial.amount(bool(args.embed_model), args.agent)
            print(f"This would send up to {n['requests']} requests with up to {n['characters']} characters to "
                  + " and ".join(f"{k} ({c.locality})" for k, c in outside.items())
                  + ".\nThey contain only the invented sample project. They may count against a quota or cost money, depending on your account and"
                    " the model.\nRun this again with --yes to do it.")
            return 3
        settings = replace(ctx.settings, connections=ctx.connections.mode())
        used, made = {c.id: int(ctx.providers.usage_today(c.id)["requests"]) for c in (chat, embedder) if c is not None}, dict[str, int]()
        charged: dict[str, str] = {}
        names = [x for c in ctx.providers.list_configs() for x in (c.id, c.display_name)]

    ledger = costs.CostLedger(Database(settings.db_path), holder=f"cli:{os.getpid()}", purpose="trial")

    async def run() -> dict[str, Any]:
        # Ended from outside (kill, a closed terminal), it cleans up and counts its requests as after Ctrl+C.
        task, loop = asyncio.current_task(), asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGHUP):
            with contextlib.suppress(NotImplementedError, RuntimeError, ValueError):  # only the main thread can do this
                loop.add_signal_handler(sig, task.cancel)  # type: ignore[union-attr]
        return await trial.run(settings, chat, args.model or "", embedder, args.embed_model or "", grounding=args.grounding, agent=args.agent,
                               prefixes=(args.doc_prefix, args.query_prefix), used=used, made=made, charged=charged, ledger=ledger,
                               say=lambda s: print(s, flush=True))

    try:
        report = asyncio.run(run())
    except (asyncio.CancelledError, KeyboardInterrupt):
        print("\nStopped. Nothing of the trial is left; what it had sent is counted", file=sys.stderr)
        return 1
    finally:
        ledger.recover_on_startup()  # what was on its way when it ended
        ledger.db.close()
        with _ctx(args) as ctx:  # they went to the same account as those of the installation
            for pid, n in made.items():
                if (cfg := ctx.providers.get_config(pid)) is not None and cfg.kind != "simulated":
                    ctx.providers.add_requests(pid, n)
                    if pid in charged:
                        ctx.providers.checks.note_charge(cfg, charged[pid])
                        print(f"\n{pid} is stopped: {charged[pid]}. Look at your account there", file=sys.stderr)
    v = report["verdict"]
    print(f"\nEverything works together: {'yes' if v['works'] else 'NO'}"
          f"\nRight file among the sources: {v['sources']}\nRight answers: {v['answers']} (a matter of the model, not of the application)")
    if report["simulated"]:
        print("This was the simulated provider. No model was involved.")
    if args.report:
        clean = trial.private_free(report, names)
        text = json.dumps(clean, indent=2) if args.report.endswith(".json") else trial.to_markdown(clean)
        if args.report == "-":
            print("\n" + text)
        else:
            Path(args.report).write_text(text + "\n", encoding="utf-8")
            print(f"Report without names and addresses: {args.report}")
    return 0 if v["works"] else 1


def _incomplete(info: dict[str, Any]) -> str:
    return (f"INCOMPLETE: the archive itself is undamaged, but {info['missing']} file(s) or workspace(s) that the database knows are missing in it, and {info['damaged']}"
            " uploaded file(s) are not what was uploaded. They were missing or damaged on the disk when it was made; an older backup may have them")


def _names(accounts: list[dict[str, Any]], most: int = 10) -> str:
    said = [ascii(a["username"])[1:-1] + (" (administrator)" if a["is_admin"] else "") + (" (disabled)" if a["disabled"] else "") for a in accounts]
    return ", ".join(said[:most]) + (f" and {len(said) - most} more" if len(said) > most else "")


def _say_what_was_kept(info: dict[str, Any]) -> None:
    from .core import resources
    from .ops import checks

    if waits := info["sign_in_waits"]:
        print(f"  SIGN-IN WAITS: {len(waits)} account(s) came back with the password of the backup, and nobody can tell whether it is still good. Until you have said so, it lets nobody in:"
              f" {_names(waits)}\n    Look who they are: {resources.here('user confirm')}\n    Let them in with that password: {resources.here('user confirm NAME')}"
              f"\n    Give a new password instead: {resources.here('user set-password NAME')}")
    for r in info["revived"]:
        print(f"  attention: {ascii(r)[1:-1]}")
    for r in info["carried_over"]:
        print(f"  kept from the present data: {ascii(r.replace('airag user', resources.here('user')))[1:-1]}")
    if info["held"]:
        print("  NOT CONNECTED: nothing leaves your own network until you have said what was used in the meantime: " + checks.command("reconcile", "reconcile"))
        for why in info["held"]:
            print(f"    because {ascii(why)[1:-1]}")


def cmd_backup(args: argparse.Namespace) -> int:
    from .ops import backup, checks, datadir

    s = load_settings(config_file=args.config)
    if args.backup_cmd == "create":
        datadir.finish_interrupted_restore(s.data_dir)
        info = backup.run_backup(s, Path(args.output) if args.output else None, include_workspaces=not args.no_workspaces,
                                 name="airag-before-upgrade" if args.before_upgrade else "airag-backup")
        if args.json:
            _show(info)
            return 0
        print(f"backup written: {info['path']}")
        print(f"  {info['files']} files, {info['data_bytes']} bytes, compressed to {info['bytes']} bytes in {info['seconds']} s; verified in"
              f" {info['verify_seconds']} s\n  sha256 {info['sha256']}")
        if not info["point_in_time"]:
            print(f"  note: {info['changed_count']} file(s) were changed while the backup ran, so files and database may be some seconds"
                  " apart. For an exact state, make the backup while the application is stopped or idle", file=sys.stderr)
        if info["missing"] or info["damaged"]:
            print(f"  {_incomplete(info)}", file=sys.stderr)
        for p in info["problems"][:10]:
            print(f"  note: {ascii(p)[1:-1]}", file=sys.stderr)
        if info["credential_like_files"]:
            print(f"  note: {info['credential_like_files']} file(s) in workspaces look like credentials (.env, keys); they are in the backup",
                  file=sys.stderr)
    elif args.backup_cmd == "list":
        found = backup.list_backups(s.backups_dir)
        if args.json:
            _show(found)
        else:
            for b in found:
                seen = b["check"] or {}
                lacks = f" ({seen.get('missing', 0)} missing, {seen.get('damaged', 0)} damaged)" if b["condition"] == "incomplete" else ""
                made = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(b["created_at"])) + ("" if b["created_known"] else " (time of the file)")
                day = lambda c: time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(c["at"])) if c.get("at") else "at a time that is not known"  # noqa: E731
                if b["check"]:
                    found_then = f"{b['condition']}{lacks} when it was checked, {day(seen)}"
                elif b["changed_since_check"]:
                    found_then = f"not checked: the file has changed since its check, {day(b['earlier_check'])}"
                elif b["earlier_check"]:
                    found_then = f"not checked by this version: an older version has noted a check, {day(b['earlier_check'])}, but not of which file"
                else:
                    found_then = "not checked"
                print(f"{b['name']}\t{b['bytes']} bytes\t{b['kind']}\tmade {made}\t{found_then}")
            if not found:
                print(f"no backups in {s.backups_dir}")
            if others := backup.not_recognised(s.backups_dir):
                print(f"not recognised as backups, and never counted or deleted: {', '.join(ascii(x)[1:-1] for x in others[:10])}", file=sys.stderr)
    elif args.backup_cmd == "verify":
        scratch = s.tmp_dir if s.tmp_dir.is_dir() else None
        archive = Path(args.archive)  # one that was only carried here is not among the backups
        if not archive.is_file() and archive.name == args.archive and (s.backups_dir / archive).is_file():
            archive = s.backups_dir / archive
        ours = archive.resolve().parent == s.backups_dir.resolve()
        try:
            info = backup.verify_backup(archive, scratch=scratch)
            if args.trial_restore:
                info["trial_restore"] = backup.trial_restore(s, archive)
        except backup.BackupError as exc:
            if ours and archive.is_file():
                backup.note_failed_check(s, archive.name, exc)
            raise
        if ours:
            backup.note_check(s, archive.name, True, info=info)
        _show(info)
        if info["state"] != "healthy":
            print(_incomplete(info), file=sys.stderr)
        if info["why_not"]:
            print(f"this version cannot restore it: {info['why_not']}", file=sys.stderr)
    elif args.backup_cmd == "import":
        info = backup.import_backup(s, sys.stdin.buffer, args.name)
        print(f"{'the same file is there already' if info['was_there'] else 'imported and verified'}: {info['name']}")
        if info["name"] != args.name and not info["was_there"]:
            print(f"  note: another backup has the name {args.name}", file=sys.stderr)
    elif args.backup_cmd == "restore":
        target = Path(args.target_dir).resolve() if args.target_dir else s.data_dir
        archive = Path(args.archive)
        if not archive.is_file() and archive.name == args.archive and (target / "backups" / archive).is_file():
            archive = target / "backups" / archive
        info = backup.restore_backup(archive, target, force=args.force, dry_run=args.dry_run)
        if args.dry_run:
            _show(info)
            return 0
        print(f"restored into {target}")
        if info["previous_moved_to"]:
            print(f"  the data that was there is now in {info['previous_moved_to']};" + (
                f" it cannot be brought back with this version: {info['no_way_back']}" if info["no_way_back"] else
                f" {checks.command('undo-restore', 'backup undo-restore')} exchanges them again"))
        if info["state"] != "healthy":
            print(f"  {_incomplete(info)}")
        if info["includes_workspaces"] is False:
            print("  this backup was made without workspaces: " + ("the present ones were left as they are" if info["kept"] else "the projects have no files"))
        _say_what_was_kept(info)
        for p in info["problems"][:10]:
            print(f"  note: {ascii(p)[1:-1]}")
        if info["credentials_used"]:
            print("  set these credentials again; they are never in a backup: " + ", ".join(info["credentials_used"]))
        if info["settings"].get("changed") or info["settings"].get("set_again"):
            print("  the configuration is not part of a backup. Settings that differed from the defaults: "
                  + checks.command("verify NAME", "backup verify ARCHIVE"))
        print("  accounts and settings are those of the backup too; what was forbidden, limited or used since then stays so")
        print("  everybody has to sign in again, workers need new tokens, and unfinished runs wait until you continue them (in 0.1.0rc7 or newer)")
    elif args.backup_cmd == "undo-restore":
        info = backup.undo_restore(s.data_dir, args.name or "", dry_run=args.dry_run, force=args.force)
        if args.dry_run:
            _show(info)
            return 0
        print(f"the data of {info['bring_back']} is back in its place")
        if info["previous_moved_to"]:
            print(f"  the data that was there is now in {info['previous_moved_to']}")
        if info["database"] != "ok":
            print(f"  attention: its database is damaged: {ascii(info['database'])[1:-1][:300]}")
        _say_what_was_kept(info)
        print("  everybody has to sign in again, workers need new tokens, and unfinished runs wait until you continue them")
    elif args.backup_cmd == "recovery-point":
        name, passed = backup.recovery_point(s, args.schema, args.prefer or "")
        for p in passed:
            print(f"note: {p}", file=sys.stderr)
        print(name)
    elif args.backup_cmd == "prune":
        _show(backup.prune_backups(s, args.keep, before_upgrade=args.before_upgrade, imported=args.imported, dry_run=args.dry_run))
    return 0


def _make_room(args: argparse.Namespace) -> None:
    """On a disk without a free byte the database cannot be opened, and so it cannot be asked what is needed. Remains of killed operations can be told
    without it. They are removed first, and often that is room enough for everything else."""
    from .ops import datadir, storage

    data = load_settings(config_file=args.config).data_dir
    if args.dry_run or not data.is_dir() or storage.state(data) not in ("full", "no_files"):
        return
    with datadir.operation(data, "clean-up"):
        found = [p for p in datadir.leftovers(data) if not p.parent.samefile(data / "workspaces")]
        datadir.remove_leftovers(data)
    if gone := [str(p.relative_to(data)) for p in found if not p.exists()]:
        print(f"the disk is full; removed first: {', '.join(gone)}", file=sys.stderr)


def cmd_cleanup(args: argparse.Namespace) -> int:
    _make_room(args)
    import shutil

    from .core import forget
    from .core.audit import audit
    from .core.files import FileStore
    from .core.resources import dir_size
    from .ops import datadir
    from .workspace.safefs import remove_tree

    with _ctx(args) as ctx, datadir.operation(ctx.settings.data_dir, "clean-up"):
        data = ctx.settings.data_dir
        known = ctx.known_files()
        found = datadir.leftovers(data, *known)
        before = sorted(p for p in data.glob(datadir.ASIDE + "*") if p.is_dir() and not p.is_symlink())
        out: dict[str, Any] = {"temporary": [str(p.relative_to(data)) for p in found],
                               "data_before_restores": {p.name: dir_size(p) for p in before}, "removed": []}
        unclear = ctx.unclear_files()
        out["workspaces_without_project"] = {p.name: dir_size(p) for p in unclear["workspaces"]}
        out["attachments_without_message"] = {f["id"]: f["size"] for f in unclear["attachments"]}
        out["deleted_text_in_search_index"] = "possible" if forget.scrub_owed(ctx.db) else "none"
        if not args.dry_run:
            datadir.remove_leftovers(data, *known)
            out["removed"] = [str(p.relative_to(data)) for p in found if not p.exists()]
            out["not_removed"] = [str(p.relative_to(data)) for p in found if p.exists()]
            if args.unknown_workspaces:
                for p in unclear["workspaces"]:
                    (out["removed"] if remove_tree(p) else out["not_removed"]).append(str(p.relative_to(data)))
                    audit(ctx.db, "cli", "unknown_workspace_removed", "project", p.name, complete=not p.exists())
            if args.unused_attachments:
                store = FileStore(ctx.db, ctx.settings.uploads_dir, 0)
                with ctx.db.tx():  # looked up once more: it can have been used since
                    files = ctx.unclear_files()["attachments"]
                    for f in files:
                        ctx.db.execute("DELETE FROM files WHERE id = ?", (f["id"],))
                        audit(ctx.db, "cli", "unused_attachment_removed", "file", f["id"])
                for f in files:
                    (out["not_removed"] if store.remove_contents([f]) else out["removed"]).append(f"uploads/{f['storage_name']}")
            forget.documents_without_upload(ctx.db)
            if forget.scrub_owed(ctx.db):
                forget.scrub(ctx.db)
                out["deleted_text_in_search_index"] = "possible" if forget.scrub_owed(ctx.db) else "removed"
            if args.previous_data:
                for p in before:
                    shutil.rmtree(p)
                    out["removed"].append(p.name)
        _show(out)
    return 0


def cmd_reindex(args: argparse.Namespace) -> int:
    async def run(ctx: Any) -> None:
        ctx.retrieval.settle_consent(end=False)  # after an upgrade from RC7 the server may not have been started yet
        if args.project:
            rows = ctx.db.query("SELECT id FROM projects WHERE id = ? AND kind = 'user'", (args.project,))
        else:
            rows = ctx.db.query("SELECT id FROM projects WHERE kind = 'user'")
        for r in rows:
            if args.send_outside and (token := ctx.retrieval.embedding_status(r["id"]).get("consent")):
                ctx.retrieval.agree(r["id"], token)
            res = await (ctx.retrieval.reindex(r["id"]) if args.force else ctx.retrieval.index_project(r["id"]))
            print(r["id"], json.dumps(res))
            if res.get("embedding", {}).get("consent"):
                e = res["embedding"]
                print(f"  Documents are found by keyword only. To find them by meaning, the text of {e['waiting']} documents"
                      f" ({e['waiting_characters']} characters) and every question would go to {e['name']} ({e['place']}, {e['host']})."
                      " Run this again with --send-outside if that is wanted.")

    with _ctx(args) as ctx:
        asyncio.run(run(ctx))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="airag", description=f"ai-rag-server {__version__} (experimental)")
    p.add_argument("--config", default=os.environ.get("AIRAG_CONFIG"), help="TOML configuration file")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("serve", help="run the UI/API and worker API listeners")
    sp.add_argument("--no-worker-api", action="store_true")
    sp.set_defaults(func=cmd_serve)

    up = sub.add_parser("user", help="manage users")
    us = up.add_subparsers(dest="user_cmd", required=True)
    c = us.add_parser("create")
    c.add_argument("username")
    c.add_argument("--admin", action="store_true")
    c.add_argument("--password-stdin", action="store_true")
    sp2 = us.add_parser("set-password")
    sp2.add_argument("username")
    sp2.add_argument("--password-stdin", action="store_true")
    for name, what in (("disable", "end its sessions and its work, and let it in no more; nothing is deleted"), ("enable", "take that back"),
                       ("grant-admin", "make it an administrator"), ("revoke-admin", "take the rights of an administrator away"),
                       ("allow-push", "let it push with the git credential of the server, which administrators may anyway"), ("deny-push", "take that back"),
                       ("sessions", "where it is signed in")):
        x = us.add_parser(name, help=what)
        x.add_argument("username")
        if name in ("disable", "revoke-admin"):
            x.add_argument("--force", action="store_true", help="also if nobody is left who can administer this installation")
    es = us.add_parser("end-sessions", help="sign an account out everywhere")
    es.add_argument("username", nargs="?")
    es.add_argument("--session", default="", help="only this one, as airag user sessions names it")
    es.add_argument("--everybody", action="store_true", help="of all accounts")
    cf = us.add_parser("confirm", help="after a restore: which accounts wait, and that the password of the backup is still the right one")
    cf.add_argument("username", nargs="*")
    cf.add_argument("--all", action="store_true", help="every account that waits and is not disabled")
    cf.add_argument("--yes", action="store_true", help="without a question")
    rm = us.add_parser("remove", help="remove a disabled account; nothing that it owns is deleted")
    rm.add_argument("username")
    rm.add_argument("--transfer-to", metavar="OTHER", help="who gets its projects, conversations and files")
    rm.add_argument("--yes", action="store_true", help="without a question")
    us.add_parser("list")
    up.set_defaults(func=cmd_user)

    wp = sub.add_parser("worker-token", help="manage worker enrollment tokens")
    ws = wp.add_subparsers(dest="wt_cmd", required=True)
    wc = ws.add_parser("create")
    wc.add_argument("--pool", required=True)
    wc.add_argument("--label", default="")
    wc.add_argument("--ttl-hours", type=float, default=12)
    wc.add_argument("--max-uses", type=int, default=1)
    wr = ws.add_parser("revoke")
    wr.add_argument("enrollment_id")
    ws.add_parser("list")
    wp.set_defaults(func=cmd_worker_token)

    pc = sub.add_parser("provider-check", help="staged diagnostics for one provider (network, auth, discovery,"
                                               " generation, streaming, embeddings)")
    pc.add_argument("provider_id")
    pc.add_argument("--model", help="model id to test (default: the provider's default model)")
    pc.add_argument("--generate", action="store_true",
                    help="send one tiny synthetic prompt (may use a cloud provider's quota); without it only"
                         " discovery-level requests are made")
    pc.add_argument("--embed-model", help="also test embeddings with this model (needs --generate)")
    pc.add_argument("--timeout", type=float, default=60.0)
    pc.add_argument("--json", action="store_true")
    pc.set_defaults(func=cmd_provider_check)
    cn = sub.add_parser("connections", help="show or choose where the application may connect to (offline mode)")
    cn.add_argument("mode", nargs="?", choices=CONNECTIONS)
    cn.set_defaults(func=cmd_connections)
    sub.add_parser("check-config", help="validate configuration").set_defaults(func=cmd_check_config)
    ug = sub.add_parser("upgrade", help="bring the data of an older version up to date, after a verified backup")
    ug.add_argument("--dry-run", action="store_true", help="try it on a copy and change nothing")
    ug.add_argument("--accept-incomplete-backup", action="store_true", help="upgrade although files are missing or damaged, so that the backup before it, the only way back, lacks them")
    ug.set_defaults(func=cmd_upgrade)
    rc = sub.add_parser("reconcile", help="after a restore that could not learn what has happened since the backup: say what was used, and end the offline mode that it began with")
    rc.add_argument("--spent-today", action="append", default=[], metavar="PROVIDER=USD", help="what the account shows for today (UTC). Only ever raises what is recorded")
    rc.add_argument("--spent-month", action="append", default=[], metavar="PROVIDER=USD", help="the same for this month, with today")
    rc.add_argument("--requests-today", action="append", default=[], metavar="NAME=N", help="requests to a provider, or questions to a search service, today (UTC)")
    rc.add_argument("--confirm", action="store_true", help="I have looked at providers, permissions and limits, and they are right. Sign-in is another question: airag user confirm")
    rc.add_argument("--json", action="store_true")
    rc.set_defaults(func=cmd_reconcile)
    sub.add_parser("migrate", help="the same as upgrade; also creates a new database").set_defaults(func=cmd_upgrade)
    sub.add_parser("status", help="print status summary").set_defaults(func=cmd_status)
    pf = sub.add_parser("preflight", help="check the machine, the data directory and the configuration; changes nothing")
    pf.add_argument("--json", action="store_true")
    pf.set_defaults(func=cmd_preflight)
    dg = sub.add_parser("diagnostics", help="facts for a problem report, without names, texts, addresses and credentials")
    dg.add_argument("--log", help="also summarise the warnings of this log file; - reads standard input")
    dg.set_defaults(func=cmd_diagnostics)

    bp = sub.add_parser("backup", help="create, list, verify, restore or prune backups")
    bs = bp.add_subparsers(dest="backup_cmd", required=True)
    bc = bs.add_parser("create")
    bc.add_argument("--output")
    bc.add_argument("--no-workspaces", action="store_true")
    bc.add_argument("--json", action="store_true")
    bc.add_argument("--before-upgrade", action="store_true", help="give it the name of a backup that prune deletes only when it is asked to (prune --before-upgrade)")
    bs.add_parser("list").add_argument("--json", action="store_true")
    bv = bs.add_parser("verify")
    bv.add_argument("archive")
    bv.add_argument("--trial-restore", action="store_true", help="also restore it into a temporary directory and look at the result; needs room for everything in it")
    rp = bs.add_parser("recovery-point", help="the newest undamaged backup from before an upgrade, for a rollback")
    rp.add_argument("--schema", type=int, required=True, help="the database schema that the earlier version needs")
    rp.add_argument("--prefer", help="this one, if it is good")
    br = bs.add_parser("restore")
    br.add_argument("archive")
    br.add_argument("--target-dir", help="default: the configured data directory")
    br.add_argument("--force", action="store_true", help="allow restoring into a non-empty directory; its data is moved aside")
    br.add_argument("--dry-run", action="store_true", help="check the archive and the target, change nothing")
    bi = bs.add_parser("import", help="copy an archive from standard input to the other backups, and verify it")
    bi.add_argument("name")
    bu = bs.add_parser("undo-restore", help="exchange the data with what the last restore has moved aside")
    bu.add_argument("name", nargs="?", help="pre-restore-...; default: the newest")
    bu.add_argument("--dry-run", action="store_true")
    bu.add_argument("--force", action="store_true", help="also if the database that comes back is damaged, as long as it can be read")
    bk = bs.add_parser("prune", help="delete all but the newest backups")
    bk.add_argument("--keep", type=int, required=True)
    bk.add_argument("--before-upgrade", action="store_true", help="those that were made before upgrades, instead of the others")
    bk.add_argument("--imported", action="store_true", help="those that came from elsewhere or have another name, instead of the others")
    bk.add_argument("--dry-run", action="store_true")
    bp.set_defaults(func=cmd_backup)

    cl = sub.add_parser("cleanup", help="remove temporary files of interrupted operations")
    cl.add_argument("--dry-run", action="store_true")
    cl.add_argument("--previous-data", action="store_true", help="also delete the data that restores have moved aside")
    cl.add_argument("--unknown-workspaces", action="store_true", help="also delete workspaces that belong to no project, and of which nothing says that"
                    " their project was deleted. Look at them first: --dry-run names them")
    cl.add_argument("--unused-attachments", action="store_true", help="also delete attachments older than a day that belong to no conversation and no message")
    cl.set_defaults(func=cmd_cleanup)

    tr = sub.add_parser("try", help="try a provider with an invented sample project, in a temporary installation")
    tr.add_argument("provider_id")
    tr.add_argument("--model")
    tr.add_argument("--embed-model", help="also use this embedding model")
    tr.add_argument("--embed-provider", help="provider of the embedding model, if it is another one")
    tr.add_argument("--doc-prefix", default="", help="e.g. 'search_document: ' for nomic-embed-text")
    tr.add_argument("--query-prefix", default="", help="e.g. 'search_query: '")
    tr.add_argument("--grounding", choices=["general", "assisted", "strict"], default="assisted")
    tr.add_argument("--agent", action="store_true", help="let the coding agent make a plan (nothing is changed or executed)")
    tr.add_argument("--yes", action="store_true", help="needed for a provider outside this computer: send the sample project there. Without it, the command"
                                                             " only says how much that would be")
    tr.add_argument("--report", metavar="FILE", help="write a report without names and addresses (.md or .json; - for the screen)")
    tr.set_defaults(func=cmd_try)

    rp = sub.add_parser("reindex", help="re-index project(s)")
    rp.add_argument("--project")
    rp.add_argument("--force", action="store_true")
    rp.add_argument("--send-outside", action="store_true", help="agree that the text of these projects is sent to the chosen embedding"
                                                                " provider, if that is not on this computer")
    rp.set_defaults(func=cmd_reindex)

    from .evaluation import command

    command.add(sub, _ctx)

    sbp = sub.add_parser("sandbox-broker", help="run the sandbox execution broker (needs Docker access)")
    sbp.add_argument("--host", default=os.environ.get("AIRAG_BROKER_HOST", "0.0.0.0"))  # noqa: S104
    sbp.add_argument("--port", type=int, default=int(os.environ.get("AIRAG_BROKER_PORT", "8090")))
    sbp.set_defaults(func=cmd_sandbox_broker)
    return p


def cmd_sandbox_broker(args: argparse.Namespace) -> int:
    from .sandbox.broker import run_broker

    return run_broker(load_settings(config_file=args.config), args.host, args.port)


@contextlib.contextmanager
def _tidy_when_stopped() -> Iterator[None]:
    """SIGTERM and a closed terminal end the command like Ctrl-C does, so that no unpacked copy of the database stays behind. (Against SIGKILL nothing helps: ``airag cleanup``.)"""
    def stop(number: int, _: Any) -> None:
        for n in there:
            signal.signal(n, signal.SIG_IGN)  # the tidying is not interrupted again
        raise SystemExit(128 + number)

    there = {n: signal.getsignal(n) for n in (signal.SIGTERM, signal.SIGHUP) if signal.getsignal(n) != signal.SIG_IGN} if threading.current_thread() is threading.main_thread() else {}
    for n in there:
        signal.signal(n, stop)
    try:
        yield
    finally:
        for n, was in there.items():
            signal.signal(n, was)


def main(argv: list[str] | None = None) -> int:
    """Exit codes: 1 the operation failed, 2 wrong configuration or usage, 3 the data directory is in use."""
    from .ops.datadir import DataDirError, InUse

    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        with _tidy_when_stopped() if args.func in (cmd_backup, cmd_upgrade, cmd_cleanup) else contextlib.nullcontext():
            return int(args.func(args) or 0)
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    except InUse as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    except DataDirError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error, MigrationError) as exc:
        # A full or read-only disk, missing permissions, a damaged database: the message is the useful part.
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
