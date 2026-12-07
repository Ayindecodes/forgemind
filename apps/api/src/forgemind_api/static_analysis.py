"""Static analysis over parsed Python, JavaScript and TypeScript source.

Each rule names what it claims, whether a match is the weakness itself or a
lead, and raises a finding with the rule, path and line. Nothing is run.
"""

from __future__ import annotations

import ast
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from forgemind_api.inspection import IGNORED_DIRECTORIES, scan
from forgemind_api.scanning import Raised, Scanned, Severity
from forgemind_api.source_index import INDEX_LANGUAGES, language_of

TOOL = "static-analysis"
MAX_SCAN_FILES = 8_000
MAX_PARSE_BYTES = 512_000
MAX_RAISED = 500
Claim = Literal["weakness", "lead"]
HTTP_CLIENTS = frozenset(
    {
        "requests.get",
        "requests.post",
        "requests.put",
        "requests.delete",
        "requests.request",
        "requests.head",
        "requests.patch",
        "httpx.get",
        "httpx.post",
        "httpx.request",
        "httpx.Client",
        "urllib3.request",
    }
)


@dataclass(frozen=True)
class Rule:
    """What one static-analysis rule claims about a match."""

    id: str
    title: str
    claim: Claim
    category: str
    severity: Severity
    confidence: Literal["confirmed", "likely", "suspected"]
    remediation: str
    detail: str


RULES: dict[str, Rule] = {
    "shell-command": Rule(
        id="shell-command",
        title="Command run through a shell",
        claim="weakness",
        category="subprocess",
        severity="high",
        confidence="confirmed",
        remediation=(
            "Pass an argument list to subprocess without shell=True, or use a "
            "library call that does not invoke a shell."
        ),
        detail=(
            "A process is started through a shell (os.system, os.popen, or "
            "subprocess with shell=True). The shell may interpret metacharacters "
            "in the command string."
        ),
    ),
    "code-eval": Rule(
        id="code-eval",
        title="Text evaluated as code",
        claim="weakness",
        category="injection",
        severity="high",
        confidence="confirmed",
        remediation=(
            "Replace eval/exec/Function with a parser, a whitelist, or a "
            "safe expression language."
        ),
        detail=(
            "Source text is passed to eval, exec, or Function, so an attacker "
            "who influences that text can run arbitrary code."
        ),
    ),
    "unsafe-deserialize": Rule(
        id="unsafe-deserialize",
        title="Unsafe deserialization",
        claim="weakness",
        category="deserialization",
        severity="high",
        confidence="confirmed",
        remediation=(
            "Use a data-only format (JSON) or a safe loader (yaml.safe_load, "
            "pickle only on trusted bytes)."
        ),
        detail=(
            "pickle, marshal, or yaml.load without a SafeLoader can construct "
            "objects and run code from the payload."
        ),
    ),
    "tls-verify-off": Rule(
        id="tls-verify-off",
        title="Certificate check turned off",
        claim="weakness",
        category="configuration",
        severity="high",
        confidence="confirmed",
        remediation=(
            "Leave TLS verification on; fix the trust store instead of "
            "disabling checks."
        ),
        detail=(
            "TLS certificate verification is disabled (verify=False or an "
            "unverified SSL context), so a network attacker can present any "
            "certificate."
        ),
    ),
    "html-assignment": Rule(
        id="html-assignment",
        title="HTML set from a value",
        claim="lead",
        category="xss",
        severity="medium",
        confidence="likely",
        remediation=(
            "Use textContent, a safe templating API, or sanitize HTML before "
            "assigning to the DOM."
        ),
        detail=(
            "A value is assigned into the HTML of the page (innerHTML or "
            "dangerouslySetInnerHTML). If that value is influenced by a user, "
            "it can become cross-site scripting; this match is a lead until "
            "the value's origin is checked."
        ),
    ),
    "sql-from-text": Rule(
        id="sql-from-text",
        title="Query assembled from text",
        claim="lead",
        category="injection",
        severity="high",
        confidence="likely",
        remediation=(
            "Use bound parameters (placeholders) instead of building the "
            "SQL string from values."
        ),
        detail=(
            "A database query is built by formatting or concatenating text. "
            "If any fragment is untrusted, this is SQL injection; the match "
            "is a lead until every fragment is shown to be fixed."
        ),
    ),
}


