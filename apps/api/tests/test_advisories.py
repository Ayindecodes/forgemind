"""Advisory matching on golden vulnerable and fixed lockfiles."""

from __future__ import annotations

import shutil
from pathlib import Path

from forgemind_api.advisories import TOOL, scan_advisories
from forgemind_api.inspection import inspect_tree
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


def lodash(deps: list[dict]) -> dict:
    matching = [item for item in deps if item["name"] == "lodash"]
    assert len(matching) == 1, deps
    return matching[0]


def test_a_vulnerable_lock_is_flagged_and_raised(tmp_path: Path) -> None:
    root = copy_tree(VULN, tmp_path / "vuln")
    inspection = inspect_tree(root)
    updated, scanned = scan_advisories(root, inspection, OSV)
    assert scanned.tool == TOOL
    assert scanned.concerns == ()
    dep = lodash(updated.data["dependencies"])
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
        line=dep["line"],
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
    dep = lodash(updated.data["dependencies"])
    assert dep["version"] == "4.17.21"
    assert dep["vulnerable"] is False
    assert dep["advisoryUrl"] is None


def test_survey_with_the_fixture_db_raises_only_on_the_vulnerable_tree(
    tmp_path: Path,
) -> None:
    vuln = survey(copy_tree(VULN, tmp_path / "vuln"), osv_dir=OSV)
    fixed = survey(copy_tree(FIXED, tmp_path / "fixed"), osv_dir=OSV)
    assert [scan.tool for scan in vuln.scans] == ["credential-scan", TOOL]
    assert [scan.tool for scan in fixed.scans] == ["credential-scan", TOOL]
    assert lodash(vuln.inspection.data["dependencies"])["vulnerable"] is True
    assert lodash(fixed.inspection.data["dependencies"])["vulnerable"] is False
    [_, advisory] = vuln.scans
    assert [raised.rule for raised in advisory.raised] == [f"osv:{ADVISORY}"]
    assert fixed.scans[1].raised == ()


def test_without_an_osv_dir_ecosystems_are_unchecked(tmp_path: Path) -> None:
    root = copy_tree(VULN, tmp_path / "vuln")
    found = survey(root, osv_dir=None)
    dep = lodash(found.inspection.data["dependencies"])
    assert dep["vulnerable"] is False
    titles = [item["title"] for item in found.inspection.data["concerns"]]
    assert "Advisories for npm were not checked" in titles
    assert found.scans[1].raised == ()


def test_a_missing_osv_dir_is_unchecked(tmp_path: Path) -> None:
    root = copy_tree(VULN, tmp_path / "vuln")
    found = survey(root, osv_dir=tmp_path / "absent-osv")
    titles = [item["title"] for item in found.inspection.data["concerns"]]
    assert "Advisories for npm were not checked" in titles
    assert "absent-osv" in found.scans[1].concerns[0]["detail"]


def test_an_ecosystem_without_records_is_unchecked(tmp_path: Path) -> None:
    root = tmp_path / "py"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        '[project]\nname = "app"\ndependencies = ["requests==2.0.0"]\n'
    )
    (root / "uv.lock").write_text(
        'version = 1\n\n[[package]]\nname = "requests"\nversion = "2.0.0"\n'
    )
    _, scanned = scan_advisories(root, inspect_tree(root), OSV)
    assert scanned.raised == ()
    assert scanned.concerns[0]["title"] == "Advisories for pypi were not checked"
