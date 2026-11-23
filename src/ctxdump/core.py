from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import Config, Settings
from .engine import ParseError, strip_source
from .languages import Lang, lang_for
from .tokens import estimate_tokens
from .walker import discover


@dataclass
class Entry:
    path: str
    level: int
    lang: str | None
    text: str | None = None      # None means "listed in the tree only"
    tokens: int = 0
    omitted_lines: int = 0
    note: str = ""


def _fill(e: Entry, text: str) -> Entry:
    e.text = text
    e.tokens = estimate_tokens(text)
    return e


def _make_entry(rel: str, data: bytes, lang: Lang | None, s: Settings, cfg: Config) -> Entry:
    e = Entry(rel, s.level, lang.name if lang else None)
    if s.level == 4:
        return e
    if s.level == 0:
        return _fill(e, data.decode("utf-8", "replace"))

    why = ""
    if lang is not None:
        try:
            r = strip_source(data, lang, s.level, s.max_body_lines)
            e.omitted_lines = r.omitted_lines
            if r.had_errors:
                e.note = "parse errors, stripped where possible"
            return _fill(e, r.text)
        except ParseError:
            why = "parse errors"
        except ImportError:
            why = f"grammar missing, pip install {lang.module.replace('_', '-')}"

    # Non-code files and fallbacks: shown in full at levels 0-2 if small enough.
    if s.level <= 2 and len(data) <= cfg.max_plain_bytes:
        e.note = f"{why}, shown in full" if why else ""
        return _fill(e, data.decode("utf-8", "replace"))
    if why:
        e.note = f"{why}, listed only"
    elif s.level <= 2:
        e.note = "too large, listed only"
    return e


def build(root: Path, cfg: Config) -> list[Entry]:
    entries: list[Entry] = []
    for rel in discover(root):
        s = cfg.resolve(rel)
        if s.skip:
            continue
        try:
            data = (root / rel).read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue  # binary
        data = data.replace(b"\r\n", b"\n")
        entries.append(_make_entry(rel, data, lang_for(rel), s, cfg))
    return entries