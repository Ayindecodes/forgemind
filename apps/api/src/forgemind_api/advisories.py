"""Known-CVE matching against locked dependency pins.

Uses an offline OSV directory (see `osv.open_store`). Confirmed only when a
lockfile pins an exact version that an advisory's range covers. Declared
ranges without a pin are left alone. Ecosystems with no records in the
directory, and a missing directory, are concerns — not a clean bill.

A scan that could not check an ecosystem does not close prior findings for
it: the whole scan is cut short when the database is missing, and the
unchecked ecosystems' paths are unread when only some records are absent.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from forgemind_api.inspection import Inspection
from forgemind_api.lockfiles import Pin, lockfile_names, normalize, read_lockfiles
from forgemind_api.osv import (
    OSV_ECOSYSTEMS,
    Match,
    index_packages,
    match_version,
    open_store,
    records_for,
)
from forgemind_api.scanning import Raised, Scanned, Severity

TOOL = "advisory-scan"
CATEGORY = "vulnerable_dependency"


def scan_advisories(
    root: Path, inspection: Inspection, osv_dir: Path | None
) -> tuple[Inspection, Scanned]:
    """Marks vulnerable pins on `inspection` and returns the advisory scan.

    Reads lockfiles under `root` so every pin is matched, not only the
    dependencies the analysis lists. Go selected versions come from `go.mod`
    (go.sum is not treated as pins). When `osv_dir` is None or missing, or an
    ecosystem has no records, that ecosystem is unchecked and prior findings
    for it are left open.
    """
    listed = _dependencies(inspection)
    pins = [*_pins_under(root), *_go_mod_pins(listed)]
    ecosystems: set[str] = {pin.ecosystem for pin in pins if pin.ecosystem != "other"}
    for dep in listed:
        ecosystem = dep.get("ecosystem")
        if isinstance(ecosystem, str) and ecosystem != "other":
            ecosystems.add(ecosystem)
    ecosystems_used = sorted(ecosystems)

    if osv_dir is None:
        return inspection, _incomplete(
            ecosystems_used,
            "no advisory database is configured (FORGEMIND_OSV_DIR).",
            pins=pins,
            listed=listed,
            cut_short=True,
        )

    store = open_store(osv_dir)
    if store is None:
        return inspection, _incomplete(
            ecosystems_used,
            f"advisory database path {osv_dir} is missing.",
            pins=pins,
            listed=listed,
            cut_short=True,
        )

    concerns: list[dict[str, Any]] = []
    unread: set[str] = set()
    indexes: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for ecosystem in ecosystems_used:
        osv_name = OSV_ECOSYSTEMS.get(ecosystem, "")
        if not osv_name or not store.has(osv_name):
            concerns.append(
                _unchecked(
                    ecosystem,
                    f"no {osv_name or ecosystem} records under {store.root}.",
                )
            )
            unread.update(_paths_for(ecosystem, pins, listed))
            continue
        indexes[ecosystem] = index_packages(records_for(store, osv_name), osv_name)

    raised: list[Raised] = []
    # (ecosystem, name, version) → best advisory for dependency overlay.
    by_pin: dict[tuple[str, str, str], Match] = {}
    for pin in pins:
        index = indexes.get(pin.ecosystem)
        if index is None:
            continue
        osv_name = OSV_ECOSYSTEMS[pin.ecosystem]
        records = index.get(normalize(pin.ecosystem, pin.name), [])
        if not records:
            continue
        hits = match_version(
            records,
            osv_ecosystem=osv_name,
            name=pin.name,
            version=pin.version,
        )
        for hit in hits:
            raised.append(_raised(hit, pin))
            key = (pin.ecosystem, pin.name, pin.version)
            previous = by_pin.get(key)
            if previous is None or _rank(hit.severity) > _rank(previous.severity):
                by_pin[key] = hit

    updated_deps = [_mark(dep, by_pin) for dep in listed]
    updated = replace(
        inspection,
        data={**inspection.data, "dependencies": updated_deps},
    )
    return updated, Scanned(
        tool=TOOL,
        raised=tuple(raised),
        unread=frozenset(unread),
        concerns=tuple(concerns),
    )


def _incomplete(
    ecosystems: list[str],
    reason: str,
    *,
    pins: list[Pin],
    listed: list[dict[str, Any]],
    cut_short: bool,
) -> Scanned:
    """A scan that could not check advisories, so must not close findings."""
    unread: set[str] = set()
    for ecosystem in ecosystems:
        unread.update(_paths_for(ecosystem, pins, listed))
    return Scanned(
        tool=TOOL,
        raised=(),
        unread=frozenset(unread),
        cut_short=cut_short,
        concerns=tuple(_unchecked(ecosystem, reason) for ecosystem in ecosystems),
    )


def _paths_for(
    ecosystem: str, pins: list[Pin], listed: list[dict[str, Any]]
) -> set[str]:
    paths = {pin.path for pin in pins if pin.ecosystem == ecosystem}
    for dep in listed:
        if dep.get("ecosystem") != ecosystem:
            continue
        path = dep.get("path")
        if isinstance(path, str):
            paths.add(path)
    return paths


def _dependencies(inspection: Inspection) -> list[dict[str, Any]]:
    raw = inspection.data.get("dependencies")
    if not isinstance(raw, list):
        return []
    found: list[dict[str, Any]] = []
    for item in cast(list[object], raw):
        if isinstance(item, dict):
            found.append(cast(dict[str, Any], item))
    return found


def _pins_under(root: Path) -> list[Pin]:
    known = lockfile_names()
    files: list[tuple[str, str | None]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name not in known:
            continue
        rel = path.relative_to(root).as_posix()
        if rel.count("/") > 4:
            continue
        try:
            files.append((rel, path.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError):
            files.append((rel, None))
    return list(read_lockfiles(files).pins)


def _go_mod_pins(listed: list[dict[str, Any]]) -> list[Pin]:
    """Selected Go module versions from go.mod rows in the analysis.

    `go.sum` is not treated as pins (it retains older checksums), so the
    versions inspection read from go.mod are what advisory matching uses.
    """
    found: list[Pin] = []
    for dep in listed:
        if dep.get("ecosystem") != "go":
            continue
        name = dep.get("name")
        version = dep.get("version")
        path = dep.get("path")
        line = dep.get("line")
        if not (
            isinstance(name, str)
            and isinstance(version, str)
            and isinstance(path, str)
            and isinstance(line, int)
            and version not in ("", "*")
        ):
            continue
        # Prefer go.mod; skip anything that somehow landed elsewhere.
        if path.rsplit("/", 1)[-1] != "go.mod":
            continue
        found.append(Pin("go", name, version, path, line))
    return found


def _mark(
    dep: dict[str, Any], by_pin: dict[tuple[str, str, str], Match]
) -> dict[str, Any]:
    ecosystem = dep.get("ecosystem")
    name = dep.get("name")
    version = dep.get("version")
    if not (
        isinstance(ecosystem, str)
        and isinstance(name, str)
        and isinstance(version, str)
    ):
        return dep
    hit = by_pin.get((ecosystem, name, version))
    if hit is None:
        return dep
    return {**dep, "vulnerable": True, "advisoryUrl": hit.url}


def _raised(hit: Match, pin: Pin) -> Raised:
    digest = hashlib.sha256(
        f"{hit.id}\0{hit.package}\0{hit.version}".encode()
    ).hexdigest()
    return Raised(
        rule=f"osv:{hit.id}",
        identity=digest,
        title=f"{hit.package}@{hit.version} affected by {hit.id}",
        severity=_severity(hit.severity),
        confidence="confirmed",
        category=CATEGORY,
        path=pin.path,
        line=pin.line,
        evidence=(
            f"{hit.package} is locked at {hit.version} in {pin.path} "
            f"line {pin.line}. Advisory {hit.id}: {hit.summary}"
        ),
        remediation=(
            f"Upgrade {hit.package} to a version the advisory does not affect, "
            f"then refresh the lockfile. See {hit.url}."
        ),
        advisory_url=hit.url,
    )


def _unchecked(ecosystem: str, reason: str) -> dict[str, Any]:
    return {
        "title": f"Advisories for {ecosystem} were not checked",
        "detail": f"Advisories for {ecosystem} were not checked: {reason}",
        "evidence": [],
    }


def _severity(band: str) -> Severity:
    if band in ("critical", "high", "medium", "low", "info"):
        return band  # type: ignore[return-value]
    return "medium"


def _rank(band: str) -> int:
    order = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
    return order.get(band, 2)
