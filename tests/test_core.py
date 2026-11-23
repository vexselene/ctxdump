from __future__ import annotations

from pathlib import Path

import pytest

from ctxdump import __version__
from ctxdump.budget import fit_budget
from ctxdump.cli import main
from ctxdump.config import Config, Rule
from ctxdump.core import build, classify
from ctxdump.render import render
from ctxdump.stats import compute_stats
from ctxdump.tokens import estimate_tokens

FUNC = "def f{i}(x):\n    a = x + {i}\n    b = a * 2\n    c = b - 1\n    d = c + a\n    e = d * 3\n    return e\n\n"


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def python_source(n: int = 30) -> str:
    return "".join(FUNC.format(i=i) for i in range(n))


def by_path(entries):
    return {e.path: e for e in entries}


def measure(name: str = "proj"):
    return lambda es: estimate_tokens(render(name, es, __version__))


@pytest.fixture
def project(tmp_path):
    for rel in ("src/a.py", "src/b.py", "src/sub/c.py", "core/x.py", "core/y.py"):
        write(tmp_path, rel, python_source())
    write(tmp_path, "README.md", "# Title\n" * 50)
    write(tmp_path, "docs/guide.md", "guide\n" * 20)
    write(tmp_path, "data.json", '{"k": 1}\n' * 100)
    write(tmp_path, "pyproject.toml", '[project]\nname = "x"\n')
    return tmp_path


# --- classification and rules -------------------------------------------------

@pytest.mark.parametrize("rel,kind", [
    ("README.md", "docs"),
    ("docs/img/x.json", "docs"),
    ("LICENSE", "docs"),
    ("CMakeLists.txt", "manifest"),
    ("requirements-dev.txt", "manifest"),
    ("pyproject.toml", "manifest"),
    ("data/users.json", "other"),
    (".gitignore", "other"),
    ("web/index.html", "other"),
])
def test_classify(rel, kind):
    assert classify(rel) == kind


def test_first_matching_rule_wins():
    cfg = Config(rules=[Rule("src/core/**", level=0), Rule("src/**", level=2)])
    assert cfg.resolve("src/core/a.py").level == 0
    assert cfg.resolve("src/other/a.py").level == 2
    assert cfg.resolve("lib/a.py").level == 1
    assert cfg.resolve("src/core/a.py").explicit
    assert not cfg.resolve("lib/a.py").explicit


# --- docs, other files, levels -----------------------------------------------

def test_docs_and_data_are_listed_without_content(project):
    es = by_path(build(project, Config()))
    assert es["README.md"].text is None and es["README.md"].lines == 50
    assert es["docs/guide.md"].text is None
    assert es["data.json"].text is None
    assert es["pyproject.toml"].text is not None  # manifests stay in full


def test_flags_include_docs_and_other(project):
    es = by_path(build(project, Config(include_docs=True, include_other=True)))
    assert es["README.md"].text
    assert es["data.json"].text


def test_explicit_rule_includes_file(project):
    es = by_path(build(project, Config(rules=[Rule("docs/**", level=2)])))
    assert es["docs/guide.md"].text
    assert es["README.md"].text is None


def test_level_4_is_tree_only(project):
    es = build(project, Config(rules=[Rule("**", level=4)]))
    assert all(e.text is None for e in es)


def test_size_guard(tmp_path):
    write(tmp_path, "big.txt", "x" * 5000)
    (tmp_path / "big.bin").write_bytes(b"\0" * 5000)
    write(tmp_path, "ok.py", "x = 1\n")
    es = by_path(build(tmp_path, Config(max_file_bytes=1000)))
    assert "big.bin" not in es  # large binaries are ignored silently
    assert es["big.txt"].text is None and "too large" in es["big.txt"].note
    assert es["ok.py"].text is not None


def test_output_is_deterministic(project):
    a = render("p", build(project, Config()), __version__)
    b = render("p", build(project, Config()), __version__)
    assert a == b


# --- budget ---------------------------------------------------------------------

def test_budget_is_noop_when_it_fits(project):
    cfg = Config()
    es = build(project, cfg)
    m = measure()
    info = fit_budget(project, es, cfg, m(es) + 100, m)
    assert info.met
    assert not any(e.lowered_from for e in es)


def test_budget_meets_target(project):
    cfg = Config()
    es = build(project, cfg)
    m = measure()
    full = m(es)
    info = fit_budget(project, es, cfg, full // 2, m)
    assert info.met and info.final_tokens <= full // 2
    assert any(e.lowered_from for e in es)


def test_budget_lowers_pinned_files_last(project):
    cfg = Config(rules=[Rule("core/**", level=1)])
    es = build(project, cfg)
    m = measure()
    info = fit_budget(project, es, cfg, m(es) - 200, m)
    assert info.met
    assert not any(e.lowered_from for e in es if e.path.startswith("core/"))
    assert any(e.lowered_from for e in es if e.path.startswith("src/"))


def test_budget_reports_when_impossible(project):
    cfg = Config()
    es = build(project, cfg)
    info = fit_budget(project, es, cfg, 1, measure())
    assert not info.met
    assert all(e.text is None for e in es)


# --- stats and cli -----------------------------------------------------------------

def test_stats_levels_never_increase(project):
    rows = compute_stats(project, Config(), depth=1)
    for row in rows.values():
        assert row[0] >= row[1] >= row[2] >= row[3]


def test_cli_writes_bundle(project, tmp_path_factory):
    out = tmp_path_factory.mktemp("out") / "bundle.md"
    assert main([str(project), "-o", str(out), "--no-config"]) == 0
    text = out.read_text(encoding="utf-8")
    assert "## Directory tree" in text and "## Report" in text


def test_cli_budget_flag(project, tmp_path_factory):
    out = tmp_path_factory.mktemp("out") / "bundle.md"
    assert main([str(project), "-o", str(out), "--budget", "1500"]) == 0
    assert "Budget:" in out.read_text(encoding="utf-8")