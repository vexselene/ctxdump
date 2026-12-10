from __future__ import annotations

import re

import pytest

from ctxdump import __version__
from ctxdump.core import Entry
from ctxdump.render import render
from ctxdump.split import part_name, split_bundle
from ctxdump.tokens import estimate_tokens


def entry(path: str, lines: int, width: int = 30, level: int = 1) -> Entry:
    text = "".join(f"line {i} of {path} " + "x" * width + "\n" for i in range(lines))
    return Entry(path, level, "python", text=text, tokens=estimate_tokens(text))


def project(files: int = 12, lines: int = 20) -> list[Entry]:
    return [entry(f"pkg/f{i:02d}.py", lines) for i in range(files)]


def file_blocks(text: str) -> list[str]:
    """Paths of the files whose content is in this text, in order."""
    return re.findall(r"^### `([^`]+)`", text, re.M)


def fences(text: str) -> int:
    return len(re.findall(r"^`{3,}", text, re.M))


def test_everything_in_one_part_is_the_ordinary_bundle():
    es = project()
    whole = render("p", es, __version__)
    for limit in (0, 10**6):
        parts = split_bundle("p", es, __version__, limit)
        assert len(parts) == 1 and parts[0].text == whole
        assert (parts[0].index, parts[0].count) == (1, 1)


@pytest.mark.parametrize("limit", [900, 1500, 3000])
def test_every_part_fits_and_nothing_is_lost_or_repeated(limit):
    es = project()
    parts = split_bundle("p", es, __version__, limit)
    assert len(parts) > 1
    assert all(p.tokens <= limit for p in parts)
    assert [p.index for p in parts] == list(range(1, len(parts) + 1))
    assert all(p.count == len(parts) for p in parts)
    seen = [path for p in parts for path in file_blocks(p.text)]
    assert seen == [e.path for e in es]                         # every file once, in order
    for p in parts:                                              # no block is cut in half
        assert fences(p.text) % 2 == 0
        assert p.text.startswith(f"# p · part {p.index} of {len(parts)}")


def test_tree_comes_first_and_report_comes_last():
    parts = split_bundle("p", project(), __version__, 1500)
    assert "## Directory tree" in parts[0].text and "## Directory tree" not in parts[1].text
    assert "## Report" in parts[-1].text and all("## Report" not in p.text for p in parts[:-1])
    assert "split into" in parts[0].text and "split into" not in parts[1].text
    assert "Continued in part 2" in parts[0].text and "Continued in part" not in parts[-1].text


def test_a_file_bigger_than_a_part_is_cut_into_labelled_pieces():
    big = entry("big.py", 400, width=60)
    es = [entry("a.py", 3), big, entry("z.py", 3)]
    parts = split_bundle("p", es, __version__, 1200)
    pieces = [m for p in parts for m in re.findall(r"^### `big\.py` \(piece (\d+) of (\d+)\)", p.text, re.M)]
    assert len(pieces) > 1 and all(total == str(len(pieces)) for _, total in pieces)
    assert [int(k) for k, _ in pieces] == list(range(1, len(pieces) + 1))
    # the pieces put back together are the original file
    body = []
    for p in parts:
        for m in re.finditer(r"### `big\.py`[^\n]*\n\n\*[^\n]*\*\n\n```python\n(.*?)\n```\n", p.text, re.S):
            body.append(m.group(1))
    assert "\n".join(body) == big.text.rstrip("\n")
    assert all(p.tokens <= 1200 for p in parts)


def test_a_huge_tree_is_spread_across_parts_too():
    es = [entry(f"d{i // 20}/f{i}.py", 1, width=5) for i in range(400)]
    parts = split_bundle("p", es, __version__, 700)
    assert "## Directory tree (continued)" in parts[1].text
    listed = [line.strip().split("  ")[0] for p in parts for line in p.text.splitlines() if re.match(r"\s+f\d+\.py  \[", line)]
    assert len(listed) == 400 and len(set(listed)) == 400
    assert all(p.tokens <= 700 for p in parts)


def test_absurdly_small_limits_still_finish():
    parts = split_bundle("p", project(files=3), __version__, 50)
    assert len(parts) >= 1 and all(p.text for p in parts)


def test_files_without_content_cost_nothing():
    es = project(files=4) + [Entry("docs/README.md", 1, None, kind="docs", lines=40)]
    parts = split_bundle("p", es, __version__, 800)
    assert "README.md" in parts[0].text and not any("### `docs/README.md`" in p.text for p in parts)


def test_part_names():
    assert part_name("notes.md", 1, 1) == "notes.md"
    assert part_name("notes.ctxdump.md", 2, 3) == "notes.ctxdump.part-2-of-3.md"
    assert part_name("notes", 1, 2) == "notes.part-1-of-2"