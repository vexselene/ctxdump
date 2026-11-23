from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import Config, load_config, parse_cli_rule, parse_level
from .core import build
from .render import render


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ctxdump",
        description="Serialize a project for LLMs with adjustable detail levels.",
    )
    p.add_argument("path", nargs="?", default=".", help="project folder (default: .)")
    p.add_argument("--level", type=int, help="default level: 0 full, 1 light, 2 signatures, 3 api-only, 4 tree")
    p.add_argument("--max-body-lines", type=int, help="level 1 keeps bodies up to this many lines")
    p.add_argument("--rule", action="append", default=[], metavar="PATTERN:LEVEL",
                   help="per-path override, e.g. 'tests/**:4' or 'vendor/**:skip' (repeatable)")
    p.add_argument("--config", type=Path, help="path to a .ctxdump.toml")
    p.add_argument("--no-config", action="store_true", help="ignore .ctxdump.toml")
    p.add_argument("--with-docs", action="store_true",
                   help="include docs (README, *.md, docs/...) in full instead of listing them")
    p.add_argument("--with-other", action="store_true",
                   help="include unsupported file types in full instead of listing them")
    p.add_argument("-o", "--output", help="output file, or '-' for stdout")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = Path(args.path).resolve()
    if not root.is_dir():
        print(f"error: not a directory: {root}", file=sys.stderr)
        return 2

    try:
        cfg = Config()
        if args.config:
            cfg = load_config(args.config)
        elif not args.no_config and (root / ".ctxdump.toml").is_file():
            cfg = load_config(root / ".ctxdump.toml")
        if args.level is not None:
            cfg.defaults.level = parse_level(args.level)
        if args.max_body_lines is not None:
            cfg.defaults.max_body_lines = args.max_body_lines
        if args.with_docs:
            cfg.include_docs = True
        if args.with_other:
            cfg.include_other = True
        cfg.rules = [parse_cli_rule(s) for s in args.rule] + cfg.rules
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    name = root.name or "project"
    entries = build(root, cfg)
    text = render(name, entries, __version__)

    if args.output == "-":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(text)
        return 0

    out = Path(args.output) if args.output else Path.cwd() / f"{name}.ctxdump.md"
    out.write_text(text, encoding="utf-8", newline="\n")
    kept = sum(1 for e in entries if e.text is not None)
    tokens = sum(e.tokens for e in entries)
    print(f"wrote {out} ({len(entries)} files, {kept} with content, ~{tokens} tokens)", file=sys.stderr)
    return 0