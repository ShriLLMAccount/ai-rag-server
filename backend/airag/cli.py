"""Command-line administration: ``airag <command>``.

There is deliberately no web-based first-run setup: the first administrator
is created from the server's shell, so nobody on the network can claim it.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import signal
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .config import ConfigError, load_settings, validate_settings


def _read_password(args: argparse.Namespace) -> str:
    if getattr(args, "password_stdin", False):
        return sys.stdin.readline().rstrip("\n")
    pw = getpass.getpass("Password: ")
    if pw != getpass.getpass("Repeat password: "):
        raise SystemExit("passwords do not match")
    return pw


def _ctx(args: argparse.Namespace) -> Any:
    from .core.context import build_context

    return build_context(load_settings(config_file=args.config))


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .api.app import create_app, create_worker_app
    from .core.context import build_context
    from .core.logging import setup_logging

    settings = load_settings(config_file=args.config)
    setup_logging(settings.log_level, settings.log_json,
                  settings.log_file or "", settings.log_retention_days)
    for w in validate_settings(settings):
        print(f"WARNING: {w}", file=sys.stderr)
    ctx = build_context(settings)
    if ctx.auth.user_count() == 0:
        print("WARNING: no users exist yet. Create one with: airag user create --admin <name>", file=sys.stderr)
    app = create_app(ctx, manage_lifecycle=False)
    worker_app = create_worker_app(ctx)

    async def main() -> None:
        await ctx.startup()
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


def cmd_user(args: argparse.Namespace) -> int:
    from .auth.passwords import PasswordPolicyError
    from .auth.service import AuthError

    ctx = _ctx(args)
    try:
        if args.user_cmd == "create":
            u = ctx.auth.create_user(args.username, _read_password(args), is_admin=args.admin)
            print(f"created user {u.username} (admin={u.is_admin})")
        elif args.user_cmd == "set-password":
            ctx.auth.set_password(args.username, _read_password(args))
            print("password updated; existing sessions revoked")
        elif args.user_cmd in ("disable", "enable"):
            ctx.auth.set_disabled(args.username, args.user_cmd == "disable")
            print(f"user {args.username} {args.user_cmd}d")
        elif args.user_cmd == "list":
            for r in ctx.db.query("SELECT username, is_admin, disabled, created_at FROM users ORDER BY created_at"):
                print(f"{r['username']}\tadmin={bool(r['is_admin'])}\tdisabled={bool(r['disabled'])}")
    except (AuthError, PasswordPolicyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        ctx.db.close()
    return 0


def cmd_worker_token(args: argparse.Namespace) -> int:
    ctx = _ctx(args)
    try:
        if args.wt_cmd == "create":
            token, info = ctx.broker.create_enrollment(args.pool, label=args.label, ttl_hours=args.ttl_hours,
                                                       max_uses=args.max_uses, created_by="cli")
            print(json.dumps({**info, "token": token}, indent=2))
            print("Store the token as a notebook secret. It is shown only once.", file=sys.stderr)
        elif args.wt_cmd == "revoke":
            print("revoked" if ctx.broker.revoke_enrollment(args.enrollment_id) else "not found / already revoked")
        elif args.wt_cmd == "list":
            for r in ctx.db.query("SELECT id, pool_id, label, expires_at, uses, max_uses, revoked_at"
                                  " FROM worker_enrollments ORDER BY created_at DESC"):
                print(json.dumps(dict(r)))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        ctx.db.close()
    return 0


def cmd_check_config(args: argparse.Namespace) -> int:
    try:
        s = load_settings(config_file=args.config)
        warnings = validate_settings(s)
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    for w in warnings:
        print(f"WARNING: {w}")
    print(f"ok: data_dir={s.data_dir} ui={s.host}:{s.port} worker_api={s.worker_host}:{s.worker_port}"
          f" sandbox={s.sandbox.backend} embedder={s.retrieval.embedder}")
    return 0


def cmd_migrate(args: argparse.Namespace) -> int:
    from .db import Database
    from .db.migrate import current_version, migrate

    s = load_settings(config_file=args.config)
    s.ensure_dirs()
    db = Database(s.db_path)
    applied = migrate(db)
    print(f"applied: {applied or 'none'}; schema version {current_version(db)}")
    db.close()
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    from .core import resources

    ctx = _ctx(args)
    try:
        out = {
            "version": __version__,
            "integrity": ctx.db.integrity_check(),
            "storage": resources.storage_usage(ctx.settings.data_dir),
            "providers": [{"id": c.id, "kind": c.kind, "enabled": c.enabled, "approved": c.approved_classifications}
                          for c in ctx.providers.list_configs()],
            "workers": {r["status"]: r["n"] for r in ctx.db.query(
                "SELECT status, COUNT(*) AS n FROM workers GROUP BY status")},
            "jobs": {r["status"]: r["n"] for r in ctx.db.query(
                "SELECT status, COUNT(*) AS n FROM inference_jobs GROUP BY status")},
        }
        print(json.dumps(out, indent=2))
    finally:
        ctx.db.close()
    return 0


def cmd_provider_check(args: argparse.Namespace) -> int:
    from .providers.diagnostics import diagnose, format_report, summarize

    ctx = _ctx(args)

    async def run() -> int:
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

    try:
        return asyncio.run(run())
    finally:
        ctx.db.close()


def cmd_backup(args: argparse.Namespace) -> int:
    from .ops.backup import create_backup, restore_backup, verify_backup

    s = load_settings(config_file=args.config)
    if args.backup_cmd == "create":
        out = Path(args.output) if args.output else None
        path = create_backup(s, out, include_workspaces=not args.no_workspaces)
        print(f"backup written: {path}")
    elif args.backup_cmd == "verify":
        info = verify_backup(Path(args.archive))
        print(json.dumps(info, indent=2))
    elif args.backup_cmd == "restore":
        target = Path(args.target_dir).resolve()
        restore_backup(Path(args.archive), target, force=args.force)
        print(f"restored into {target}")
    return 0


def cmd_reindex(args: argparse.Namespace) -> int:
    ctx = _ctx(args)

    async def run() -> None:
        if args.project:
            rows = ctx.db.query("SELECT id FROM projects WHERE id = ? AND kind = 'user'", (args.project,))
        else:
            rows = ctx.db.query("SELECT id FROM projects WHERE kind = 'user'")
        for r in rows:
            res = await ctx.retrieval.index_project(r["id"], force=args.force)
            print(r["id"], json.dumps(res))

    try:
        asyncio.run(run())
    finally:
        ctx.db.close()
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
    for name in ("disable", "enable"):
        x = us.add_parser(name)
        x.add_argument("username")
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
    sub.add_parser("check-config", help="validate configuration").set_defaults(func=cmd_check_config)
    sub.add_parser("migrate", help="apply database migrations").set_defaults(func=cmd_migrate)
    sub.add_parser("status", help="print status summary").set_defaults(func=cmd_status)

    bp = sub.add_parser("backup", help="create, verify or restore backups")
    bs = bp.add_subparsers(dest="backup_cmd", required=True)
    bc = bs.add_parser("create")
    bc.add_argument("--output")
    bc.add_argument("--no-workspaces", action="store_true")
    bv = bs.add_parser("verify")
    bv.add_argument("archive")
    br = bs.add_parser("restore")
    br.add_argument("archive")
    br.add_argument("--target-dir", required=True)
    br.add_argument("--force", action="store_true", help="allow restoring into a non-empty directory")
    bp.set_defaults(func=cmd_backup)

    rp = sub.add_parser("reindex", help="re-index project(s)")
    rp.add_argument("--project")
    rp.add_argument("--force", action="store_true")
    rp.set_defaults(func=cmd_reindex)

    sbp = sub.add_parser("sandbox-broker", help="run the sandbox execution broker (needs Docker access)")
    sbp.add_argument("--host", default=os.environ.get("AIRAG_BROKER_HOST", "0.0.0.0"))  # noqa: S104
    sbp.add_argument("--port", type=int, default=int(os.environ.get("AIRAG_BROKER_PORT", "8090")))
    sbp.set_defaults(func=cmd_sandbox_broker)
    return p


def cmd_sandbox_broker(args: argparse.Namespace) -> int:
    from .sandbox.broker import run_broker

    return run_broker(load_settings(config_file=args.config), args.host, args.port)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
