"""Offline OSV advisories: a dated directory of records, matched here.

The layout matches what OSV publishes and what OSV-Scanner keeps offline:

    {osv_dir}/
      dated                 # ISO date or datetime of the snapshot
      npm/all.zip           # or npm/*.json
      PyPI/all.zip
      …

Nothing is asked of the network. A missing directory, or an ecosystem with
no records here, is said so by the caller; it is never treated as clean.
"""

from __future__ import annotations

import json
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal, cast

from packaging.version import InvalidVersion, Version

from forgemind_api.lockfiles import normalize

# ForgeMind ecosystems → OSV ecosystem directory names.
OSV_ECOSYSTEMS: dict[str, str] = {
    "npm": "npm",
    "pypi": "PyPI",
    "cargo": "crates.io",
    "go": "Go",
    "other": "",  # not matched
}

# OSV ecosystem directory → ForgeMind ecosystem key (for name normalisation).
FORGEMIND_ECOSYSTEMS: dict[str, str] = {
    "npm": "npm",
    "PyPI": "pypi",
    "crates.io": "cargo",
    "Go": "go",
}

SeverityBand = Literal["critical", "high", "medium", "low", "info"]


@dataclass(frozen=True)
class Match:
    """One advisory that applies to a locked package version."""

    id: str
    summary: str
    severity: SeverityBand
    url: str
    package: str
    ecosystem: str
    version: str


@dataclass(frozen=True)
class Store:
    """Advisories on disk for the ecosystems that have records here."""

    root: Path
    dated: str
    ecosystems: frozenset[str]  # OSV names present under root

    def has(self, osv_ecosystem: str) -> bool:
        return osv_ecosystem in self.ecosystems


def open_store(root: Path) -> Store | None:
    """Opens `root` when it exists. None when the path is missing."""
    if not root.is_dir():
        return None
    present: set[str] = set()
    for child in root.iterdir():
        if not child.is_dir():
            continue
        if (child / "all.zip").is_file() or any(child.glob("*.json")):
            present.add(child.name)
    dated = _dated(root)
    return Store(root=root, dated=dated, ecosystems=frozenset(present))


def _dated(root: Path) -> str:
    stamped = root / "dated"
    if stamped.is_file():
        text = stamped.read_text(encoding="utf-8").strip()
        if text:
            return text
    newest = 0.0
    for path in root.rglob("*"):
        if path.is_file():
            newest = max(newest, path.stat().st_mtime)
    if newest:
        return date.fromtimestamp(newest).isoformat()
    return date.today().isoformat()


