from __future__ import annotations

import fnmatch
import os
import subprocess
import sys
from pathlib import Path

from pathspec import GitIgnoreSpec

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
    # On Windows, keep a console window from flashing when we run from a GUI.
    kwargs = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
    try:
        res = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            check=True,
            **kwargs,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return [p.decode("utf-8", "replace") for p in res.stdout.split(b"\0") if p]


def _load_spec(dirpath: str) -> GitIgnoreSpec | None:
    try:
        with open(os.path.join(dirpath, ".gitignore"), encoding="utf-8", errors="replace") as f:
            return GitIgnoreSpec.from_lines(f.read().splitlines())
    except OSError:
        return None


def _walk(root: Path) -> list[str]:
    """Directory walk that honors .gitignore files, for folders git cannot list.

    Each directory's .gitignore applies to its own subtree. Un-ignoring (`!pattern`)
    works within one file but not across files, which is rare in practice.
    """
    out: list[str] = []

    def ignored(specs, rel: str, is_dir: bool) -> bool:
        for prefix, spec in specs:
            sub = rel[len(prefix):]
            if spec.match_file(sub + "/" if is_dir else sub):
                return True
        return False

    stack: list[tuple[str, str, list]] = [(str(root), "", [])]
    while stack:
        dirpath, prefix, specs = stack.pop()
        spec = _load_spec(dirpath)
        if spec is not None:
            specs = specs + [(prefix, spec)]
        try:
            children = list(os.scandir(dirpath))
        except OSError:
            continue
        for de in children:
            rel = prefix + de.name
            try:
                if de.is_dir(follow_symlinks=False):
                    if de.name not in SKIP_DIRS and not ignored(specs, rel, True):
                        stack.append((de.path, rel + "/", specs))
                elif de.is_file() and not ignored(specs, rel, False):
                    out.append(rel)
            except OSError:
                continue
    return out


def discover(root: Path) -> list[str]:
    files = _git_files(root)
    if files is None:
        files = _walk(root)
    return sorted(
        {f for f in files if not _skipped(f) and (root / f).is_file()},
        key=str.lower,
    )