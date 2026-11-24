from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import Config
from .core import classify
from .languages import lang_for
from .walker import discover


@dataclass(frozen=True)
class FileInfo:
    path: str
    size: int
    kind: str                  # "code", "manifest", "docs" or "other"
    lang: str | None = None
    too_large: bool = False

    @property
    def quick_tokens(self) -> int:
        """Instant estimate of the file's full size, before anything is parsed."""
        return (self.size + 3) // 4

    def default_checked(self, cfg: Config) -> bool:
        """Whether the file's content is included when the user has not touched it."""
        if self.kind in ("code", "manifest"):
            return True
        return cfg.include_docs if self.kind == "docs" else cfg.include_other


def scan(root: Path, cfg: Config) -> list[FileInfo]:
    """List the project's files with kind and size. Nothing is parsed."""
    out: list[FileInfo] = []
    for rel in discover(root):
        path = root / rel
        try:
            size = path.stat().st_size
            lang = lang_for(rel)
            if lang is None:
                with open(path, "rb") as f:
                    if b"\0" in f.read(8192):
                        continue  # binary
        except OSError:
            continue
        kind = "code" if lang else classify(rel)
        out.append(FileInfo(rel, size, kind, lang.name if lang else None, size > cfg.max_file_bytes))
    return out