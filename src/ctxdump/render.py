from __future__ import annotations

import os

from .core import Entry


_REASONS = {"docs": "likely docs", "other": "unsupported file type"}


def _label(e: Entry) -> str:
    if e.text is None:
        if e.lines:
            reason = e.note or _REASONS.get(e.kind, "")
            noun = "line" if e.lines == 1 else "lines"
            return f"[{e.lines} {noun}, content omitted: {reason}]"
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


def render(name: str, entries: list[Entry], version: str) -> str:
    with_text = [e for e in entries if e.text is not None]
    total = sum(e.tokens for e in with_text)

    out = [
        f"# {name}",
        "",
        f"> ctxdump {version} · {len(entries)} files listed · "
        f"{len(with_text)} with content · ~{total} tokens",
        "",
        "## Directory tree",
        "",
        "```text",
        *_tree_lines(entries),
        "```",
        "",
        "## Files",
        "",
    ]

    for e in with_text:
        fence = _fence(e.text)
        tag = e.lang or os.path.splitext(e.path)[1].lstrip(".")
        out += [
            f'<file path="{e.path}" level="{e.level}">',
            f"{fence}{tag}",
            e.text.rstrip("\n"),
            fence,
            "</file>",
            "",
        ]

    omitted = sum(e.omitted_lines for e in entries)
    notes = [e for e in entries if e.note]
    withheld = {
        k: sum(1 for e in entries if e.text is None and e.lines and e.kind == k and not e.note)
        for k in ("docs", "other")
    }
    out += ["## Report", "", f"- Lines omitted from stripped bodies or removed items: {omitted}"]
    if withheld["docs"]:
        out.append(f"- {withheld['docs']} docs files listed without content (`--with-docs` to include them)")
    if withheld["other"]:
        out.append(f"- {withheld['other']} files of unsupported types listed without content (`--with-other` to include them)")
    if notes:
        out += [f"- `{e.path}`: {e.note}" for e in notes]
    else:
        out.append("- No warnings.")
    return "\n".join(out) + "\n"