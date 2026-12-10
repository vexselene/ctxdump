from __future__ import annotations

import os
from dataclasses import dataclass

from .core import Entry
from .render import _tag, _tree_lines, entry_lines, file_lines, legend_lines, level_name, render, report_section
from .tokens import estimate_tokens

RESERVE = 70  # tokens kept free in every part for its heading, "## Files" and the continuation note


@dataclass
class Part:
    index: int
    count: int
    text: str
    tokens: int
    files: int            # files with content in this part (a file split across parts counts in each)


@dataclass
class _Unit:
    kind: str             # "tree", "file" or "report"
    text: str
    path: str | None = None


def part_name(name: str, index: int, count: int) -> str:
    """notes.md -> notes.part-2-of-3.md (unchanged when there is a single part)."""
    if count == 1:
        return name
    stem, ext = os.path.splitext(name)
    return f"{stem}.part-{index}-of-{count}{ext}"


def _tokens(chars: int) -> int:
    return (chars + 3) // 4


def _chunk_lines(lines: list[str], capacity_tokens: int, overhead_chars: int) -> list[list[str]]:
    """Group lines so each group's text stays within the capacity. Lines are never cut."""
    groups: list[list[str]] = [[]]
    used = overhead_chars
    for line in lines:
        cost = len(line) + 1
        if groups[-1] and _tokens(used + cost) > capacity_tokens:
            groups.append([])
            used = overhead_chars
        groups[-1].append(line)
        used += cost
    return groups


def _tree_units(entries: list[Entry], capacity: int) -> list[_Unit]:
    lines = _tree_lines(entries)
    units = []
    for k, group in enumerate(_chunk_lines(lines, capacity, 60), 1):
        title = "## Directory tree" if k == 1 else "## Directory tree (continued)"
        units.append(_Unit("tree", "\n".join([title, "", "```text", *group, "```", ""]) + "\n"))
    return units


def _file_units(e: Entry, capacity: int) -> list[_Unit]:
    block = "\n".join(entry_lines(e)) + "\n"
    if _tokens(len(block)) <= capacity:
        return [_Unit("file", block, e.path)]
    # A file bigger than a whole part: cut it at line boundaries and label each piece.
    tag = _tag(e)
    name = level_name(e)
    wrapper = len("\n".join(file_lines(e.path, f"{name} · ~99,999 tokens", tag, "", "99 of 99"))) + 12
    pieces = _chunk_lines(e.text.rstrip("\n").split("\n"), capacity, wrapper)
    m = len(pieces)
    units = []
    for k, piece in enumerate(pieces, 1):
        text = "\n".join(piece)
        caption = f"{name} · ~{estimate_tokens(text):,} tokens"
        units.append(_Unit("file", "\n".join(file_lines(e.path, caption, tag, text, f"{k} of {m}")) + "\n", e.path))
    return units

def _assemble(name: str, version: str, index: int, count: int, units: list[_Unit], legend: list[str]) -> str:
    files = {u.path for u in units if u.kind == "file"}
    head = [f"# {name} · part {index} of {count}", "",
            f"> ctxdump {version} · part {index} of {count} · {len(files)} file{'' if len(files) == 1 else 's'} with content in this part"]
    if index == 1:
        head += [">", f"> This bundle is split into {count} parts. Parts 2 to {count} continue the file list."]
        if legend:
            head += [">", *legend]
    out = ["\n".join(head) + "\n\n"]
    files_heading = False
    for u in units:
        if u.kind == "file" and not files_heading:
            out.append("## Files\n\n")
            files_heading = True
        out.append(u.text)
    if index < count:
        out.append(f"---\n\n*Continued in part {index + 1} of {count}.*\n")
    return "".join(out)


def split_bundle(
    name: str, entries: list[Entry], version: str, limit: int, budget=None, full: str | None = None
) -> list[Part]:
    """Cut the bundle into parts of at most `limit` estimated tokens, between files wherever possible.

    Files stay whole unless one alone is bigger than a part. With a limit of 0, or when everything
    fits, the result is the single ordinary bundle.
    """
    with_text = [e for e in entries if e.text is not None]
    whole = full if full is not None else render(name, entries, version, budget)
    if limit <= 0 or estimate_tokens(whole) <= limit:
        return [Part(1, 1, whole, estimate_tokens(whole), len(with_text))]

    capacity = max(limit - RESERVE, 100)   # below this, parts could not hold even one small file
    units = _tree_units(entries, capacity)
    for e in with_text:
        units += _file_units(e, capacity)
    units.append(_Unit("report", "\n".join(report_section(entries, budget)) + "\n"))

    groups: list[list[_Unit]] = [[]]
    used = 0
    for u in units:
        cost = estimate_tokens(u.text)
        if groups[-1] and used + cost > capacity:
            groups.append([])
            used = 0
        groups[-1].append(u)
        used += cost

    n = len(groups)
    if n == 1:
        return [Part(1, 1, whole, estimate_tokens(whole), len(with_text))]
    legend = legend_lines(entries)
    parts = []
    for i, g in enumerate(groups, 1):
        text = _assemble(name, version, i, n, g, legend)
        parts.append(Part(i, n, text, estimate_tokens(text), len({u.path for u in g if u.kind == "file"})))
    return parts