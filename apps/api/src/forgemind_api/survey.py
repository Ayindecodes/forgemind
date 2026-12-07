"""Everything read out of one checkout: the inspection, and each scan after
it.

A scan that could not cover the whole repository says so among the analysis's
concerns, where what was left out of the inspection is said too.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC
from pathlib import Path

from forgemind_api.advisories import scan_advisories
from forgemind_api.credentials import scan_credentials
from forgemind_api.inspection import Inspection, inspect_tree
from forgemind_api.osv import open_store, parse_dated
from forgemind_api.scanning import Scanned
from forgemind_api.static_analysis import scan_static


@dataclass(frozen=True)
class Survey:
    inspection: Inspection
    scans: tuple[Scanned, ...]


def survey(root: Path, osv_dir: Path | None = None) -> Survey:
    """Inspects and scans the checkout at `root`. Nothing in it is run.

    `osv_dir` is the offline advisory database. Unset, advisory matching says
    each ecosystem was unchecked rather than treating the tree as clean.
    """
    inspection = inspect_tree(root)
    credentials = scan_credentials(root)
    static = scan_static(root)
    inspection, advisories = scan_advisories(root, inspection, osv_dir)
    scans = (credentials, static, advisories)
    concerns = [
        *inspection.data["concerns"],
        *(concern for scanned in scans for concern in scanned.concerns),
    ]
    return Survey(
        replace(
            inspection,
            data={
                **inspection.data,
                "concerns": concerns,
                "scanners": [scanned.tool for scanned in scans],
                "advisoriesDated": _advisories_dated(osv_dir),
            },
        ),
        scans,
    )


def _advisories_dated(osv_dir: Path | None) -> str | None:
    """ISO timestamp of the advisory snapshot, or None when unchecked."""
    if osv_dir is None:
        return None
    store = open_store(osv_dir)
    if store is None:
        return None
    stamped = parse_dated(store.dated)
    if stamped is None:
        return None
    return stamped.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
