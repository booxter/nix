"""Extract writable settings without loading the Audiobookshelf server."""

import json
import sys
from pathlib import Path

import tree_sitter_javascript
from tree_sitter import Language, Node, Parser, Query, QueryCursor

JAVASCRIPT = Language(tree_sitter_javascript.language())


def parse(path: Path) -> Node:
    root = Parser(JAVASCRIPT).parse(path.read_bytes()).root_node
    if root.has_error:
        raise ValueError(f"Cannot parse {path}")
    return root


def select(node: Node, pattern: str) -> list[Node]:
    query = Query(JAVASCRIPT, pattern)
    return QueryCursor(query).captures(node)["result"]


def text(node: Node) -> str:
    assert node.text is not None
    return node.text.decode()


def method(root: Node, name: str) -> Node:
    (body,) = select(
        root,
        f"""(method_definition name: (property_identifier) @name
            body: (statement_block) @result (#eq? @name "{name}"))""",
    )
    return body


def fields(node: Node, pattern: str) -> dict[str, str]:
    matches = QueryCursor(Query(JAVASCRIPT, pattern)).matches(node)
    return {text(m["key"][0]): m["value"][0].type for _, m in matches}


def extract(server: Path) -> dict[str, dict[str, str]]:
    settings = parse(server / "objects/settings/ServerSettings.js")
    keys = select(
        settings,
        """(variable_declarator name: (identifier) @name
             value: (new_expression arguments: (arguments
               (array (string (string_fragment) @result))))
             (#eq? @name "PATCHABLE_SETTINGS_KEYS"))""",
    )
    defaults = fields(
        method(settings, "constructor"),
        """(assignment_expression left: (member_expression object: (this)
             property: (property_identifier) @key) right: (_) @value)""",
    )
    auth = select(
        method(settings, "authenticationSettings"),
        """(return_statement (object (pair key: (property_identifier) @result
             value: (member_expression object: (this)))))""",
    )

    library = parse(server / "models/Library.js")
    # Only book libraries are managed. Upstream uses the else branch for books.
    (book,) = select(
        method(library, "getDefaultLibrarySettingsForMediaType"),
        """(if_statement condition: (parenthesized_expression
             (binary_expression operator: "===" right: (string (string_fragment) @kind)))
             alternative: (else_clause (statement_block (return_statement (object) @result)))
             (#eq? @kind "podcast"))""",
    )
    return {
        "server": {text(key): defaults[text(key)] for key in keys},
        "oidc": {text(key): defaults[text(key)] for key in auth},
        "library": fields(book, "(pair key: (property_identifier) @key value: (_) @value)"),
    }


def main() -> None:
    print(json.dumps(extract(Path(sys.argv[1]))))
