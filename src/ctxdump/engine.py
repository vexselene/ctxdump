from __future__ import annotations

import re
from dataclasses import dataclass

from .languages import Lang, get_parser


class ParseError(Exception):
    pass


@dataclass
class StripResult:
    text: str
    omitted_lines: int
    had_errors: bool = False

# Nodes that wrap a deletable item and must be deleted along with it.
_WRAPPERS = ("decorated_definition", "template_declaration")
def _noun(n: int) -> str:
    return f"{n} line" + ("" if n == 1 else "s")


def _expand(data: bytes, start: int, end: int) -> tuple[int, int]:
    """Widen a deletion to whole lines when only whitespace surrounds it."""
    s = start
    while s > 0 and data[s - 1] in (32, 9):
        s -= 1
    if s == 0 or data[s - 1] == 10:
        e = end
        if e < len(data) and data[e] == 10:
            e += 1
        return s, e
    return start, end


def _comment_start(node, lang: Lang, data: bytes) -> int:
    """Start of the doc-comment block directly above a node (or the node itself)."""
    start, row = node.start_byte, node.start_point[0]
    prev = node.prev_sibling
    while prev is not None and prev.type in lang.comment_types and prev.end_point[0] >= row - 1:
        line_start = data.rfind(b"\n", 0, prev.start_byte) + 1
        if data[line_start:prev.start_byte].strip():
            break  # trailing comment of an earlier statement, not ours
        start, row = prev.start_byte, prev.start_point[0]
        prev = prev.prev_sibling
    return start


def _strip_brace(body, data: bytes, level: int, max_lines: int):
    srow, erow = body.start_point[0], body.end_point[0]
    if data[body.start_byte:body.start_byte + 1] == b"{":
        n = 1 if srow == erow else erow - srow - 1
    else:
        # expression body, e.g. an arrow function returning JSX
        n = erow - srow + 1
        if n == 1:
            return None
    if n <= 0 or (level == 1 and n <= max_lines):
        return None
    marker = f"{{ /* ... {_noun(n)} */ }}".encode()
    return body.start_byte, body.end_byte, marker, n

def _strip_python(body, data: bytes, level: int, max_lines: int):
    stmts = [c for c in body.named_children if c.type != "comment"]
    if not stmts:
        return None
    first = stmts[0]
    doc = None
    if (
        first.type == "expression_statement"
        and first.named_children
        and first.named_children[0].type == "string"
    ):
        doc = first
    rest = stmts[1:] if doc else stmts
    if not rest:
        return None  # nothing but a docstring
    last_row = body.end_point[0]
    n = last_row - (doc.end_point[0] if doc else body.start_point[0] - 1)
    if level == 1 and n <= max_lines:
        return None
    marker = f"...  # {_noun(n)}".encode()
    line_start = data.rfind(b"\n", 0, body.start_byte) + 1
    prefix = data[line_start:body.start_byte]
    if prefix.strip():  # one-liner: def f(): return 1
        return body.start_byte, body.end_byte, marker, n
    if doc:
        keep = data[body.start_byte:doc.end_byte]
        return body.start_byte, body.end_byte, keep + b"\n" + prefix + marker, n
    return body.start_byte, body.end_byte, marker, n

def _find_body(node, lang: Lang):
    found = node.child_by_field_name("body")
    if found is not None or not lang.body_child_types:
        return found
    for c in node.children:
        if c.type in lang.body_child_types:
            return c
    return None

def strip_source(data: bytes, lang: Lang, level: int, max_body_lines: int) -> StripResult:
    """Render a source file at level 1-3. Raises ParseError on syntax errors."""
    root = get_parser(lang).parse(data).root_node
    if root.has_error and not lang.tolerate_errors:
        raise ParseError("syntax errors")

    # Script-style files (e.g. CommonJS) have no `export`. Keep their top-level
    # items at level 3 instead of deleting everything.
    keep_top_level = lang.exports_only and not any(
        c.type == "export_statement" for c in root.children
    )

    edits: list[tuple[int, int, bytes, int]] = []
    stack = [root]
    while stack:
        node = stack.pop()

        # C/C++: macros cause local parse errors. Skip only the damaged nodes.
        if lang.tolerate_errors and node.has_error:
            if node.type in lang.func_types:
                if (
                    node.child_by_field_name("declarator") is None
                    or node.child_by_field_name("declarator").has_error
                    or node.child_by_field_name("body") is None
                ):
                    continue
            elif node.type in lang.item_types:
                continue

        if level >= 3 and node.type in lang.item_types and lang.is_private(node, data):
            if not (keep_top_level and node.parent == root):
                target = node
                parent = node.parent
                if parent is not None and parent.type in _WRAPPERS:
                    target = parent
                start = _comment_start(target, lang, data)
                end = target.end_byte
                if data[end:end + 1] == b";":
                    end += 1
                s, e = _expand(data, start, end)
                edits.append((s, e, b"", max(1, data.count(b"\n", s, e))))
                continue

        if node.type in lang.func_types:
            body = _find_body(node, lang)
            if body is not None:
                if lang.style == "python":
                    edit = _strip_python(body, data, level, max_body_lines)
                else:
                    edit = _strip_brace(body, data, level, max_body_lines)
                if edit:
                    edits.append(edit)
                continue

        stack.extend(node.children)

    edits.sort(key=lambda x: x[0])
    parts: list[bytes] = []
    pos = 0
    omitted = 0
    for s, e, rep, n in edits:
        if s < pos:
            continue
        parts.append(data[pos:s])
        parts.append(rep)
        pos = e
        omitted += n
    parts.append(data[pos:])

    text = b"".join(parts).decode("utf-8", "replace")
    if level >= 3:
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\{\n\n+", "{\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
    return StripResult(text, omitted, root.has_error)