"""Command line of Tidegate."""

import argparse
import json
import os
import sys
from datetime import date

EXIT_OK = 0
EXIT_NO_TIDE_DATA = 2
EXIT_CONFLICT = 3

DEFAULT_CONFIG = "config.json"


def load_config(path=None):
    """Read the settings; the option wins over the environment variable."""
    chosen = path or os.environ.get("TIDEGATE_CONFIG") or DEFAULT_CONFIG
    with open(chosen, encoding="utf-8") as handle:
        return json.load(handle)


def build_parser():
    parser = argparse.ArgumentParser(prog="tidegate")
    parser.add_argument("--config", help="path of the settings file")
    sub = parser.add_subparsers(dest="command", required=True)

    plan = sub.add_parser("plan", help="write the plan of one day")
    plan.add_argument("--date", type=date.fromisoformat, default=date.today())
    plan.add_argument("--dry-run", action="store_true", help="print the plan, write nothing")

    check = sub.add_parser("check", help="look for conflicts in a plan")
    check.add_argument("--date", type=date.fromisoformat, default=date.today())

    serve = sub.add_parser("serve", help="start the web service")
    serve.add_argument("--port", type=int, help="replaces server.port")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    config = load_config(args.config)
    from tidegate import commands

    try:
        conflicts = commands.run(args, config)
    except commands.TideDataMissing as error:
        print(error, file=sys.stderr)
        return EXIT_NO_TIDE_DATA
    return EXIT_CONFLICT if conflicts else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
