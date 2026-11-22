from __future__ import annotations

import fnmatch
import os
import subprocess
from pathlib import Path

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env",
    "dist", "build", "target", ".idea", ".vscode", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".tox", ".gradle", ".next", ".cache", "coverage",
}

SKIP_FILES = (
    "*.lock", "package-lock.json", "pnpm-lock.yaml", "*.min.js", "*.min.css", "*.map",
    "*.pyc", "*.class", "*.jar", "*.o", "*.obj", "*.dll", "*.exe", "*.so", "*.dylib",
    "*.png", "*.jpg", "*.jpeg", "*.gif", "*.ico", "*.svg", "*.webp", "*.pdf",
    "*.zip", "*.gz", "*.tar", "*.7z", "*.woff", "*.woff2", "*.ttf",
    "*.ctxdump.md", ".DS_Store",
)


def _skipped(rel: str) -> bool:
    parts = rel.split("/")
    if any(p in SKIP_DIRS for p in parts[:-1]):
        return True
    return any(fnmatch.fnmatch(parts[-1], pat) for pat in SKIP_FILES)


def _git_files(root: Path) -> list[str] | None:
    try:
        res = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return [p.decode("utf-8", "replace") for p in res.stdout.split(b"\0") if p]


def _walk(root: Path) -> list[str]:
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            rel = os.path.relpath(os.path.join(dirpath, name), root)
            out.append(rel.replace(os.sep, "/"))
    return out


def discover(root: Path) -> list[str]:
    files = _git_files(root)
    if files is None:
        files = _walk(root)
    return sorted(
        {f for f in files if not _skipped(f) and (root / f).is_file()},
        key=str.lower,
    )