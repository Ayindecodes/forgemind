"""Advisory matching on golden vulnerable and fixed lockfiles."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, cast

from forgemind_api.advisories import TOOL, scan_advisories
from forgemind_api.inspection import Inspection, inspect_tree
from forgemind_api.scanning import Raised
from forgemind_api.survey import survey

FIXTURES = Path(__file__).parent / "fixtures"
OSV = FIXTURES / "osv"
VULN = FIXTURES / "lockfiles" / "vulnerable"
FIXED = FIXTURES / "lockfiles" / "fixed"
ADVISORY = "GHSA-35jh-r3h4-6jhm"
URL = f"https://github.com/advisories/{ADVISORY}"


def copy_tree(src: Path, dest: Path) -> Path:
    shutil.copytree(src, dest)
    return dest


def dependencies(found: Inspection) -> list[dict[str, object]]:
    raw = found.data["dependencies"]
    assert isinstance(raw, list)
    return [
        cast(dict[str, object], item)
        for item in cast(list[object], raw)
        if isinstance(item, dict)
    ]


def lodash(found: Inspection) -> dict[str, object]:
    matching = [item for item in dependencies(found) if item["name"] == "lodash"]
    assert len(matching) == 1, found.data["dependencies"]
    return matching[0]


def concern_titles(found: Inspection) -> list[str]:
    return [
        str(item["title"])
        for item in cast(list[dict[str, Any]], found.data["concerns"])
    ]


def test_a_vulnerable_lock_is_flagged_and_raised(tmp_path: Path) -> None:
    root = copy_tree(VULN, tmp_path / "vuln")
    inspection = inspect_tree(root)
    updated, scanned = scan_advisories(root, inspection, OSV)
    assert scanned.tool == TOOL
    assert scanned.concerns == ()
    dep = lodash(updated)
    assert dep["vulnerable"] is True
    assert dep["advisoryUrl"] == URL
    assert dep["version"] == "4.17.20"
    assert dep["path"] == "package-lock.json"
    assert len(scanned.raised) == 1
    raised = scanned.raised[0]
    assert raised == Raised(
        rule=f"osv:{ADVISORY}",
        identity=raised.identity,
        title=f"lodash@4.17.20 affected by {ADVISORY}",
        severity="high",
        confidence="confirmed",
        category="vulnerable_dependency",
        path="package-lock.json",
        line=cast(int | None, dep["line"]),
        evidence=raised.evidence,
        remediation=raised.remediation,
        advisory_url=URL,
    )
    assert ADVISORY in raised.evidence
    assert "4.17.20" in raised.evidence


def test_the_fixed_lock_is_clean(tmp_path: Path) -> None:
    root = copy_tree(FIXED, tmp_path / "fixed")
    inspection = inspect_tree(root)
    updated, scanned = scan_advisories(root, inspection, OSV)
    assert scanned.raised == ()
    assert scanned.concerns == ()
    dep = lodash(updated)
    assert dep["version"] == "4.17.21"
    assert dep["vulnerable"] is False
    assert dep["advisoryUrl"] is None


def test_survey_with_the_fixture_db_raises_only_on_the_vulnerable_tree(
    tmp_path: Path,
) -> None:
    vuln = survey(copy_tree(VULN, tmp_path / "vuln"), osv_dir=OSV)
    fixed = survey(copy_tree(FIXED, tmp_path / "fixed"), osv_dir=OSV)
    assert [scan.tool for scan in vuln.scans] == [
        "credential-scan",
        "static-analysis",
        TOOL,
    ]
    assert [scan.tool for scan in fixed.scans] == [
        "credential-scan",
        "static-analysis",
        TOOL,
    ]
    assert lodash(vuln.inspection)["vulnerable"] is True
    assert lodash(fixed.inspection)["vulnerable"] is False
    advisory = next(scan for scan in vuln.scans if scan.tool == TOOL)
    assert [raised.rule for raised in advisory.raised] == [f"osv:{ADVISORY}"]
    assert next(scan for scan in fixed.scans if scan.tool == TOOL).raised == ()


def test_without_an_osv_dir_ecosystems_are_unchecked(tmp_path: Path) -> None:
    root = copy_tree(VULN, tmp_path / "vuln")
    found = survey(root, osv_dir=None)
    dep = lodash(found.inspection)
    assert dep["vulnerable"] is False
    assert "Advisories for npm were not checked" in concern_titles(found.inspection)
    advisory = next(scan for scan in found.scans if scan.tool == TOOL)
    assert advisory.raised == ()
    # Incomplete: prior advisory findings must stay open.
    assert advisory.cut_short is True
    assert "package-lock.json" in advisory.unread


def test_a_missing_osv_dir_is_unchecked(tmp_path: Path) -> None:
    root = copy_tree(VULN, tmp_path / "vuln")
    found = survey(root, osv_dir=tmp_path / "absent-osv")
    assert "Advisories for npm were not checked" in concern_titles(found.inspection)
    advisory = next(scan for scan in found.scans if scan.tool == TOOL)
    assert "absent-osv" in str(advisory.concerns[0]["detail"])
    assert advisory.cut_short is True
    assert "package-lock.json" in advisory.unread


def test_an_ecosystem_without_records_is_unchecked(tmp_path: Path) -> None:
    root = tmp_path / "py"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        '[project]\nname = "app"\ndependencies = ["requests==2.0.0"]\n'
    )
    (root / "uv.lock").write_text(
        'version = 1\n\n[[package]]\nname = "requests"\nversion = "2.0.0"\n'
    )
    # Fixture DB that covers npm only — PyPI is present in the golden OSV
    # fixture, so this uses a directory without PyPI records.
    osv = tmp_path / "osv-npm-only"
    (osv / "npm").mkdir(parents=True)
    (osv / "dated").write_text("2026-11-15\n")
    (osv / "npm" / "npm-noop.json").write_text(
        '{"id":"NPM-NOOP","summary":"noop","affected":[]}\n'
    )
    _, scanned = scan_advisories(root, inspect_tree(root), osv)
    assert scanned.raised == ()
    assert scanned.concerns[0]["title"] == "Advisories for pypi were not checked"
    assert scanned.cut_short is False
    assert "uv.lock" in scanned.unread


def test_go_mod_selected_versions_are_matched(tmp_path: Path) -> None:
    root = tmp_path / "go"
    root.mkdir()
    (root / "go.mod").write_text(
        "module example.com/app\n\ngo 1.23\n\nrequire github.com/example/lib v1.2.3\n"
    )
    (root / "go.sum").write_text("")
    (root / "main.go").write_text("package main\n")
    osv = tmp_path / "osv"
    (osv / "Go").mkdir(parents=True)
    (osv / "dated").write_text("2026-11-15\n")
    (osv / "Go" / "GO-TEST-1.json").write_text(
        """\
{
  "id": "GO-TEST-1",
  "summary": "example lib",
  "affected": [
    {
      "package": {"ecosystem": "Go", "name": "github.com/example/lib"},
      "ranges": [
        {"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "1.2.4"}]}
      ]
    }
  ],
  "database_specific": {"severity": "HIGH"}
}
"""
    )
    updated, scanned = scan_advisories(root, inspect_tree(root), osv)
    assert scanned.cut_short is False
    assert scanned.concerns == ()
    assert [raised.rule for raised in scanned.raised] == ["osv:GO-TEST-1"]
    assert scanned.raised[0].path == "go.mod"
    go_deps = [
        dep
        for dep in updated.data["dependencies"]
        if dep["name"] == "github.com/example/lib"
    ]
    assert len(go_deps) == 1
    assert go_deps[0]["vulnerable"] is True
    assert go_deps[0]["advisoryUrl"] == "https://osv.dev/vulnerability/GO-TEST-1"
