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
    loader: str = "language"         # function name inside the grammar module
    exports_only: bool = False       # top-level privacy is decided by `export`
    body_child_types: frozenset[str] = frozenset()  # fallback when the grammar has no "body" field
    tolerate_errors: bool = False    # strip what parses cleanly even if the file has errors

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

_JS_FUNCS = frozenset({
    "function_declaration",
    "generator_function_declaration",
    "function_expression",
    "generator_function",
    "arrow_function",
    "method_definition",
})

_JS_TOP = frozenset({
    "function_declaration",
    "generator_function_declaration",
    "class_declaration",
    "abstract_class_declaration",
    "lexical_declaration",
    "variable_declaration",
    "interface_declaration",
    "type_alias_declaration",
    "enum_declaration",
    "function_signature",
})

_JS_ITEMS = frozenset({
    "function_declaration",
    "generator_function_declaration",
    "class_declaration",
    "lexical_declaration",
    "variable_declaration",
    "method_definition",
    "field_definition",
})

_TS_ITEMS = _JS_ITEMS | frozenset({
    "abstract_class_declaration",
    "interface_declaration",
    "type_alias_declaration",
    "enum_declaration",
    "function_signature",
    "public_field_definition",
})


def _js_private(node, data: bytes) -> bool:
    if node.type in _JS_TOP:
        parent = node.parent
        return parent is not None and parent.type == "program"  # not wrapped in `export`
    # class members: `private` keyword or a #name
    name = node.child_by_field_name("name")
    if name is None:
        name = node.child_by_field_name("property")
    if name is not None and name.type == "private_property_identifier":
        return True
    for c in node.children:
        if c.type == "accessibility_modifier":
            return _text(c, data) == b"private"
    return False

def _kt_private(node, data: bytes) -> bool:
    for c in node.children:
        if c.type == "modifiers":
            return any(
                g.type == "visibility_modifier" and _text(g, data) == b"private"
                for g in c.children
            )
    return False

def _has_static(node, data: bytes) -> bool:
    return any(
        c.type == "storage_class_specifier" and _text(c, data) == b"static"
        for c in node.children
    )


def _c_private(node, data: bytes) -> bool:
    return _has_static(node, data)


def _cpp_private(node, data: bytes) -> bool:
    p = node.parent
    while p is not None:  # anything inside an anonymous namespace is file-local
        if p.type == "namespace_definition" and p.child_by_field_name("name") is None:
            return True
        p = p.parent
    parent = node.parent
    member = parent if parent is not None and parent.type == "template_declaration" else node
    container = member.parent
    if container is not None and container.type == "field_declaration_list":
        owner = container.parent
        access = "private" if owner is not None and owner.type == "class_specifier" else "public"
        for sib in container.children:
            if sib.start_byte >= member.start_byte:
                break
            if sib.type == "access_specifier":
                access = _text(sib, data).decode("utf-8", "replace").strip(": \t\n")
        return access == "private"
    return _has_static(node, data)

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
    Lang(
        name="javascript",
        extensions=(".js", ".jsx", ".mjs", ".cjs"),
        module="tree_sitter_javascript",
        func_types=_JS_FUNCS,
        item_types=_JS_ITEMS,
        style="brace",
        is_private=_js_private,
        exports_only=True,
    ),
    Lang(
        name="typescript",
        extensions=(".ts", ".mts", ".cts"),
        module="tree_sitter_typescript",
        loader="language_typescript",
        func_types=_JS_FUNCS,
        item_types=_TS_ITEMS,
        style="brace",
        is_private=_js_private,
        exports_only=True,
    ),
    Lang(
        name="tsx",
        extensions=(".tsx",),
        module="tree_sitter_typescript",
        loader="language_tsx",
        func_types=_JS_FUNCS,
        item_types=_TS_ITEMS,
        style="brace",
        is_private=_js_private,
        exports_only=True,
    ),
    Lang(
        name="kotlin",
        extensions=(".kt", ".kts"),
        module="tree_sitter_kotlin",
        func_types=frozenset({
            "function_declaration",
            "getter",
            "setter",
            "anonymous_initializer",
            "secondary_constructor",
        }),
        item_types=frozenset({
            "function_declaration",
            "class_declaration",
            "object_declaration",
            "property_declaration",
            "secondary_constructor",
            "type_alias",
        }),
        style="brace",
        is_private=_kt_private,
        comment_types=frozenset({"line_comment", "block_comment"}),
        body_child_types=frozenset({"function_body", "block"}),
    ),
    Lang(
        name="c",
        extensions=(".c",),
        module="tree_sitter_c",
        func_types=frozenset({"function_definition"}),
        item_types=frozenset({"function_definition", "declaration"}),
        style="brace",
        is_private=_c_private,
        tolerate_errors=True,
    ),
    Lang(
        name="cpp",
        extensions=(".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".ipp", ".inl", ".h"),
        module="tree_sitter_cpp",
        func_types=frozenset({"function_definition"}),
        item_types=frozenset({"function_definition", "field_declaration", "declaration"}),
        style="brace",
        is_private=_cpp_private,
        tolerate_errors=True,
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