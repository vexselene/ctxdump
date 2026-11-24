from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from .config import Config, Settings
from .core import Entry, EntryCache, Resolver, entry_for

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


def _lower(
    root: Path, e: Entry, level: int, cfg: Config, s: Settings, cache: EntryCache | None
) -> Entry | None:
    """Re-render one file at a lower detail level, or None if that saves nothing."""
    new = entry_for(root, e.path, replace(s, level=level), cfg, cache)
    if new is None:
        return None
    if level < 4 and _cost(new) >= _cost(e):
        return None
    new.lowered_from = e.lowered_from or ("full" if e.lang is None else f"L{e.level}")
    return new


def _passes(
    root: Path, entries: list[Entry], cfg: Config, target: int, total: int,
    resolve: Resolver, cache: EntryCache | None,
) -> bool:
    """Lower files until the running estimate fits. Returns True if anything changed."""
    changed = False
    settings = [resolve(e.path) for e in entries]
    # Breadth-first by detail level; files you pinned go last in each pass.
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
                new = _lower(root, entries[i], level, cfg, settings[i], cache)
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
    resolver: Resolver | None = None,
    cache: EntryCache | None = None,
) -> BudgetInfo:
    """Lower detail in place until measure(entries) <= target, or nothing is left to lower."""
    resolve = resolver or cfg.resolve
    for _ in range(5):
        total = measure(entries)
        if total <= target:
            break
        if not _passes(root, entries, cfg, target, total, resolve, cache):
            break
    final = measure(entries)
    return BudgetInfo(target, final, final <= target)