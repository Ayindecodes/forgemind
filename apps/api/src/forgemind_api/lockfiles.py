"""Reads lockfiles for the versions they pin, each at the file and line that
pins it.

Everything is found by reading text. Nothing is installed or resolved again,
and a lockfile that cannot be read is named rather than guessed at. Binary
lockfiles (such as bun's) are left unread on purpose.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, cast

# How many pins one lockfile may add, so a manufactured file cannot fill the
# analysis on its own.
MAX_PINS = 5_000

# npm package name, including a scope.
NPM_NAME = re.compile(r"^(?:@[A-Za-z0-9][A-Za-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._-]*$")
# pnpm's package key in lockfile v9: name@version, optionally with peers.
PNPM_KEY = re.compile(r"^((?:@[^\s@()]+/)?[^@\s()]+)@([^()\s]+)(?:\([^)]*\))?$")
# Older pnpm keys: /name/version or /@scope/name/version.
PNPM_PATH = re.compile(r"^/((?:@[^/]+/)?[^/]+)/([^/\s(]+)(?:\([^)]*\))?$")
# yarn classic / Berry: "name@range":, name@range:, or "name@npm:range":
YARN_ENTRY = re.compile(r'^"?((?:@[^\s",@]+/)?[^@",\s]+)@(?:npm:)?([^"]+)"?\s*:$')
# Classic quotes the version; Berry writes a bare YAML scalar.
YARN_VERSION = re.compile(
    r'^\s+version:\s*(?:"([^"]+)"|\'([^\']+)\'|([^\s#]+))\s*$'
    r'|^\s+version\s+"([^"]+)"\s*$'
)
# Cargo / uv / poetry / pdm: name and version on their own lines in a package.
TOML_NAME = re.compile(r'^name\s*=\s*"([^"]+)"\s*$')
TOML_VERSION = re.compile(r'^version\s*=\s*"([^"]+)"\s*$')
# Gemfile.lock: GEM specs block "    name (version)"
GEM_SPEC = re.compile(r"^ {4}([A-Za-z0-9_.-]+) \(([^)]+)\)\s*$")
# Bun lockfile JSONC: strip comments and trailing commas before json.loads.
JSONC_BLOCK = re.compile(r"/\*.*?\*/", re.DOTALL)
JSONC_LINE = re.compile(r"(^|[^:])//.*?$", re.MULTILINE)
JSONC_TRAILING = re.compile(r",(\s*[}\]])")


@dataclass(frozen=True)
class Pin:
    """One locked version, at the path and line that pins it."""

    ecosystem: str
    name: str
    version: str
    path: str
    line: int


@dataclass(frozen=True)
class LockRead:
    """What reading the lockfiles of a tree produced."""

    pins: tuple[Pin, ...]
    unread: tuple[tuple[str, str], ...]  # path, why


def normalize(ecosystem: str, name: str) -> str:
    """How two names of the same package are told apart in one ecosystem."""
    if ecosystem == "pypi":
        return re.sub(r"[-_.]+", "-", name).lower()
    if ecosystem == "npm":
        return name
    return name


def key_of(ecosystem: str, name: str) -> tuple[str, str]:
    return ecosystem, normalize(ecosystem, name)


def pin_key(pin: Pin) -> tuple[str, str, str]:
    """One installed copy: ecosystem, package, and the resolved version."""
    return (*key_of(pin.ecosystem, pin.name), pin.version)


def mapping(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def listing(value: object) -> list[Any]:
    return cast(list[Any], value) if isinstance(value, list) else []


def jsonc_loads(text: str) -> object:
    """JSON with comments and trailing commas, as Bun writes `bun.lock`."""
    cleaned = JSONC_BLOCK.sub("", text)
    cleaned = JSONC_LINE.sub(r"\1", cleaned)
    cleaned = JSONC_TRAILING.sub(r"\1", cleaned)
    return json.loads(cleaned)


def read_lockfiles(
    files: Iterable[tuple[str, str | None]],
) -> LockRead:
    """Reads each `(path, text)` lockfile. `text` is None when the file could
    not be opened as text, or is known binary."""
    # Keyed by ecosystem, name and version so two installed copies of the
    # same package are both kept.
    pins: dict[tuple[str, str, str], Pin] = {}
    unread: list[tuple[str, str]] = []

    def add(pin: Pin) -> None:
        if len(pins) >= MAX_PINS:
            return
        pins.setdefault(pin_key(pin), pin)

    for path, text in files:
        name = path.rpartition("/")[2]
        if name in ("bun.lockb",):
            unread.append((path, "a binary lockfile this reader does not open"))
            continue
        if text is None:
            unread.append((path, "it could not be opened as text"))
            continue
        try:
            found = pins_in(path, name, text)
        except (ValueError, RecursionError, MemoryError):
            unread.append((path, "it could not be read as a lockfile"))
            continue
        if found is None:
            unread.append((path, "no lockfile format this reader knows"))
            continue
        for pin in found:
            add(pin)
            if len(pins) >= MAX_PINS:
                break
    return LockRead(tuple(pins.values()), tuple(unread))


def pins_in(path: str, name: str, text: str) -> list[Pin] | None:
    """The pins in one lockfile, or None when the format is not known."""
    if name in ("package-lock.json", "npm-shrinkwrap.json"):
        return package_lock_pins(path, text)
    if name == "pnpm-lock.yaml":
        return pnpm_pins(path, text)
    if name == "yarn.lock":
        return yarn_pins(path, text)
    if name == "bun.lock":
        return bun_pins(path, text)
    if name in ("uv.lock", "poetry.lock", "pdm.lock", "Cargo.lock"):
        ecosystem = "cargo" if name == "Cargo.lock" else "pypi"
        return toml_package_pins(path, text, ecosystem)
    if name == "Pipfile.lock":
        return pipfile_pins(path, text)
    if name == "go.sum":
        # go.sum holds checksums, including older versions; the selected
        # graph is in go.mod, which the inspection already reads.
        return []
    if name == "composer.lock":
        return composer_pins(path, text)
    if name == "Gemfile.lock":
        return gemfile_pins(path, text)
    return None


def package_lock_pins(path: str, text: str) -> list[Pin]:
    """npm's lockfile v1, v2 and v3: each installed package's version line."""
    try:
        parsed: object = json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("invalid JSON") from None
    if not isinstance(parsed, dict):
        raise ValueError("not an object")
    data = mapping(cast(object, parsed))
    found: list[Pin] = []
    if "packages" in data:
        lines = text.splitlines()
        versions_at = version_lines(lines)
        for key, entry in mapping(data.get("packages")).items():
            if key in ("", ".") or not isinstance(entry, dict):
                continue
            version = mapping(cast(object, entry)).get("version")
            if not isinstance(version, str) or not version:
                continue
            name = npm_name_from_path(key)
            if name is None:
                continue
            line = versions_at.get(key) or line_holding(lines, f'"{key}"')
            found.append(Pin("npm", name, version, path, line or 1))
        return found
    return npm_tree_pins(path, data.get("dependencies"), text.splitlines())


def npm_name_from_path(key: str) -> str | None:
    """`node_modules/left-pad` or `node_modules/@scope/name` → the package."""
    parts = key.replace("\\", "/").split("node_modules/")
    if len(parts) < 2:
        return None
    rest = parts[-1]
    if rest.startswith("@"):
        bits = rest.split("/")
        if len(bits) < 2:
            return None
        name = f"{bits[0]}/{bits[1]}"
    else:
        name = rest.split("/", 1)[0]
    return name if NPM_NAME.match(name) else None


def npm_tree_pins(path: str, node: object, lines: list[str]) -> list[Pin]:
    found: list[Pin] = []
    for name, entry in mapping(node).items():
        held = mapping(cast(object, entry) if isinstance(entry, dict) else None)
        if not held:
            continue
        version = held.get("version")
        if isinstance(version, str) and version and NPM_NAME.match(name):
            found.append(
                Pin("npm", name, version, path, line_holding(lines, f'"{name}"') or 1)
            )
        found += npm_tree_pins(path, held.get("dependencies"), lines)
        if len(found) >= MAX_PINS:
            break
    return found


def version_lines(lines: list[str]) -> dict[str, int]:
    """For each JSON object key that opens a package, the line of its version."""
    at: dict[str, int] = {}
    current: str | None = None
    for number, raw in enumerate(lines, start=1):
        stripped = raw.strip()
        if stripped.startswith('"') and (
            stripped.endswith('": {') or stripped.endswith('":{')
        ):
            key = stripped[1 : stripped.index('"', 1)]
            current = key if "node_modules/" in key else None
        elif current is not None and '"version"' in stripped:
            at.setdefault(current, number)
            current = None
    return at


def line_holding(lines: list[str], needle: str) -> int | None:
    for number, line in enumerate(lines, start=1):
        if needle in line:
            return number
    return None


PNPM_SECTIONS = frozenset(
    {
        "snapshots",
        "importers",
        "settings",
        "lockfileVersion",
        "time",
        "neverBuiltDependencies",
        "overrides",
        "packageExtensionsChecksum",
        "patchedDependencies",
        "catalogs",
    }
)


def pnpm_pins(path: str, text: str) -> list[Pin]:
    """pnpm lockfile v5-v9: package keys under `packages:`."""
    found: list[Pin] = []
    in_packages = False
    for number, raw in enumerate(text.splitlines(), start=1):
        if raw.startswith("---"):
            in_packages = False
            continue
        if re.match(r"^packages:\s*$", raw):
            in_packages = True
            continue
        if not in_packages:
            continue
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not raw[:1].isspace():
            key = stripped[:-1].strip().strip("'\"") if stripped.endswith(":") else ""
            pin = pnpm_key_pin(path, key, number) if key else None
            if pin is not None:
                found.append(pin)
            elif key in PNPM_SECTIONS:
                in_packages = False
            continue
        # Package keys sit two spaces in; their fields sit further in.
        if (
            raw.startswith("  ")
            and not raw.startswith("    ")
            and stripped.endswith(":")
        ):
            key = stripped[:-1].strip().strip("'\"")
            pin = pnpm_key_pin(path, key, number)
            if pin is not None:
                found.append(pin)
    return found


def pnpm_key_pin(path: str, key: str, line: int) -> Pin | None:
    match = PNPM_KEY.match(key) or PNPM_PATH.match(key)
    if match is None:
        return None
    name, version = match.group(1), match.group(2)
    if version.startswith(("link:", "file:", "workspace:")):
        return None
    if not NPM_NAME.match(name):
        return None
    return Pin("npm", name, version, path, line)


def yarn_pins(path: str, text: str) -> list[Pin]:
    """Yarn classic and Berry lockfiles: each descriptor's resolved version."""
    found: list[Pin] = []
    pending: list[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        entry = YARN_ENTRY.match(raw)
        if entry is not None:
            pending = [entry.group(1)]
            continue
        if raw and not raw[0].isspace() and ":" in raw and not raw.startswith("#"):
            names: list[str] = []
            for part in raw.rstrip(":").split(","):
                match = YARN_ENTRY.match(part.strip() + ":")
                if match is not None:
                    names.append(match.group(1))
            if names:
                pending = names
            continue
        version = YARN_VERSION.match(raw)
        if version is not None and pending:
            resolved = next(group for group in version.groups() if group)
            for name in pending:
                if NPM_NAME.match(name):
                    found.append(Pin("npm", name, resolved, path, number))
            pending = []
    return found


def bun_pins(path: str, text: str) -> list[Pin]:
    """Bun's text lockfile (`bun.lock`): JSONC with a packages map."""
    try:
        data = mapping(jsonc_loads(text))
    except (ValueError, RecursionError, TypeError):
        raise ValueError("invalid Bun lockfile") from None
    found: list[Pin] = []
    lines = text.splitlines()
    for key, entry in mapping(data.get("packages")).items():
        version: str | None = None
        if isinstance(entry, dict):
            value = mapping(cast(object, entry)).get("version")
            version = value if isinstance(value, str) else None
        elif isinstance(entry, list) and entry and isinstance(entry[0], str):
            # Bun often stores ["name@version", …] or ["version", …].
            first = entry[0]
            if "@" in first.removeprefix("@"):
                pin = pnpm_key_pin(path, first, line_holding(lines, key) or 1)
                if pin is not None:
                    found.append(pin)
                continue
            version = first
        if not version:
            pin = pnpm_key_pin(path, key, line_holding(lines, key) or 1)
            if pin is not None:
                found.append(pin)
            continue
        if key.startswith("@") and "@" in key[1:]:
            name = "@" + key[1:].split("@", 1)[0]
        else:
            name = key.split("@", 1)[0]
        # The packages map key may already be name@version.
        from_key = pnpm_key_pin(path, key, line_holding(lines, key) or 1)
        if from_key is not None:
            found.append(from_key)
            continue
        pin = pnpm_key_pin(path, f"{name}@{version}", line_holding(lines, key) or 1)
        if pin is None and NPM_NAME.match(name):
            pin = Pin("npm", name, version, path, line_holding(lines, key) or 1)
        if pin is not None:
            found.append(pin)
    return found


def toml_package_pins(path: str, text: str, ecosystem: str) -> list[Pin]:
    """Cargo.lock, uv.lock, poetry.lock, pdm.lock: [[package]] tables."""
    found: list[Pin] = []
    name: str | None = None
    name_line = 0
    version: str | None = None
    version_line = 0
    in_package = False

    def flush() -> None:
        nonlocal name, version, name_line, version_line
        if name and version:
            found.append(Pin(ecosystem, name, version, path, version_line or name_line))
        name = version = None
        name_line = version_line = 0

    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if stripped.startswith("[[") and "package" in stripped:
            if in_package:
                flush()
            in_package = True
            continue
        if not in_package:
            continue
        if stripped.startswith("[") and not stripped.startswith("[["):
            flush()
            in_package = False
            continue
        matched = TOML_NAME.match(stripped)
        if matched is not None:
            name = matched.group(1)
            name_line = number
            continue
        matched = TOML_VERSION.match(stripped)
        if matched is not None:
            version = matched.group(1)
            version_line = number
    if in_package:
        flush()
    return found


def pipfile_pins(path: str, text: str) -> list[Pin]:
    try:
        data = mapping(json.loads(text))
    except (ValueError, RecursionError, TypeError):
        raise ValueError("invalid JSON") from None
    found: list[Pin] = []
    lines = text.splitlines()
    for section in ("default", "develop"):
        for name, entry in mapping(data.get(section)).items():
            version: str | None = None
            if isinstance(entry, dict):
                value = mapping(cast(object, entry)).get("version")
                if isinstance(value, str):
                    version = value.lstrip("=").strip()
            elif isinstance(entry, str):
                version = entry.lstrip("=").strip()
            if not version or version == "*":
                continue
            found.append(
                Pin("pypi", name, version, path, line_holding(lines, f'"{name}"') or 1)
            )
    return found


def composer_pins(path: str, text: str) -> list[Pin]:
    try:
        data = mapping(json.loads(text))
    except (ValueError, RecursionError, TypeError):
        raise ValueError("invalid JSON") from None
    found: list[Pin] = []
    lines = text.splitlines()
    for section in ("packages", "packages-dev"):
        for entry in listing(data.get(section)):
            held = mapping(entry)
            name = held.get("name")
            version = held.get("version")
            if not isinstance(name, str) or not isinstance(version, str):
                continue
            version = version.lstrip("v")
            found.append(
                Pin(
                    "other",
                    name,
                    version,
                    path,
                    line_holding(lines, f'"{name}"') or 1,
                )
            )
    return found


def gemfile_pins(path: str, text: str) -> list[Pin]:
    found: list[Pin] = []
    in_specs = False
    for number, raw in enumerate(text.splitlines(), start=1):
        if raw.startswith("  specs:"):
            in_specs = True
            continue
        if in_specs and raw and not raw.startswith(" "):
            in_specs = False
        if not in_specs:
            continue
        match = GEM_SPEC.match(raw)
        if match is not None:
            found.append(Pin("other", match.group(1), match.group(2), path, number))
    return found


def lockfile_names() -> frozenset[str]:
    """Every lockfile basename this reader knows, including unread binaries."""
    return frozenset(
        {
            "package-lock.json",
            "npm-shrinkwrap.json",
            "pnpm-lock.yaml",
            "yarn.lock",
            "bun.lock",
            "bun.lockb",
            "uv.lock",
            "poetry.lock",
            "pdm.lock",
            "Pipfile.lock",
            "Cargo.lock",
            "go.sum",
            "composer.lock",
            "Gemfile.lock",
        }
    )
