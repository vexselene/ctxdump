from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .budget import fit_budget
from .clipboard import copy_text
from .config import Config, load_config, parse_cli_rule, parse_level
from .core import build
from .render import render
from .split import part_name, split_bundle
from .stats import compute_stats, format_stats
from .tokens import estimate_tokens


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ctxdump",
        description="Serialize a project for LLMs with adjustable detail levels.",
    )
    p.add_argument("path", nargs="?", default=None, help="project folder (default: .)")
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
    p.add_argument("--budget", type=int, metavar="TOKENS",
                   help="lower detail, biggest files first, until the bundle fits this many tokens")
    p.add_argument("--split", type=int, metavar="TOKENS",
                   help="instead of one bundle, write several files of at most this many tokens each")
    p.add_argument("--stats", action="store_true",
                   help="print estimated token cost per directory at each level, then exit")
    p.add_argument("--stats-depth", type=int, default=2, metavar="N",
                   help="directory depth for --stats (default: 2)")
    p.add_argument("--clipboard", action="store_true",
                   help="copy the bundle to the clipboard (skips the default output file)")
    p.add_argument("-o", "--output", help="output file, or '-' for stdout")
    g = p.add_argument_group("browser interface")
    g.add_argument("--gui", action="store_true", help="open the browser interface instead of writing a bundle")
    g.add_argument("--host", default="127.0.0.1",
                   help="address to listen on (default: this computer only; anything else needs --allow-root)")
    g.add_argument("--port", type=int, default=0, help="port to listen on (default: pick a free one)")
    g.add_argument("--allow-root", metavar="PATH",
                   help="only allow projects inside this folder (required with a non-local --host)")
    g.add_argument("--no-browser", action="store_true", help="print the link instead of opening a browser")
    g.add_argument("--idle-timeout", type=float, default=30.0, metavar="MIN",
                   help="stop after this many idle minutes, 0 to never (default: 30)")
    p.add_argument("--pick-folder", nargs="?", const="", default=None, help=argparse.SUPPRESS)
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.pick_folder is not None:      # hidden: the browser interface's folder dialog
        from .picker import run_dialog

        return run_dialog(args.pick_folder)
    if args.gui:
        from .server import run_gui

        return run_gui(
            args.path, host=args.host, port=args.port, allow_root=args.allow_root,
            open_browser=not args.no_browser, idle_timeout_min=args.idle_timeout,
        )
    root = Path(args.path or ".").resolve()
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
        if args.budget is not None:
            if args.budget <= 0:
                raise ValueError("--budget must be a positive number of tokens")
            cfg.budget = args.budget
        if args.split is not None and args.split <= 0:
            raise ValueError("--split must be a positive number of tokens")
        cfg.rules = [parse_cli_rule(s) for s in args.rule] + cfg.rules
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    name = root.name or "project"

    if args.stats:
        print(format_stats(compute_stats(root, cfg, max(1, args.stats_depth))))
        return 0

    entries = build(root, cfg)
    info = None
    if cfg.budget:
        info = fit_budget(
            root, entries, cfg, cfg.budget,
            lambda es: estimate_tokens(render(name, es, __version__)),
        )
        if not info.met:
            print(
                f"warning: budget of {cfg.budget} tokens not met; "
                f"the smallest possible bundle is about {info.final_tokens}",
                file=sys.stderr,
            )
    text = render(name, entries, __version__, info)

    if args.split:
        parts = split_bundle(name, entries, __version__, args.split, info, full=text)
        if len(parts) > 1:
            if args.clipboard or args.output == "-":
                print(f"error: the bundle needs {len(parts)} parts, which cannot go to the clipboard or "
                      "stdout; use -o FILE", file=sys.stderr)
                return 2
            base = Path(args.output) if args.output else Path.cwd() / f"{name}.ctxdump.md"
            for part in parts:
                target = base.with_name(part_name(base.name, part.index, part.count))
                target.write_text(part.text, encoding="utf-8", newline="\n")
                print(f"wrote {target} (~{part.tokens} tokens)", file=sys.stderr)
            return 0

    if args.clipboard:
        method = copy_text(text)
        if method is None:
            print("error: no clipboard tool found; use -o FILE instead", file=sys.stderr)
            return 1
        print(f"copied to the clipboard (~{estimate_tokens(text):,} tokens) via {method}", file=sys.stderr)
        if not args.output:
            return 0

    if args.output == "-":
        reconfigure = getattr(sys.stdout, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
        sys.stdout.write(text)
        return 0

    out = Path(args.output) if args.output else Path.cwd() / f"{name}.ctxdump.md"
    out.write_text(text, encoding="utf-8", newline="\n")
    kept = sum(1 for e in entries if e.text is not None)
    tokens = sum(e.tokens for e in entries)
    print(f"wrote {out} ({len(entries)} files, {kept} with content, ~{tokens} tokens)", file=sys.stderr)
    return 0