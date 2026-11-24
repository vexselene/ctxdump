from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from ctxdump.walker import discover


def write(root: Path, rel: str, text: str = "x\n") -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def make_tree(root: Path) -> None:
    write(root, ".gitignore", "*.log\nbuild_out/\n/secret.txt\n!keep.log\n")
    write(root, "app.py")
    write(root, "debug.log")
    write(root, "keep.log")
    write(root, "secret.txt")
    write(root, "sub/secret.txt")            # the /secret.txt pattern only anchors at the root
    write(root, "build_out/gen.py")
    write(root, "sub/.gitignore", "local.txt\n")
    write(root, "sub/local.txt")
    write(root, "sub/keep.py")
    write(root, "node_modules/pkg/index.js")


EXPECTED = {".gitignore", "app.py", "keep.log", "sub/.gitignore", "sub/keep.py", "sub/secret.txt"}


def test_walk_honors_nested_gitignore_without_git(tmp_path):
    make_tree(tmp_path)
    assert set(discover(tmp_path)) == EXPECTED  # not a git repo, so this uses the walker


def test_walk_matches_git_when_available(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    make_tree(tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    assert set(discover(tmp_path)) == EXPECTED