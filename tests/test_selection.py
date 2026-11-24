from __future__ import annotations

from pathlib import Path

import pytest

from ctxdump import __version__
from ctxdump.budget import fit_budget
from ctxdump.config import Config, Rule
from ctxdump.core import EntryCache, build
from ctxdump.render import render
from ctxdump.scan import FileInfo, scan
from ctxdump.selection import Selection
from ctxdump.tokens import estimate_tokens


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


BODY = "".join(f"def f{i}(x):\n    return x + {i}\n\n" for i in range(20))


@pytest.fixture
def project(tmp_path):
    write(tmp_path, "src/a.py", BODY)
    write(tmp_path, "src/b.py", BODY)
    write(tmp_path, "src/deep/c.py", BODY)
    write(tmp_path, "README.md", "# hi\n" * 10)
    write(tmp_path, "docs/guide.md", "guide\n" * 10)
    write(tmp_path, "data.json", '{"a": 1}\n' * 10)
    write(tmp_path, "pyproject.toml", '[project]\nname = "x"\n')
    return tmp_path


def by_path(entries):
    return {e.path: e for e in entries}


# --- scan -----------------------------------------------------------------------------

def test_scan_lists_kinds_without_parsing(project):
    (project / "blob.bin").write_bytes(b"\0\1\2" * 100)
    (project / "big.dat").write_text("y" * 5000)
    infos = {i.path: i for i in scan(project, Config(max_file_bytes=1000))}
    assert infos["src/a.py"].kind == "code" and infos["src/a.py"].lang == "python"
    assert infos["pyproject.toml"].kind == "manifest"
    assert infos["README.md"].kind == "docs"
    assert infos["data.json"].kind == "other"
    assert "blob.bin" not in infos                      # binary, skipped
    assert infos["big.dat"].too_large
    assert infos["src/a.py"].quick_tokens == (infos["src/a.py"].size + 3) // 4


def test_default_checked_follows_kind():
    cfg = Config()
    assert FileInfo("a.py", 1, "code").default_checked(cfg)
    assert FileInfo("pyproject.toml", 1, "manifest").default_checked(cfg)
    assert not FileInfo("README.md", 1, "docs").default_checked(cfg)
    assert FileInfo("README.md", 1, "docs").default_checked(Config(include_docs=True))
    assert not FileInfo("x.json", 1, "other").default_checked(cfg)


# --- selection -------------------------------------------------------------------------

def test_nearest_override_wins_and_cascade_resets_children():
    sel = Selection()
    sel.set("src", checked=False)
    sel.set("src/keep.py", checked=True)
    assert sel.resolve_path("src/other.py").checked is False
    assert sel.resolve_path("src/keep.py").checked is True
    assert sel.resolve_path("lib/x.py").checked is None
    sel.set("src", checked=False)              # re-applying to the folder resets its children
    assert sel.resolve_path("src/keep.py").checked is False


def test_attributes_resolve_independently():
    sel = Selection()
    sel.set("src", level=2)
    sel.set("src/core", checked=False)
    o = sel.resolve_path("src/core/x.py")
    assert o.level == 2 and o.checked is False and o.hidden is None


def test_clearing_and_roundtrip():
    sel = Selection()
    sel.set("a", checked=False, level=3)
    sel.set("a", level=None)
    assert sel.to_dict() == {"a": {"checked": False}}
    assert Selection.from_dict(sel.to_dict()).to_dict() == sel.to_dict()
    sel.set("a", checked=None)
    assert sel.to_dict() == {}


def test_root_path_applies_to_everything():
    sel = Selection()
    sel.set("", level=2)
    assert sel.resolve_path("x/y/z.py").level == 2
    sel.set(".", level=None)
    assert sel.resolve_path("x/y/z.py").level is None


def test_build_with_selection(project):
    cfg = Config()
    sel = Selection()
    sel.set("src/deep", checked=False)             # unchecked code: listed, no content
    sel.set("README.md", checked=True)             # checked docs: content included
    sel.set("src/b.py", hidden=True)               # hidden: absent entirely
    sel.set("src/a.py", level=4)                   # level override: tree only
    es = by_path(build(project, cfg, resolver=sel.resolver(cfg)))
    assert es["src/deep/c.py"].text is None and es["src/deep/c.py"].lines == 0
    assert es["README.md"].text
    assert "src/b.py" not in es
    assert es["src/a.py"].text is None
    assert es["pyproject.toml"].text                # untouched manifest still shown


def test_unchecked_plain_files_keep_their_metadata(project):
    cfg = Config()
    sel = Selection()
    sel.set("pyproject.toml", checked=False)
    es = by_path(build(project, cfg, resolver=sel.resolver(cfg)))
    assert es["pyproject.toml"].text is None and es["pyproject.toml"].lines == 2


def test_selection_overrides_config_rules(project):
    cfg = Config(rules=[Rule("src/**", skip=True)])
    sel = Selection()
    sel.set("src/a.py", hidden=False)
    es = by_path(build(project, cfg, resolver=sel.resolver(cfg)))
    assert "src/a.py" in es and "src/b.py" not in es


def test_budget_treats_level_overrides_as_pinned(project):
    cfg = Config()
    sel = Selection()
    sel.set("src/a.py", level=1)
    res = sel.resolver(cfg)
    es = build(project, cfg, resolver=res)
    m = lambda e: estimate_tokens(render("p", e, __version__))
    info = fit_budget(project, es, cfg, m(es) - 30, m, resolver=res)
    assert info.met
    assert not by_path(es)["src/a.py"].lowered_from      # pinned file stays
    assert any(e.lowered_from for e in es if e.path != "src/a.py")


# --- cache ------------------------------------------------------------------------------

def test_cache_reuses_unchanged_files_and_notices_edits(project):
    cfg, cache = Config(), EntryCache()
    build(project, cfg, cache=cache)
    first_misses = cache.misses
    assert cache.hits == 0
    build(project, cfg, cache=cache)
    assert cache.misses == first_misses and cache.hits == first_misses   # all hits
    (project / "src/a.py").write_text(BODY + "def extra():\n    return 1\n")
    build(project, cfg, cache=cache)
    assert cache.misses == first_misses + 1


def test_cache_keys_include_settings(project):
    cfg, cache = Config(), EntryCache()
    sel = Selection()
    a = build(project, cfg, cache=cache)
    sel.set("src", level=2)
    b = build(project, cfg, resolver=sel.resolver(cfg), cache=cache)
    assert by_path(a)["src/a.py"].level == 1 and by_path(b)["src/a.py"].level == 2


def test_cached_entries_are_copies(project):
    cfg, cache = Config(), EntryCache()
    e1 = by_path(build(project, cfg, cache=cache))["src/a.py"]
    e1.lowered_from = "poisoned"
    e1.text = "changed"
    e2 = by_path(build(project, cfg, cache=cache))["src/a.py"]
    assert e2.lowered_from == "" and e2.text != "changed"


def test_cache_evicts_oldest(project):
    cfg, cache = Config(), EntryCache(maxsize=2)
    build(project, cfg, cache=cache)
    assert len(cache._items) == 2


def test_build_accepts_a_precomputed_file_list(project):
    es = build(project, Config(), files=["src/a.py", "README.md"])
    assert [e.path for e in es] == ["src/a.py", "README.md"]