# JavaScript / TypeScript surface forms.
JS_EVAL = re.compile(
    r"""(?:^|[^\w$.])(?:eval|execScript)\s*\(|new\s+Function\s*\(|"""
    r"""set(?:Timeout|Interval)\s*\(\s*['"`]"""
)
JS_SHELL = re.compile(r"""(?:^|[^\w$.])exec(?:Sync)?\s*\(""")
JS_TLS = re.compile(
    r"""rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*['"]?0"""
)
JS_HTML = re.compile(
    r"""\.innerHTML\s*=|dangerouslySetInnerHTML\s*=|document\.write\s*\("""
)
JS_SQL = re.compile(
    r"""\.(?:query|execute|raw)\s*\(\s*(?:"""
    r"""`[^`]*\$\{|"""
    r"""['"][^'"]*['"]\s*\+|"""
    r"""['"][^'"]*\$\{)"""
)
# Comments and ordinary string interiors are blanked (length preserved) so
# regex rules do not fire on non-executable text. Template literals stay.
JS_NOISE = re.compile(
    r"""(?P<block>/\*[\s\S]*?\*/)|(?P<line>//[^\n]*)|"""
    r"""(?P<double>"(?:\\.|[^"\\])*")|(?P<single>'(?:\\.|[^'\\])*')"""
)


def scan_static(root: Path, max_files: int = MAX_SCAN_FILES) -> Scanned:
    """Runs the static-analysis rules over the checkout at `root`."""
    tree = scan(root, max_files, ignored=IGNORED_DIRECTORIES)
    raised: list[Raised] = []
    unread: list[str] = []
    stopped: str | None = (
        f"Only the first {len(tree.sizes):,} files were listed."
        if tree.truncated
        else None
    )
    for path in sorted(tree.sizes):
        language = language_of(path)
        if language not in INDEX_LANGUAGES:
            continue
        size = tree.sizes[path]
        if size == 0:
            continue
        if size > MAX_PARSE_BYTES:
            unread.append(path)
            continue
        raw = tree.read_bytes(path, MAX_PARSE_BYTES)
        if raw is None:
            unread.append(path)
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            unread.append(path)
            continue
        try:
            if language == "Python":
                raised.extend(python_findings(path, text))
            else:
                raised.extend(javascript_findings(path, text))
        except SyntaxError:
            unread.append(path)
            continue
        if len(raised) > MAX_RAISED:
            del raised[MAX_RAISED:]
            stopped = f"It lists {MAX_RAISED} findings and there were more."
            break
    return Scanned(
        tool=TOOL,
        raised=tuple(raised),
        unread=frozenset(unread),
        cut_short=stopped is not None,
        concerns=tuple(_concerns(unread, tree.unshown, stopped)),
    )


def python_findings(path: str, text: str) -> list[Raised]:
    tree = ast.parse(text, filename=path)
    found: list[Raised] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            found.extend(_python_call(path, node))
    return found


def _python_call(path: str, node: ast.Call) -> list[Raised]:
    name = _call_name(node.func)
    out: list[Raised] = []
    if name in {
        "os.system",
        "os.popen",
        "commands.getoutput",
        "commands.getstatusoutput",
    }:
        out.append(_raise("shell-command", path, node.lineno, name))
    if name in {
        "subprocess.run",
        "subprocess.call",
        "subprocess.Popen",
        "subprocess.check_call",
        "subprocess.check_output",
    } and _keyword_true(node, "shell"):
        out.append(_raise("shell-command", path, node.lineno, f"{name}(shell=True)"))
    if name in {"eval", "exec", "builtins.eval", "builtins.exec"}:
        out.append(_raise("code-eval", path, node.lineno, name))
    if name in {
        "pickle.loads",
        "pickle.load",
        "marshal.loads",
        "_pickle.loads",
    }:
        out.append(_raise("unsafe-deserialize", path, node.lineno, name))
    if name in {"yaml.load", "yaml.unsafe_load"} and not _has_safe_loader(node):
        out.append(_raise("unsafe-deserialize", path, node.lineno, name))
    if name in HTTP_CLIENTS and _keyword_false(node, "verify"):
        out.append(_raise("tls-verify-off", path, node.lineno, f"{name}(verify=False)"))
    if name == "ssl._create_unverified_context":
        out.append(_raise("tls-verify-off", path, node.lineno, name))
    if name.endswith(".execute") and node.args and _sql_from_text(node.args[0]):
        out.append(
            _raise(
                "sql-from-text",
                path,
                node.lineno,
                f"{name} with a built SQL string",
            )
        )
    return out


