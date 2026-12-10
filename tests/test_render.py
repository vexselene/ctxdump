from __future__ import annotations

import re

from ctxdump import __version__
from ctxdump.core import Entry
from ctxdump.render import render


def entry(path: str, text: str, level: int = 1, lang: str | None = "python", omitted: int = 0, note: str = "") -> Entry:
    return Entry(path, level, lang, text=text, tokens=max(1, len(text) // 4), omitted_lines=omitted, note=note)


def read_blocks(markdown: str) -> tuple[dict[str, str], list[str]]:
    """A fence-aware reader. Returns the code under each '### `path`' heading, and the lines outside any fence."""
    blocks: dict[str, str] = {}
    outside: list[str] = []
    current = None
    fence = None
    buf: list[str] = []
    for line in markdown.split("\n"):
        if fence is None:
            opened = re.match(r"^(`{3,})\S*$", line)
            if opened:
                fence, buf = opened.group(1), []
                continue
            outside.append(line)
            heading = re.match(r"^### `(.+?)`", line)
            if heading:
                current = heading.group(1)
        elif line == fence:
            if current is not None:
                blocks[current] = "\n".join(buf)
                current = None
            fence = None
        else:
            buf.append(line)
    assert fence is None, "a code fence was never closed"
    return blocks, outside


def test_each_file_is_a_heading_and_one_closed_fenced_block():
    es = [entry("a.py", "x = 1\ny = 2\n"), entry("web/b.js", "let a = 1;\n", lang=None)]
    md = render("proj", es, __version__)
    blocks, _ = read_blocks(md)
    assert blocks == {"a.py": "x = 1\ny = 2", "web/b.js": "let a = 1;"}
    assert "<file" not in md and "</file>" not in md
    assert "```python\nx = 1" in md and "```js\nlet a = 1;" in md


def test_content_containing_fences_is_still_one_block():
    text = "# Title\n\n```python\nprint(1)\n```\n\nmore\n"
    md = render("p", [entry("README.md", text, lang=None)], __version__)
    blocks, _ = read_blocks(md)
    assert blocks["README.md"] == text.rstrip("\n")
    assert "````md" in md                                    # the outer fence is longer than the inner one


def test_nothing_outside_a_fence_can_start_an_html_block():
    es = [entry("a.py", "<div>\n</div>\n", lang=None), entry("b.py", "x = 1\n", omitted=3)]
    _, outside = read_blocks(render("p", es, __version__))
    assert not [line for line in outside if line.lstrip().startswith("<")]


def test_captions_say_what_was_done_to_each_file():
    es = [
        entry("src/a.py", "def f(): ...\n", level=2, omitted=12),
        entry("pyproject.toml", "[project]\n", lang=None),
        entry("b.py", "x\n", level=1, note="parse errors, stripped where possible"),
    ]
    md = render("p", es, __version__)
    assert re.search(r"### `src/a\.py`\n\n\*signatures · ~\d+ tokens · 12 lines omitted\*", md)
    assert re.search(r"### `pyproject\.toml`\n\n\*full · ~\d+ tokens\*", md)
    assert "parse errors, stripped where possible*" in md


def test_the_legend_only_appears_when_something_was_left_out():
    plain = render("p", [entry("a.py", "x = 1\n")], __version__)
    stripped = render("p", [entry("a.py", "x = 1\n", omitted=4)], __version__)
    assert "left out to save space" not in plain
    assert "left out to save space" in stripped


def test_tree_labels_use_level_names_and_the_header_counts_files():
    es = [entry("a.py", "x\n", level=1), entry("pyproject.toml", "[p]\n", lang=None),
          Entry("README.md", 1, None, kind="docs", lines=9)]
    md = render("p", es, __version__)
    assert "[light · ~" in md and "[full · ~" in md
    assert "2 of 3 files with content" in md and md.startswith("# p\n")
    assert "Bundled by ctxdump" in md