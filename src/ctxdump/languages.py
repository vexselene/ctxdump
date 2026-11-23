from __future__ import annotations

import importlib
import os
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Lang:
    name: str
    extensions: tuple[str, ...]
    module: str                      # grammar package to import
    func_types: frozenset[str]       # nodes whose body can be stripped
    item_types: frozenset[str]       # nodes checked for privacy at level 3
    style: str                       # "python" or "brace"
    is_private: Callable[[object, bytes], bool]
    comment_types: frozenset[str] = frozenset({"comment"})
    loader: str = "language"         # function name inside the grammar module


def _text(node, data: bytes) -> bytes:
    return data[node.start_byte:node.end_byte]


def _py_private(node, data: bytes) -> bool:
    name = node.child_by_field_name("name")
    if name is None:
        return False
    n = _text(name, data)
    return n.startswith(b"_") and not (n.startswith(b"__") and n.endswith(b"__"))


def _go_private(node, data: bytes) -> bool:
    name = node.child_by_field_name("name")
    if name is None:
        return False
    n = _text(name, data)
    if n in (b"main", b"init"):
        return False
    return not n[:1].decode("utf-8", "replace").isupper()


def _java_private(node, data: bytes) -> bool:
    for c in node.children:
        if c.type == "modifiers":
            return any(g.type == "private" for g in c.children)
    return False

def _rs_private(node, data: bytes) -> bool:
    parent = node.parent
    if parent is not None and parent.type == "declaration_list":
        owner = parent.parent
        if owner is not None:
            if owner.type == "trait_item":
                return False  # trait members follow the trait's visibility
            if owner.type == "impl_item" and owner.child_by_field_name("trait") is not None:
                return False  # trait impls are public by definition
    if node.type == "mod_item" and node.child_by_field_name("body") is None:
        return False  # `mod foo;` declarations show crate structure
    if node.type == "function_item":
        name = node.child_by_field_name("name")
        if name is not None and _text(name, data) == b"main":
            return False
    for c in node.children:
        if c.type == "visibility_modifier":
            return _text(c, data) != b"pub"  # pub(crate) etc. count as private
    return True

LANGS: list[Lang] = [
    Lang(
        name="python",
        extensions=(".py", ".pyi"),
        module="tree_sitter_python",
        func_types=frozenset({"function_definition"}),
        item_types=frozenset({"function_definition", "class_definition"}),
        style="python",
        is_private=_py_private,
    ),
    Lang(
        name="go",
        extensions=(".go",),
        module="tree_sitter_go",
        func_types=frozenset({"function_declaration", "method_declaration"}),
        item_types=frozenset({"function_declaration", "method_declaration"}),
        style="brace",
        is_private=_go_private,
    ),
    Lang(
        name="java",
        extensions=(".java",),
        module="tree_sitter_java",
        func_types=frozenset({
            "method_declaration",
            "constructor_declaration",
            "compact_constructor_declaration",
        }),
        item_types=frozenset({
            "method_declaration",
            "constructor_declaration",
            "class_declaration",
            "interface_declaration",
            "enum_declaration",
            "record_declaration",
        }),
        style="brace",
                is_private=_java_private,
        comment_types=frozenset({"line_comment", "block_comment"}),
    ),
    Lang(
        name="rust",
        extensions=(".rs",),
        module="tree_sitter_rust",
        func_types=frozenset({"function_item"}),
        item_types=frozenset({
            "function_item",
            "struct_item",
            "enum_item",
            "trait_item",
            "type_item",
            "const_item",
            "static_item",
            "mod_item",
        }),
        style="brace",
        is_private=_rs_private,
        # attributes are siblings above an item, so they are removed with it
        comment_types=frozenset({"line_comment", "block_comment", "attribute_item"}),
    ),
]

_BY_EXT = {ext: lang for lang in LANGS for ext in lang.extensions}
_PARSERS: dict[str, object] = {}


def lang_for(path: str) -> Lang | None:
    return _BY_EXT.get(os.path.splitext(path)[1].lower())


def get_parser(lang: Lang):
    parser = _PARSERS.get(lang.name)
    if parser is None:
        from tree_sitter import Language, Parser

        module = importlib.import_module(lang.module)
        parser = Parser(Language(getattr(module, lang.loader)()))
        _PARSERS[lang.name] = parser
    return parser