def javascript_findings(path: str, text: str) -> list[Raised]:
    surface = _js_code_surface(text)
    found: list[Raised] = []
    for match in JS_EVAL.finditer(surface):
        found.append(
            _raise("code-eval", path, _line(text, match.start()), "eval/Function")
        )
    for match in JS_SHELL.finditer(surface):
        found.append(
            _raise(
                "shell-command",
                path,
                _line(text, match.start()),
                "child_process.exec",
            )
        )
    for match in JS_TLS.finditer(surface):
        found.append(
            _raise(
                "tls-verify-off",
                path,
                _line(text, match.start()),
                match.group(0).strip(),
            )
        )
    for match in JS_HTML.finditer(surface):
        found.append(
            _raise(
                "html-assignment",
                path,
                _line(text, match.start()),
                match.group(0).strip(),
            )
        )
    for match in JS_SQL.finditer(surface):
        found.append(
            _raise(
                "sql-from-text",
                path,
                _line(text, match.start()),
                "query with interpolation",
            )
        )
    return found


def _js_code_surface(text: str) -> str:
    """Blanks comments and ordinary string interiors; keeps length and newlines."""

    def blank(match: re.Match[str]) -> str:
        chunk = match.group(0)
        if match.lastgroup in {"double", "single"}:
            interior = "".join("\n" if ch == "\n" else " " for ch in chunk[1:-1])
            return f"{chunk[0]}{interior}{chunk[-1]}"
        return "".join("\n" if ch == "\n" else " " for ch in chunk)

    return JS_NOISE.sub(blank, text)


def _raise(rule_id: str, path: str, line: int, mark: str) -> Raised:
    rule = RULES[rule_id]
    claim = (
        "This match is the weakness itself."
        if rule.claim == "weakness"
        else "This match is a lead: confirm whether the value is attacker-controlled."
    )
    digest = hashlib.sha256(f"{rule_id}\0{path}\0{line}\0{mark}".encode()).hexdigest()
    return Raised(
        rule=rule.id,
        identity=digest,
        title=rule.title,
        severity=rule.severity,
        confidence=rule.confidence,
        category=rule.category,
        path=path,
        line=line,
        evidence=f"{rule.detail} At {path} line {line}: {mark}. {claim}",
        remediation=rule.remediation,
    )


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _call_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return ""


def _keyword_true(node: ast.Call, name: str) -> bool:
    for keyword in node.keywords:
        if keyword.arg == name and isinstance(keyword.value, ast.Constant):
            return keyword.value.value is True
    return False


def _keyword_false(node: ast.Call, name: str) -> bool:
    for keyword in node.keywords:
        if keyword.arg == name and isinstance(keyword.value, ast.Constant):
            return keyword.value.value is False
    return False


def _has_safe_loader(node: ast.Call) -> bool:
    loaders: list[ast.AST] = []
    if len(node.args) >= 2:
        loaders.append(node.args[1])
    for keyword in node.keywords:
        if keyword.arg == "Loader":
            loaders.append(keyword.value)
    for loader in loaders:
        name = _call_name(loader)
        if name.endswith("SafeLoader") or name.endswith("CSafeLoader"):
            return True
    return False


def _sql_from_text(node: ast.AST) -> bool:
    if isinstance(node, ast.JoinedStr):  # f-string
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        return True
    if isinstance(node, ast.Call):
        name = _call_name(node.func)
        if name.endswith(".format") or name in {"format"}:
            return True
        if isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            return True
    return False


def _line(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _concerns(
    unread: list[str], unshown: int, stopped: str | None
) -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    if unread:
        evidence = [{"path": path, "line": None} for path in unread[:20]]
        items.append(
            {
                "title": "Some files were not scanned for static analysis",
                "detail": (
                    f"{len(unread)} file{'s' if len(unread) != 1 else ''} could "
                    "not be parsed or were larger than the parse limit."
                ),
                "evidence": evidence,
            }
        )
    if unshown:
        items.append(
            {
                "title": "Some files were not scanned for static analysis",
                "detail": (
                    f"{unshown} file{'s' if unshown != 1 else ''} were left out "
                    "because their names cannot be shown."
                ),
                "evidence": [],
            }
        )
    if stopped:
        items.append(
            {
                "title": "The static analysis stopped early",
                "detail": stopped,
                "evidence": [],
            }
        )
    return items
