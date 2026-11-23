from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import Config, Settings
from .core import Entry, make_entry
from .languages import lang_for

WRAP_TOKENS = 15  # rough cost of a file's <file> wrapper and code fences


@dataclass
class BudgetInfo:
    target: int
    final_tokens: int
    met: bool


def _cost(e: Entry) -> int:
    return e.tokens + (WRAP_TOKENS if e.text is not None else 0)


def _current_level(e: Entry) -> int:
    # Files without a parser have no in-between detail; they are lowered last.
    return 3 if e.lang is None else e.level


def _lower(root: Path, e: Entry, level: int, cfg: Config, s: Settings) -> Entry | None:
    """Re-render one file at a lower detail level, or None if that saves nothing."""
    try:
        data = (root / e.path).read_bytes().replace(b"\r\n", b"\n")
    except OSError:
        return None
    new = make_entry(
        e.path, data, lang_for(e.path),
        Settings(level=level, max_body_lines=s.max_body_lines, explicit=s.explicit), cfg,
    )
    if level < 4 and _cost(new) >= _cost(e):
        return None
    new.lowered_from = e.lowered_from or ("full" if e.lang is None else f"L{e.level}")
    return new


def _passes(root: Path, entries: list[Entry], cfg: Config, target: int, total: int) -> bool:
    """Lower files until the running estimate fits. Returns True if anything changed."""
    changed = False
    settings = [cfg.resolve(e.path) for e in entries]
    # Breadth-first by detail level; files you pinned with a rule go last in each pass.
    for level in (2, 3, 4):
        for pinned in (False, True):
            order = [
                i for i, e in enumerate(entries)
                if e.text is not None
                and settings[i].explicit == pinned
                and _current_level(e) < level
            ]
            order.sort(key=lambda i: (-settings[i].rule_index, -entries[i].tokens))
            for i in order:
                if total <= target:
                    return changed
                new = _lower(root, entries[i], level, cfg, settings[i])
                if new is None:
                    continue
                total += _cost(new) - _cost(entries[i])
                entries[i] = new
                changed = True
    return changed


def fit_budget(
    root: Path,
    entries: list[Entry],
    cfg: Config,
    target: int,
    measure: Callable[[list[Entry]], int],
) -> BudgetInfo:
    """Lower detail in place until measure(entries) <= target, or nothing is left to lower."""
    for _ in range(5):
        total = measure(entries)
        if total <= target:
            break
        if not _passes(root, entries, cfg, target, total):
            break
    final = measure(entries)
    return BudgetInfo(target, final, final <= target)