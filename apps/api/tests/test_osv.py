"""Matching locked versions against an offline OSV directory."""

from __future__ import annotations

import json
from pathlib import Path

from forgemind_api.osv import (
    affects,
    in_range,
    index_packages,
    match_version,
    open_store,
    records_for,
)

FIXTURES = Path(__file__).parent / "fixtures" / "osv"
ADVISORY = "GHSA-35jh-r3h4-6jhm"


def test_the_fixture_store_opens_with_its_date() -> None:
    store = open_store(FIXTURES)
    assert store is not None
    assert store.dated == "2026-11-15"
    assert "npm" in store.ecosystems


def test_lodash_before_the_fix_is_affected() -> None:
    store = open_store(FIXTURES)
    assert store is not None
    records = list(records_for(store, "npm"))
    assert any(record.get("id") == ADVISORY for record in records)
    index = index_packages(records, "npm")
    hits = match_version(
        index["lodash"],
        osv_ecosystem="npm",
        name="lodash",
        version="4.17.20",
    )
    assert [hit.id for hit in hits] == [ADVISORY]
    assert hits[0].severity == "high"
    assert hits[0].url == f"https://github.com/advisories/{ADVISORY}"


def test_lodash_at_the_fix_is_not_affected() -> None:
    store = open_store(FIXTURES)
    assert store is not None
    index = index_packages(records_for(store, "npm"), "npm")
    assert (
        match_version(
            index["lodash"],
            osv_ecosystem="npm",
            name="lodash",
            version="4.17.21",
        )
        == []
    )


def test_a_missing_directory_is_not_a_store(tmp_path: Path) -> None:
    assert open_store(tmp_path / "absent") is None


def test_semver_ranges_use_introduced_and_fixed() -> None:
    span = {
        "type": "SEMVER",
        "events": [{"introduced": "0"}, {"fixed": "4.17.21"}],
    }
    assert in_range(span, "4.17.20")
    assert not in_range(span, "4.17.21")
    assert not in_range(span, "5.0.0")


def test_each_interval_in_an_event_sequence_is_checked() -> None:
    span = {
        "type": "SEMVER",
        "events": [
            {"introduced": "0"},
            {"fixed": "1.0.0"},
            {"introduced": "2.0.0"},
            {"fixed": "3.0.0"},
        ],
    }
    assert in_range(span, "0.5.0")
    assert not in_range(span, "1.5.0")
    assert in_range(span, "2.5.0")
    assert not in_range(span, "3.0.0")


def test_an_explicit_versions_list_matches(tmp_path: Path) -> None:
    record = {
        "id": "TEST-1",
        "summary": "listed",
        "affected": [
            {
                "package": {"ecosystem": "npm", "name": "left-pad"},
                "versions": ["1.0.0", "1.0.1"],
            }
        ],
    }
    assert affects(record, "npm", "left-pad", "1.0.1")
    assert not affects(record, "npm", "left-pad", "1.0.2")
    (tmp_path / "npm").mkdir()
    (tmp_path / "npm" / "TEST-1.json").write_text(json.dumps(record))
    (tmp_path / "dated").write_text("2026-01-01\n")
    store = open_store(tmp_path)
    assert store is not None
    hits = match_version(
        index_packages(records_for(store, "npm"), "npm")["left-pad"],
        osv_ecosystem="npm",
        name="left-pad",
        version="1.0.0",
    )
    assert [hit.id for hit in hits] == ["TEST-1"]
