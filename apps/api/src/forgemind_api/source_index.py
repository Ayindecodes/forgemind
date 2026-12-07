"""Parse-only source index for Python, JavaScript and TypeScript.

Reads files; never runs or imports repository code. Records top-level
declarations and imports so a name can be found at a commit, and so modules
can be ranked by how often they are imported.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

Kind = Literal[
    "function",
    "class",
    "variable",
    "type",
    "interface",
    "enum",
    "module",
]

MAX_DECLARATIONS = 20_000
MAX_IMPORTS = 40_000
MAX_PARSE_BYTES = 512_000
INDEX_LANGUAGES = frozenset({"Python", "JavaScript", "TypeScript"})

# Kept here so this module does not import inspection (inspection calls us).
_EXTENSIONS = {
    ".py": "Python",
    ".pyi": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".cts": "TypeScript",
}


class ReadableTree(Protocol):
    """The file map the indexer needs: sizes and a way to read bytes."""

    @property
    def sizes(self) -> Mapping[str, int]: ...

    def read_bytes(self, path: str, limit: int) -> bytes | None: ...


def language_of(path: str) -> str | None:
    lower = path.lower()
    for extension, language in _EXTENSIONS.items():
        if lower.endswith(extension):
            return language
    return None


# JS/TS forms at column 0 only: nested bodies are out of scope for this index.
JS_FROM_IMPORT = re.compile(
    r"""(?:^|\n)(?:import|export)\s+(?:type\s+)?(?:[\w*{}\s,$]+?\s+from\s+)?['"]([^'"]+)['"]"""
)
JS_SIDE_EFFECT = re.compile(r"""(?:^|\n)import\s+['"]([^'"]+)['"]""")
JS_REQUIRE = re.compile(
    r"""(?:^|\n)(?:(?:const|let|var)\s+\w+\s*=\s*)?require\s*\(\s*['"]([^'"]+)['"]\s*\)"""
)
JS_EXPORT_FUNCTION = re.compile(
    r"""(?:^|\n)export\s+(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)"""
)
JS_EXPORT_CLASS = re.compile(
    r"""(?:^|\n)export\s+(?:default\s+)?class\s+([A-Za-z_$][\w$]*)"""
)
JS_EXPORT_CONST = re.compile(
    r"""(?:^|\n)export\s+(?:declare\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)"""
)
JS_EXPORT_TYPE = re.compile(
    r"""(?:^|\n)export\s+(?:declare\s+)?(?:type|interface|enum)\s+([A-Za-z_$][\w$]*)"""
)
JS_FUNCTION = re.compile(
    r"""(?:^|\n)(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\("""
)
JS_CLASS = re.compile(r"""(?:^|\n)class\s+([A-Za-z_$][\w$]*)\b""")
JS_CONST = re.compile(
    r"""(?:^|\n)(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*="""
)


@dataclass(frozen=True)
class Declaration:
    name: str
    kind: Kind
    path: str
    line: int


@dataclass(frozen=True)
class ImportRef:
    """One import site: `specifier` as written, resolved `target` when local."""

    specifier: str
    path: str
    line: int
    target: str | None = None


@dataclass(frozen=True)
class SourceIndex:
    declarations: tuple[Declaration, ...]
    imports: tuple[ImportRef, ...]
    files_parsed: int
    lines: int
    failed: tuple[tuple[str, str], ...]  # path, reason

    @property
    def empty(self) -> bool:
        return (
            not self.declarations
            and not self.imports
            and not self.failed
            and self.files_parsed == 0
        )


def index_tree(tree: ReadableTree) -> SourceIndex:
    """Parses every Python/JS/TS file in `tree` for declarations and imports."""
    declarations: list[Declaration] = []
    imports: list[ImportRef] = []
    failed: list[tuple[str, str]] = []
    parsed = 0
    lines = 0
    code_paths = [
        path for path in sorted(tree.sizes) if language_of(path) in INDEX_LANGUAGES
    ]
    for path in code_paths:
        if len(declarations) >= MAX_DECLARATIONS and len(imports) >= MAX_IMPORTS:
            failed.append((path, "the source index is full"))
            continue
        raw = tree.read_bytes(path, MAX_PARSE_BYTES)
        if raw is None:
            failed.append((path, "the file could not be opened"))
            continue
        if len(raw) >= MAX_PARSE_BYTES and tree.sizes.get(path, 0) > MAX_PARSE_BYTES:
            failed.append(
                (path, f"larger than the {MAX_PARSE_BYTES // 1000} kB parse limit")
            )
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            failed.append((path, "not valid UTF-8"))
            continue
        language = language_of(path)
        try:
            if language == "Python":
                file_decls, file_imports = parse_python(path, text)
            else:
                file_decls, file_imports = parse_javascript(path, text)
        except SyntaxError as error:
            reason = error.msg or "syntax error"
            failed.append((path, reason))
            continue
        except Exception as error:
            # Name the file and keep indexing the rest of the tree.
            failed.append((path, f"could not be parsed ({type(error).__name__})"))
            continue
        parsed += 1
        lines += text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        room_d = MAX_DECLARATIONS - len(declarations)
        room_i = MAX_IMPORTS - len(imports)
        declarations.extend(file_decls[:room_d])
        imports.extend(file_imports[:room_i])
        if len(file_decls) > room_d or len(file_imports) > room_i:
            failed.append((path, "the source index is full"))
            break
    resolved = tuple(resolve_import(item, tree) for item in imports)
    return SourceIndex(
        declarations=tuple(declarations),
        imports=resolved,
        files_parsed=parsed,
        lines=lines,
        failed=tuple(failed),
    )


def parse_python(path: str, text: str) -> tuple[list[Declaration], list[ImportRef]]:
    tree = ast.parse(text, filename=path)
    declarations: list[Declaration] = []
    imports: list[ImportRef] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            declarations.append(Declaration(node.name, "function", path, node.lineno))
        elif isinstance(node, ast.ClassDef):
            declarations.append(Declaration(node.name, "class", path, node.lineno))
        elif isinstance(node, ast.Assign):
            seen: set[str] = set()
            for target in node.targets:
                for name in _python_names(target):
                    if name in seen:
                        continue
                    seen.add(name)
                    declarations.append(
                        Declaration(name, "variable", path, node.lineno)
                    )
        elif isinstance(node, ast.AnnAssign):
            for name in _python_names(node.target):
                declarations.append(Declaration(name, "variable", path, node.lineno))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(ImportRef(alias.name, path, node.lineno, target=None))
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            # Relative imports keep leading dots for resolution.
            prefix = "." * (node.level or 0)
            specifier = f"{prefix}{module}" if module or prefix else "."
            imports.append(ImportRef(specifier, path, node.lineno, target=None))
    return declarations, imports


def _python_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        names: list[str] = []
        for element in node.elts:
            names.extend(_python_names(element))
        return names
    return []


def parse_javascript(path: str, text: str) -> tuple[list[Declaration], list[ImportRef]]:
    declarations: list[Declaration] = []
    imports: list[ImportRef] = []
    seen_decl: set[tuple[str, int]] = set()

    def add_decl(name: str, kind: Kind, start: int) -> None:
        line = text.count("\n", 0, start) + 1
        mark = (name, line)
        if mark in seen_decl:
            return
        seen_decl.add(mark)
        declarations.append(Declaration(name, kind, path, line))

    def add_import(specifier: str, start: int) -> None:
        line = text.count("\n", 0, start) + 1
        imports.append(ImportRef(specifier, path, line, target=None))

    for match in JS_FROM_IMPORT.finditer(text):
        add_import(match.group(1), match.start(1))
    for match in JS_SIDE_EFFECT.finditer(text):
        add_import(match.group(1), match.start(1))
    for match in JS_REQUIRE.finditer(text):
        add_import(match.group(1), match.start(1))

    for match in JS_EXPORT_FUNCTION.finditer(text):
        add_decl(match.group(1), "function", match.start(1))
    for match in JS_EXPORT_CLASS.finditer(text):
        add_decl(match.group(1), "class", match.start(1))
    for match in JS_EXPORT_CONST.finditer(text):
        add_decl(match.group(1), "variable", match.start(1))
    for match in JS_EXPORT_TYPE.finditer(text):
        kind: Kind = "type"
        snippet = text[match.start() : match.start() + 40]
        if "interface" in snippet:
            kind = "interface"
        elif "enum" in snippet:
            kind = "enum"
        add_decl(match.group(1), kind, match.start(1))
    for match in JS_FUNCTION.finditer(text):
        add_decl(match.group(1), "function", match.start(1))
    for match in JS_CLASS.finditer(text):
        add_decl(match.group(1), "class", match.start(1))
    for match in JS_CONST.finditer(text):
        add_decl(match.group(1), "variable", match.start(1))
    return declarations, imports


def resolve_import(item: ImportRef, tree: ReadableTree) -> ImportRef:
    """Resolves a relative import to a repository path when one exists."""
    specifier = item.specifier
    if not specifier.startswith("."):
        return item
    directory = parent_of(item.path)
    # Leading dots are parent hops; the rest is a module or file path.
    hops = len(specifier) - len(specifier.lstrip("."))
    rest = specifier[hops:].lstrip("/")
    # Python relative modules use dots (`..core.engine`); JS uses slashes.
    if language_of(item.path) == "Python" and rest:
        rest = rest.replace(".", "/")
    base = directory
    for _ in range(max(hops - 1, 0)):
        base = parent_of(base)
    candidate = join_path(base, rest) if rest else base
    target = pick_module_file(candidate, tree)
    return ImportRef(item.specifier, item.path, item.line, target)


def pick_module_file(candidate: str, tree: ReadableTree) -> str | None:
    if not candidate:
        return None
    if candidate in tree.sizes:
        return candidate
    for suffix in (
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        "/index.ts",
        "/index.tsx",
        "/index.js",
        "/index.jsx",
        "/__init__.py",
    ):
        path = candidate if suffix.startswith("/") else candidate + suffix
        if path.startswith("/"):
            path = candidate.rstrip("/") + suffix
        if path in tree.sizes:
            return path
    return None


def parent_of(path: str) -> str:
    if "/" not in path:
        return ""
    return path.rsplit("/", 1)[0]


def join_path(directory: str, name: str) -> str:
    if not directory:
        return name
    if not name:
        return directory
    return f"{directory}/{name}"


def fan_in_by_path(index: SourceIndex) -> dict[str, int]:
    """How many import sites resolve to each path."""
    counts: dict[str, int] = {}
    for item in index.imports:
        if item.target is None:
            continue
        counts[item.target] = counts.get(item.target, 0) + 1
    return counts


def rank_modules_by_imports(
    modules: list[dict[str, object]],
    code_paths: Iterable[str],
    fan_in: dict[str, int],
) -> list[dict[str, object]]:
    """Re-ranks directory modules by how often their files are imported.

    Each imported path counts toward the most specific listed module that
    contains it, so a parent directory does not inherit its children's score.
    """
    if not modules:
        return modules
    directories = [str(module.get("path") or "") for module in modules]
    scores: dict[str, int] = {directory: 0 for directory in directories}
    known = set(code_paths)

    def owner_of(path: str) -> str | None:
        matching = [
            directory
            for directory in directories
            if path == directory or path.startswith(f"{directory}/")
        ]
        if not matching:
            return None
        return max(matching, key=len)

    for path, count in fan_in.items():
        if path not in known and not any(
            path == directory or path.startswith(f"{directory}/")
            for directory in directories
        ):
            continue
        owner = owner_of(path)
        if owner is not None:
            scores[owner] = scores.get(owner, 0) + count
    if not any(scores.values()):
        # No resolved imports yet: keep the size-based order and wording.
        return modules
    ranked = sorted(
        modules,
        key=lambda module: (
            -scores.get(str(module.get("path") or ""), 0),
            str(module.get("path") or ""),
        ),
    )
    top = scores.get(str(ranked[0].get("path") or ""), 0)
    updated: list[dict[str, object]] = []
    for module in ranked:
        directory = str(module.get("path") or "")
        score = scores.get(directory, 0)
        name = str(module.get("name") or Path(directory).name or directory)
        description = str(module.get("description") or "")
        if "imported" not in description:
            description = (
                f"{description.rstrip('.')} "
                f"({score} import{'s' if score != 1 else ''} into it)."
            ).strip()
        if score == 0 and module.get("importance") == "peripheral":
            importance = "peripheral"
        elif score == top and top > 0:
            importance = "core"
        elif score > 0:
            importance = "supporting"
        else:
            importance = str(module.get("importance") or "peripheral")
        updated.append(
            {
                **module,
                "name": name,
                "path": directory,
                "description": description,
                "importance": importance,
            }
        )
    order = {"core": 0, "supporting": 1, "peripheral": 2}
    updated.sort(
        key=lambda module: (
            order.get(str(module.get("importance")), 9),
            -scores.get(str(module.get("path") or ""), 0),
            str(module.get("path") or ""),
        )
    )
    return updated


def parse_concerns(index: SourceIndex) -> list[dict[str, object]]:
    if not index.failed:
        return []
    evidence = [{"path": path, "line": None} for path, _ in index.failed[:20]]
    detail_parts = [f"{path} ({reason})" for path, reason in index.failed[:8]]
    more = len(index.failed) - len(detail_parts)
    detail = (
        "Could not parse: "
        + "; ".join(detail_parts)
        + (f"; and {more} more." if more else ".")
    )
    return [
        {
            "title": "Some source files could not be parsed",
            "detail": detail,
            "evidence": evidence,
        }
    ]


def measured_sentence(index: SourceIndex) -> str:
    failed = len(index.failed)
    base = (
        f"Its source index covers {index.files_parsed} parsed "
        f"Python/JavaScript/TypeScript file"
        f"{'' if index.files_parsed == 1 else 's'} "
        f"({index.lines} lines), {len(index.declarations)} declaration"
        f"{'' if len(index.declarations) == 1 else 's'} and "
        f"{len(index.imports)} import site"
        f"{'' if len(index.imports) == 1 else 's'}"
    )
    if failed:
        return f"{base}; {failed} file{'s' if failed != 1 else ''} could not be parsed."
    return f"{base}."
