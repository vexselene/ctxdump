from __future__ import annotations

import fnmatch
import posixpath
from dataclasses import dataclass
from pathlib import Path

from .config import Config, Settings
from .engine import ParseError, strip_source
from .languages import Lang, lang_for
from .tokens import estimate_tokens
from .walker import discover

# Build and dependency files: worth showing in full (lowercase patterns).
MANIFESTS = (
    "pyproject.toml", "setup.cfg", "requirements*.txt",
    "package.json", "tsconfig*.json", "cargo.toml", "go.mod",
    "pom.xml", "build.gradle", "settings.gradle",
    "cmakelists.txt", "meson.build", "makefile",
    "dockerfile", "docker-compose.yml", "docker-compose.yaml",
    ".ctxdump.toml",
)
DOC_NAMES = (
    "readme*", "changelog*", "license*", "licence*", "copying*",
    "notice*", "authors*", "contributing*", "code_of_conduct*",
)
DOC_EXTS = frozenset({".md", ".mdx", ".markdown", ".rst", ".txt", ".adoc", ".asciidoc"})
DOC_DIRS = frozenset({"docs", "doc", "documentation"})


@dataclass
class Entry:
    path: str
    level: int
    lang: str | None
    text: str | None = None      # None means "listed without content"
    tokens: int = 0
    omitted_lines: int = 0
    note: str = ""
    kind: str = ""               # "manifest", "docs" or "other" (files without a supported language)
    lines: int = 0               # line count, used when content is withheld
    lowered_from: str = ""       # set when the token budget lowered this file's detail


def classify(rel: str) -> str:
    """Kind of a file that has no supported language."""
    parts = rel.lower().split("/")
    name = parts[-1]
    if any(fnmatch.fnmatchcase(name, p) for p in MANIFESTS):
        return "manifest"
    if (
        any(d in DOC_DIRS for d in parts[:-1])
        or posixpath.splitext(name)[1] in DOC_EXTS
        or any(fnmatch.fnmatchcase(name, p) for p in DOC_NAMES)
    ):
        return "docs"
    return "other"


def _count_lines(data: bytes) -> int:
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


def _human(n: float) -> str:
    for unit in ("B", "KB", "MB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def _fill(e: Entry, text: str) -> Entry:
    e.text = text
    e.tokens = estimate_tokens(text)
    return e


def _plain_entry(e: Entry, rel: str, data: bytes, s: Settings, cfg: Config) -> Entry:
    """Files without a supported language: shown in full or listed with metadata."""
    e.kind = classify(rel)
    e.lines = _count_lines(data)
    wanted = (
        e.kind == "manifest"
        or s.explicit
        or (e.kind == "docs" and cfg.include_docs)
        or (e.kind == "other" and cfg.include_other)
    )
    if not wanted:
        return e
    if len(data) > cfg.max_plain_bytes:
        e.note = "too large, listed only"
        return e
    return _fill(e, data.decode("utf-8", "replace"))


def make_entry(rel: str, data: bytes, lang: Lang | None, s: Settings, cfg: Config) -> Entry:
    e = Entry(rel, s.level, lang.name if lang else None)
    if s.level == 4:
        return e
    if s.level == 0:
        return _fill(e, data.decode("utf-8", "replace"))
    if lang is None:
        return _plain_entry(e, rel, data, s, cfg)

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

    # Code file that could not be stripped: show it unmodified if small.
    if s.level <= 2 and len(data) <= cfg.max_plain_bytes:
        e.note = f"{why}, shown in full"
        return _fill(e, data.decode("utf-8", "replace"))
    e.note = f"{why}, listed only"
    return e


def build(root: Path, cfg: Config) -> list[Entry]:
    entries: list[Entry] = []
    for rel in discover(root):
        s = cfg.resolve(rel)
        if s.skip:
            continue
        path = root / rel
        try:
            size = path.stat().st_size
            if size > cfg.max_file_bytes:
                with open(path, "rb") as f:
                    if b"\0" in f.read(8192):
                        continue  # large binary: ignore silently
                lang = lang_for(rel)
                entries.append(
                    Entry(rel, s.level, lang.name if lang else None,
                          note=f"too large: {_human(size)}, not read")
                )
                continue
            data = path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue  # binary
        data = data.replace(b"\r\n", b"\n")
        entries.append(make_entry(rel, data, lang_for(rel), s, cfg))
    return entries