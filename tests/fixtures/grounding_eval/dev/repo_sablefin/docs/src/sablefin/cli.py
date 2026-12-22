"""Command line. Exit statuses are part of the interface: the systemd unit decides by them whether to restart."""

from __future__ import annotations

import argparse
import sys

from . import commands
from .errors import RelayRejected, SablefinError, SettingsError, SpoolFull, SpoolLocked
from .settings import load

# Everything that is not listed here ends with EXIT_OTHER.
EXIT_CODES: dict[type[SablefinError], int] = {
    SettingsError: 78,
    SpoolFull: 73,
    SpoolLocked: 75,
    RelayRejected: 76,
}
EXIT_OTHER = 70


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sablefin", description="Store readings and bring them ashore.")
    parser.add_argument("--set", action="append", default=[], metavar="SECTION.KEY=VALUE",
                        help="override one setting for this run; may be repeated")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("run", help="start the relay loop")
    sub.add_parser("append", help="store one reading from standard input")
    sub.add_parser("status", help="print the state of the spool")

    replay = sub.add_parser("replay", help="send acknowledged readings again")
    replay.add_argument("--since", required=True, metavar="SEQ", type=int, help="first sequence number to send")
    replay.add_argument("--dry-run", action="store_true", help="only print what would be sent")

    quarantine = sub.add_parser("quarantine", help="look at or delete unreadable segments")
    quarantine.add_argument("action", choices=("list", "purge"))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = load(overrides=args.set)
        return commands.dispatch(args, settings)
    except SablefinError as exc:
        print(exc, file=sys.stderr)
        return EXIT_CODES.get(type(exc), EXIT_OTHER)


if __name__ == "__main__":
    raise SystemExit(main())
