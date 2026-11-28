"""``envdoc`` command line interface."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .checks import analyze
from .example import write_example
from .report import Palette, render, should_color, to_json
from .scanner import scan

COMMANDS = {"check", "example", "list"}
EXIT_OK = 0
EXIT_ISSUES = 1
EXIT_USAGE = 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="envdoc",
        description="Find missing, unused and misspelled environment variables "
        "before they break your app.",
        epilog="Run `envdoc` with no arguments to check the current directory.",
    )
    parser.add_argument("--version", action="version", version=f"envdoc {__version__}")
    sub = parser.add_subparsers(dest="command")

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("path", nargs="?", default=".", help="project directory (default: .)")
        p.add_argument(
            "--env-file",
            action="append",
            metavar="FILE",
            help="env file to use, repeatable (default: auto-detect .env*)",
        )
        p.add_argument(
            "--exclude",
            action="append",
            default=[],
            metavar="GLOB",
            help="glob of paths to skip, repeatable",
        )
        p.add_argument(
            "--ignore",
            action="append",
            default=[],
            metavar="VAR",
            help="variable to silence, repeatable",
        )

    check = sub.add_parser("check", help="report missing/unused variables (default)")
    add_common(check)
    check.add_argument("--json", action="store_true", help="machine-readable JSON output")
    check.add_argument("--no-color", action="store_true", help="disable ANSI colours")
    check.add_argument(
        "--strict",
        action="store_true",
        help="treat unused variables as failures too",
    )

    example = sub.add_parser("example", help="generate or sync a .env.example")
    add_common(example)
    example.add_argument("-o", "--output", default=".env.example", help="output file")
    example.add_argument("--force", action="store_true", help="overwrite instead of merging")
    example.add_argument(
        "--with-values",
        action="store_true",
        help="copy current values (BE CAREFUL: may include secrets)",
    )

    listing = sub.add_parser("list", help="print variable names, one per line")
    add_common(listing)
    listing.add_argument("--missing", action="store_true", help="only missing variables")
    listing.add_argument("--unused", action="store_true", help="only unused variables")

    return parser


def _load(args: argparse.Namespace):
    path = Path(args.path).expanduser()
    if not path.is_dir():
        print(f"envdoc: not a directory: {path}", file=sys.stderr)
        raise SystemExit(EXIT_USAGE)
    result = scan(path, env_files=args.env_file, exclude=args.exclude)
    return analyze(result, ignore=args.ignore or [])


def _cmd_check(args: argparse.Namespace) -> int:
    analysis = _load(args)
    if args.json:
        print(to_json(analysis))
    else:
        palette = Palette(enabled=should_color(args.no_color))
        print(render(analysis, palette))
    if analysis.blocking:
        return EXIT_ISSUES
    if args.strict and analysis.unused:
        return EXIT_ISSUES
    return EXIT_OK


def _cmd_example(args: argparse.Namespace) -> int:
    analysis = _load(args)
    output = Path(args.output)
    if not output.is_absolute():
        output = Path(args.path).expanduser() / output
    stats = write_example(
        analysis, output, force=args.force, with_values=args.with_values
    )
    verb = "wrote" if stats["added"] == stats["total"] else "updated"
    print(
        f"{verb} {output.name}: {stats['total']} variables"
        + (f" ({stats['added']} added)" if stats["added"] else "")
    )
    if args.with_values:
        print("warning: --with-values copies real secrets into a file", file=sys.stderr)
    return EXIT_OK


def _cmd_list(args: argparse.Namespace) -> int:
    analysis = _load(args)
    if args.unused:
        names = [f.name for f in analysis.unused]
    elif args.missing:
        names = [f.name for f in analysis.missing]
    else:
        names = sorted({ref.name for ref in analysis.refs})
    for name in names:
        print(name)
    return EXIT_OK


def _force_utf8() -> None:
    """Windows consoles default to a legacy codepage; emit UTF-8 instead."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):  # pragma: no cover
            pass


def main(argv: Optional[List[str]] = None) -> int:
    _force_utf8()
    argv = list(sys.argv[1:] if argv is None else argv)
    known = next((a for a in argv if not a.startswith("-")), None)
    if known not in COMMANDS:
        argv.insert(0, "check")

    parser = _build_parser()
    args = parser.parse_args(argv)

    handlers = {"check": _cmd_check, "example": _cmd_example, "list": _cmd_list}
    try:
        return handlers[args.command](args)
    except SystemExit:
        raise
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # pragma: no cover - defensive
        print(f"envdoc: {exc}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
