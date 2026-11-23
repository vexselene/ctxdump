from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from .config import Config, Settings
from .core import build

LEVELS = (0, 1, 2, 3)


def _bucket(path: str, depth: int) -> str:
    parts = path.split("/")
    if len(parts) == 1:
        return "."
    return "/".join(parts[: min(depth, len(parts) - 1)]) + "/"


def compute_stats(root: Path, cfg: Config, depth: int = 2) -> dict[str, dict]:
    """Estimated content tokens per directory at each detail level."""
    skips = [r for r in cfg.rules if r.skip]
    rows: dict[str, dict] = {}
    for level in LEVELS:
        cfg_l = replace(
            cfg,
            defaults=Settings(level=level, max_body_lines=cfg.defaults.max_body_lines),
            rules=skips,
        )
        for e in build(root, cfg_l):
            row = rows.setdefault(_bucket(e.path, depth), {"files": 0, **{lv: 0 for lv in LEVELS}})
            row[level] += e.tokens
            if level == LEVELS[0]:
                row["files"] += 1
    return rows


def format_stats(rows: dict[str, dict]) -> str:
    names = sorted(rows, key=lambda k: (k != ".", k.lower()))
    width = max([len(n) for n in names] + [9])
    head = f"{'directory':<{width}}  {'files':>6}" + "".join(f"  {'L' + str(lv):>8}" for lv in LEVELS)
    rule = "-" * len(head)
    lines = [head, rule]
    totals = {"files": 0, **{lv: 0 for lv in LEVELS}}
    for n in names:
        r = rows[n]
        lines.append(f"{n:<{width}}  {r['files']:>6}" + "".join(f"  {r[lv]:>8,}" for lv in LEVELS))
        for k in totals:
            totals[k] += r[k]
    lines += [rule, f"{'TOTAL':<{width}}  {totals['files']:>6}" + "".join(f"  {totals[lv]:>8,}" for lv in LEVELS)]
    lines += ["", "Estimated tokens (chars/4) of file content at each detail level.",
              "L4 (tree only) includes no file content."]
    return "\n".join(lines)