def records_for(store: Store, osv_ecosystem: str) -> Iterator[dict[str, Any]]:
    """Yields each OSV JSON object for one ecosystem."""
    directory = store.root / osv_ecosystem
    archive = directory / "all.zip"
    if archive.is_file():
        with zipfile.ZipFile(archive) as held:
            for name in held.namelist():
                if not name.endswith(".json"):
                    continue
                with held.open(name) as handle:
                    raw = json.loads(handle.read().decode("utf-8"))
                if isinstance(raw, dict):
                    yield raw
        return
    for path in sorted(directory.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            yield raw


def index_packages(
    records: Iterable[dict[str, Any]], osv_ecosystem: str
) -> dict[str, list[dict[str, Any]]]:
    """Indexes records by lowercased package name for one ecosystem."""
    by_name: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        if record.get("withdrawn"):
            continue
        for affected in listing(record.get("affected")):
            package = mapping(affected.get("package"))
            if package.get("ecosystem") != osv_ecosystem:
                continue
            name = package.get("name")
            if not isinstance(name, str) or not name:
                continue
            forge = FORGEMIND_ECOSYSTEMS.get(osv_ecosystem, "other")
            by_name.setdefault(normalize(forge, name), []).append(record)
    return by_name


def match_version(
    records: list[dict[str, Any]],
    *,
    osv_ecosystem: str,
    name: str,
    version: str,
) -> list[Match]:
    """The advisories in `records` that affect `name` at `version`."""
    found: list[Match] = []
    seen: set[str] = set()
    for record in records:
        if not affects(record, osv_ecosystem, name, version):
            continue
        advisory_id = record.get("id")
        if not isinstance(advisory_id, str) or advisory_id in seen:
            continue
        seen.add(advisory_id)
        found.append(
            Match(
                id=advisory_id,
                summary=_summary(record),
                severity=_severity(record),
                url=_url(record, advisory_id),
                package=name,
                ecosystem=osv_ecosystem,
                version=version,
            )
        )
    return found


def affects(
    record: dict[str, Any], osv_ecosystem: str, name: str, version: str
) -> bool:
    forge = FORGEMIND_ECOSYSTEMS.get(osv_ecosystem, "other")
    wanted = normalize(forge, name)
    for affected in listing(record.get("affected")):
        package = mapping(affected.get("package"))
        if package.get("ecosystem") != osv_ecosystem:
            continue
        held = package.get("name")
        if not isinstance(held, str) or normalize(forge, held) != wanted:
            continue
        versions = listing(affected.get("versions"))
        if any(isinstance(item, str) and item == version for item in versions):
            return True
        for span in listing(affected.get("ranges")):
            if in_range(span, version):
                return True
    return False


def in_range(span: object, version: str) -> bool:
    """Whether `version` falls in one OSV range object.

    Events may describe several intervals in order (introduced → fixed or
    last_affected, then another introduced, …). A version matches when it
    falls in any one of those intervals.
    """
    held = mapping(span)
    kind = held.get("type")
    if kind not in ("SEMVER", "ECOSYSTEM"):
        return False
    events = listing(held.get("events"))
    try:
        current = Version(version)
    except InvalidVersion:
        return False
    introduced: Version | None = None
    for event in events:
        entry = mapping(event)
        if "introduced" in entry:
            raw = entry["introduced"]
            introduced = Version("0") if raw in (0, "0") else _version(raw)
            continue
        if introduced is None:
            continue
        if "fixed" in entry:
            fixed = _version(entry["fixed"])
            if fixed is not None and introduced <= current < fixed:
                return True
            introduced = None
            continue
        if "last_affected" in entry:
            last_affected = _version(entry["last_affected"])
            if last_affected is not None and introduced <= current <= last_affected:
                return True
            introduced = None
    # An open interval: introduced with no end yet.
    return introduced is not None and current >= introduced


def _version(raw: object) -> Version | None:
    if not isinstance(raw, str):
        return None
    try:
        return Version(raw)
    except InvalidVersion:
        return None


def _summary(record: dict[str, Any]) -> str:
    summary = record.get("summary")
    if isinstance(summary, str) and summary.strip():
        return summary.strip()
    details = record.get("details")
    if isinstance(details, str) and details.strip():
        return details.strip().splitlines()[0][:200]
    advisory_id = record.get("id")
    return advisory_id if isinstance(advisory_id, str) else "Advisory"


def _severity(record: dict[str, Any]) -> SeverityBand:
    specific = mapping(record.get("database_specific"))
    band = specific.get("severity")
    if isinstance(band, str):
        key = band.strip().casefold()
        if key in ("critical", "high", "medium", "moderate", "low", "info"):
            return "medium" if key == "moderate" else key  # type: ignore[return-value]
    return "medium"


def _url(record: dict[str, Any], advisory_id: str) -> str:
    if advisory_id.startswith("GHSA-"):
        return f"https://github.com/advisories/{advisory_id}"
    for reference in listing(record.get("references")):
        url = mapping(reference).get("url")
        if isinstance(url, str) and url.startswith("http"):
            return url
    return f"https://osv.dev/vulnerability/{advisory_id}"


def mapping(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def listing(value: object) -> list[Any]:
    return cast(list[Any], value) if isinstance(value, list) else []


def parse_dated(value: str) -> datetime | None:
    try:
        if "T" in value:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        return datetime.fromisoformat(f"{value}T00:00:00+00:00")
    except ValueError:
        return None
