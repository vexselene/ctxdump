from __future__ import annotations

import os
from collections import Counter
from typing import TYPE_CHECKING

from .core import Entry

if TYPE_CHECKING:
    from .budget import BudgetInfo

_REASONS = {"docs": "likely docs", "other": "unsupported file type"}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _label(e: Entry) -> str:
    if e.text is None:
        if e.lines:
            reason = e.note or _REASONS.get(e.kind, "")
            return f"[{_plural(e.lines, 'line')}, content omitted: {reason}]"
        return "[tree only]" + (f" ({e.note})" if e.note else "")
    label = f"[L{e.level} · ~{e.tokens} tok]"
    return label + (f" ({e.note})" if e.note else "")


def _tree_lines(entries: list[Entry]) -> list[str]:
    tree: dict = {}
    for e in entries:
        node = tree
        parts = e.path.split("/")
        for p in parts[:-1]:
            node = node.setdefault(p + "/", {})
        node[parts[-1]] = e

    lines: list[str] = []

    def walk(node: dict, depth: int) -> None:
        for key in sorted(node, key=lambda k: (not k.endswith("/"), k.lower())):
            val = node[key]
            pad = "  " * depth
            if isinstance(val, dict):
                lines.append(f"{pad}{key}")
                walk(val, depth + 1)
            else:
                lines.append(f"{pad}{key}  {_label(val)}")

    walk(tree, 0)
    return lines


def _fence(text: str) -> str:
    f = "```"
    while f in text:
        f += "`"
    return f


def _move(e: Entry) -> str:
    to = "tree only" if e.text is None else f"L{e.level}"
    return f"{e.lowered_from} → {to}"


def _budget_lines(entries: list[Entry], budget: BudgetInfo) -> list[str]:
    state = "met" if budget.met else "NOT met"
    out = [f"- Budget: ~{budget.final_tokens:,} of {budget.target:,} tokens ({state})"]
    lowered = [e for e in entries if e.lowered_from]
    if lowered:
        groups = Counter(_move(e) for e in lowered)
        out.append("- Lowered to fit: " + ", ".join(f"{k} ({v})" for k, v in sorted(groups.items())))
        out += [f"  - `{e.path}`: {_move(e)}" for e in lowered[:25]]
        if len(lowered) > 25:
            out.append(f"  - ... and {len(lowered) - 25} more")
    return out


def _tag(e: Entry) -> str:
    return e.lang or os.path.splitext(e.path)[1].lstrip(".")


def file_lines(path: str, level: int, tag: str, text: str, piece: str | None = None) -> list[str]:
    """One file's block in the bundle. `piece` marks a slice of a file that was split across parts."""
    fence = _fence(text)
    attrs = f'path="{path}" level="{level}"' + (f' piece="{piece}"' if piece else "")
    return [f"<file {attrs}>", f"{fence}{tag}", text.rstrip("\n"), fence, "</file>", ""]


def entry_lines(e: Entry) -> list[str]:
    return file_lines(e.path, e.level, _tag(e), e.text)


def tree_section(entries: list[Entry]) -> list[str]:
    return ["## Directory tree", "", "```text", *_tree_lines(entries), "```", ""]


def report_section(entries: list[Entry], budget: BudgetInfo | None = None) -> list[str]:
    omitted = sum(e.omitted_lines for e in entries)
    notes = [e for e in entries if e.note]
    withheld = {
        k: sum(1 for e in entries if e.text is None and e.lines and e.kind == k and not e.note)
        for k in ("docs", "other")
    }
    out = ["## Report", "", f"- Lines omitted from stripped bodies or removed items: {omitted}"]
    if budget is not None:
        out += _budget_lines(entries, budget)
    if withheld["docs"]:
        out.append(f"- {_plural(withheld['docs'], 'docs file')} listed without content (`--with-docs` to include them)")
    if withheld["other"]:
        out.append(f"- {_plural(withheld['other'], 'file')} of unsupported types listed without content (`--with-other` to include them)")
    if notes:
        out += [f"- `{e.path}`: {e.note}" for e in notes]
    else:
        out.append("- No warnings.")
    return out


def render(name: str, entries: list[Entry], version: str, budget: BudgetInfo | None = None) -> str:
    with_text = [e for e in entries if e.text is not None]
    total = sum(e.tokens for e in with_text)

    out = [
        f"# {name}",
        "",
        f"> ctxdump {version} · {len(entries)} files listed · "
        f"{len(with_text)} with content · ~{total} tokens",
        "",
        *tree_section(entries),
        "## Files",
        "",
    ]
    for e in with_text:
        out += entry_lines(e)
    out += report_section(entries, budget)
    return "\n".join(out) + "\n"