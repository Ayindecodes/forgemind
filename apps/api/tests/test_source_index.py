"""Parse-only source index: declarations, imports, fan-in, and failures."""

from __future__ import annotations

from pathlib import Path

from forgemind_api.source_index import (
    Declaration,
    ImportRef,
    SourceIndex,
    fan_in_by_path,
    index_tree,
    measured_sentence,
    parse_concerns,
    parse_javascript,
    parse_python,
    rank_modules_by_imports,
)


class MemoryTree:
    def __init__(self, files: dict[str, str]) -> None:
        self.files = files
        self.sizes = {path: len(content.encode()) for path, content in files.items()}

    def read_bytes(self, path: str, limit: int) -> bytes | None:
        text = self.files.get(path)
        if text is None:
            return None
        return text.encode()[:limit]


def test_python_top_level_declarations_and_imports() -> None:
    text = """\
import os
from .helpers import load

VALUE = 1
X, Y = 2, 3

def run(name: str) -> None:
    pass

class Worker:
    def method(self) -> None:
        pass
"""
    declarations, imports = parse_python("src/app.py", text)
    assert declarations == [
        Declaration("VALUE", "variable", "src/app.py", 4),
        Declaration("X", "variable", "src/app.py", 5),
        Declaration("Y", "variable", "src/app.py", 5),
        Declaration("run", "function", "src/app.py", 7),
        Declaration("Worker", "class", "src/app.py", 10),
    ]
    assert imports == [
        ImportRef("os", "src/app.py", 1),
        ImportRef(".helpers", "src/app.py", 2),
    ]


def test_python_chained_assignment_is_one_declaration() -> None:
    declarations, _ = parse_python("a.py", "X = X = 1\n")
    assert declarations == [Declaration("X", "variable", "a.py", 1)]


def test_javascript_exports_imports_and_types() -> None:
    text = """\
import { helper } from './helper';
import type { Id } from './types';
const side = require('../lib/util');

export function createApp() {}
export class Service {}
export const LIMIT = 3;
export type Id = string;
export interface Options {}
export enum Kind { A }

function local() {}
class Hidden {}
"""
    declarations, imports = parse_javascript("src/server.ts", text)
    names = {(item.name, item.kind) for item in declarations}
    assert ("createApp", "function") in names
    assert ("Service", "class") in names
    assert ("LIMIT", "variable") in names
    assert ("Id", "type") in names
    assert ("Options", "interface") in names
    assert ("Kind", "enum") in names
    assert ("local", "function") in names
    assert ("Hidden", "class") in names
    assert {item.specifier for item in imports} == {
        "./helper",
        "./types",
        "../lib/util",
    }


def test_nested_javascript_functions_are_not_indexed() -> None:
    text = """\
export function outer() {
  function inner() {}
  const nested = () => {};
  class Hidden {}
}

function top() {}
"""
    declarations, _ = parse_javascript("src/mod.ts", text)
    names = {item.name for item in declarations}
    assert names == {"outer", "top"}


def test_index_resolves_relative_imports_and_ranks_modules(tmp_path: Path) -> None:
    tree = MemoryTree(
        {
            "src/core/engine.py": "def run():\n    return 1\n",
            "src/core/__init__.py": "",
            "src/cli.py": "from .core.engine import run\n\ndef main():\n    run()\n",
            "src/api.py": "from .core import engine\n",
        }
    )
    index = index_tree(tree)
    assert Declaration("run", "function", "src/core/engine.py", 1) in index.declarations
    assert Declaration("main", "function", "src/cli.py", 3) in index.declarations
    targets = {item.target for item in index.imports if item.target}
    assert "src/core/engine.py" in targets
    fan_in = fan_in_by_path(index)
    assert fan_in["src/core/engine.py"] >= 1
    modules = rank_modules_by_imports(
        [
            {
                "name": "core",
                "path": "src/core",
                "description": "Engine.",
                "importance": "peripheral",
            },
            {
                "name": "cli",
                "path": "src",
                "description": "Entrypoints.",
                "importance": "supporting",
            },
        ],
        tree.sizes,
        fan_in,
    )
    assert modules[0]["path"] == "src/core"
    assert modules[0]["importance"] == "core"
    assert "import" in str(modules[0]["description"])


def test_unparsed_files_are_named_as_concerns() -> None:
    tree = MemoryTree({"broken.py": "def (\n", "ok.py": "X = 1\n"})
    index = index_tree(tree)
    assert index.files_parsed == 1
    assert index.failed and index.failed[0][0] == "broken.py"
    concerns = parse_concerns(index)
    assert concerns[0]["title"] == "Some source files could not be parsed"
    detail = str(concerns[0]["detail"])
    assert "broken.py" in detail
    assert measured_sentence(index).endswith("could not be parsed.")


def test_empty_index_sentence() -> None:
    index = SourceIndex(declarations=(), imports=(), files_parsed=0, lines=0, failed=())
    assert index.empty
    assert "0 parsed" in measured_sentence(index)
