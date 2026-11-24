from __future__ import annotations

import fnmatch
import posixpath
import threading
from collections import OrderedDict
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable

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

Resolver = Callable[[str], Settings]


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
    if s.content is False:
        return e
    wanted = (
        e.kind == "manifest"
        or s.explicit
        or s.content is True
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
    if s.content is False:
        # Unchecked: code is listed bare, other files keep their metadata label.
        return e if lang is not None else _plain_entry(e, rel, data, s, cfg)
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


_MISSING = object()


class EntryCache:
    """Thread-safe LRU of rendered entries, keyed by file signature and settings.

    Toggling one checkbox in a UI then re-renders only the file that changed.
    """

    def __init__(self, maxsize: int = 20000) -> None:
        self.maxsize = maxsize
        self.hits = 0
        self.misses = 0
        self._items: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                self.hits += 1
                return self._items[key]
            self.misses += 1
            return _MISSING

    def peek(self, key):
        """Look up without touching the hit counters or the eviction order."""
        with self._lock:
            return self._items.get(key, _MISSING)

    def put(self, key, value) -> None:
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self.maxsize:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


def _render(path: Path, rel: str, size: int, s: Settings, cfg: Config) -> Entry | None:
    lang = lang_for(rel)
    try:
        if size > cfg.max_file_bytes:
            with open(path, "rb") as f:
                if b"\0" in f.read(8192):
                    return None  # large binary: ignore silently
            return Entry(rel, s.level, lang.name if lang else None,
                         note=f"too large: {_human(size)}, not read")
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None  # binary
    return make_entry(rel, data.replace(b"\r\n", b"\n"), lang, s, cfg)


def _cache_key(rel: str, s: Settings, cfg: Config, st) -> tuple:
    return (
        rel, s.level, s.max_body_lines, s.explicit, s.content,
        cfg.include_docs, cfg.include_other, cfg.max_plain_bytes, cfg.max_file_bytes,
        st.st_mtime_ns, st.st_size,
    )


def cached_entry(
    root: Path, rel: str, s: Settings, cfg: Config, cache: EntryCache
) -> tuple[bool, Entry | None]:
    """Look in the cache only. Returns (found, entry); never parses anything."""
    try:
        st = (root / rel).stat()
    except OSError:
        return True, None
    hit = cache.peek(_cache_key(rel, s, cfg, st))
    if hit is _MISSING:
        return False, None
    return True, None if hit is None else replace(hit)


def entry_for(
    root: Path, rel: str, s: Settings, cfg: Config, cache: EntryCache | None = None
) -> Entry | None:
    """Render one file under the given settings. None means binary or unreadable."""
    path = root / rel
    try:
        st = path.stat()
    except OSError:
        return None
    key = _cache_key(rel, s, cfg, st)
    if cache is not None:
        hit = cache.get(key)
        if hit is not _MISSING:
            return None if hit is None else replace(hit)
    entry = _render(path, rel, st.st_size, s, cfg)
    if cache is not None:
        cache.put(key, None if entry is None else replace(entry))
    return entry


def build(
    root: Path,
    cfg: Config,
    resolver: Resolver | None = None,
    cache: EntryCache | None = None,
    files: Iterable[str] | None = None,
) -> list[Entry]:
    resolve = resolver or cfg.resolve
    entries: list[Entry] = []
    for rel in (discover(root) if files is None else files):
        s = resolve(rel)
        if s.skip:
            continue
        e = entry_for(root, rel, s, cfg, cache)
        if e is not None:
            entries.append(e)
    return entries