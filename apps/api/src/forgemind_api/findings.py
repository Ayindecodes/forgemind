"""The findings on an organization's repositories, kept up to date with what
each scan raises.

A finding is one row from the first scan that raises it to the last: found
again, it is the same finding, at the commit and line it was found at last. A
scan that no longer finds it closes it at the commit that scan read, unless
the scan could not speak for where it was. Dismissed, it stays dismissed until
a person reopens it or its dismiss expiry is reached on the next index.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import case, select
from sqlalchemy.orm import Session as DbSession

from forgemind_api.auth import Principal, now
from forgemind_api.errors import ApiFailure
from forgemind_api.models import Repository, SecurityFinding
from forgemind_api.models.repositories import SEVERITIES
from forgemind_api.organizations import audit, require_org, require_role
from forgemind_api.scanning import Scanned, fingerprint

# Who may set a finding aside or bring it back.
TRIAGERS = ("owner", "admin", "developer")


def clear_dismissal(finding: SecurityFinding) -> None:
    finding.dismissed_at = None
    finding.dismissed_by_id = None
    finding.dismissed_by_name = None
    finding.dismiss_reason = None
    finding.dismiss_until = None


def expire_dismissals(findings: Iterable[SecurityFinding], at: datetime) -> None:
    """Dismissals whose until time has passed become open again for reconcile."""
    for finding in findings:
        if (
            finding.status == "dismissed"
            and finding.dismiss_until is not None
            and finding.dismiss_until <= at
        ):
            finding.status = "open"
            clear_dismissal(finding)


def record_findings(
    db: DbSession,
    repo: Repository,
    commit: str,
    scans: tuple[Scanned, ...],
    at: datetime,
) -> dict[str, int]:
    """Brings the repository's findings up to date with what was raised at
    `commit`. Returns how many were raised for the first time, found again,
    and closed."""
    counts = {"raised": 0, "found_again": 0, "closed": 0}
    for scanned in scans:
        rows = list(
            db.scalars(
                select(SecurityFinding)
                .where(
                    SecurityFinding.repository_id == repo.id,
                    SecurityFinding.tool == scanned.tool,
                    SecurityFinding.fingerprint.is_not(None),
                )
                .with_for_update()
            )
        )
        expire_dismissals(rows, at)
        known = {
            finding.fingerprint: finding
            for finding in rows
            if finding.fingerprint is not None
        }
        seen: set[str] = set()
        for raised in scanned.raised:
            mark = fingerprint(scanned.tool, raised)
            if mark in seen:
                continue
            seen.add(mark)
            finding = known.get(mark)
            if finding is None:
                finding = SecurityFinding(
                    organization_id=repo.organization_id,
                    repository_id=repo.id,
                    tool=scanned.tool,
                    rule=raised.rule,
                    fingerprint=mark,
                    status="open",
                    detected_at=at,
                )
                db.add(finding)
                counts["raised"] += 1
            else:
                counts["found_again"] += 1
                if finding.status == "fixed":
                    # It is back: the same finding, open again.
                    finding.status = "open"
                    finding.fixed_at = None
                    finding.fixed_commit = None
            finding.title = raised.title
            finding.severity = raised.severity
            finding.confidence = raised.confidence
            finding.category = raised.category
            finding.commit = commit
            finding.path = raised.path
            finding.line = raised.line
            finding.evidence = raised.evidence
            finding.remediation = raised.remediation
            finding.advisory_url = raised.advisory_url
        if scanned.cut_short:
            # It did not reach the end, so it cannot say what is gone.
            continue
        for mark, finding in known.items():
            if (
                mark not in seen
                and finding.status == "open"
                and finding.path not in scanned.unread
            ):
                finding.status = "fixed"
                finding.fixed_at = at
                finding.fixed_commit = commit
                counts["closed"] += 1
    db.flush()
    return counts


def finding_of(
    db: DbSession, organization_id: uuid.UUID, finding_id: str
) -> SecurityFinding:
    try:
        parsed = uuid.UUID(finding_id)
    except ValueError:
        raise ApiFailure("not_found", "No such finding") from None
    finding = db.get(SecurityFinding, parsed)
    if finding is None or finding.organization_id != organization_id:
        raise ApiFailure("not_found", "No such finding")
    repo = db.get(Repository, finding.repository_id)
    if repo is None or repo.status == "revoked":
        raise ApiFailure("not_found", "No such finding")
    return finding


def dismiss_finding(
    db: DbSession,
    principal: Principal,
    finding_id: str,
    reason: str,
    until: datetime | None,
) -> SecurityFinding:
    organization_id = require_org(principal)
    require_role(principal, TRIAGERS)
    finding = finding_of(db, organization_id, finding_id)
    if finding.status != "open":
        raise ApiFailure("conflict", "Only an open finding can be dismissed")
    if until is not None and until <= now():
        raise ApiFailure("invalid", "Dismiss until must be in the future")
    stamp = now()
    finding.status = "dismissed"
    finding.dismissed_at = stamp
    finding.dismissed_by_id = principal.user.id
    finding.dismissed_by_name = principal.user.name
    finding.dismiss_reason = reason
    finding.dismiss_until = until
    finding.fixed_at = None
    finding.fixed_commit = None
    audit(
        db,
        organization_id,
        principal.user,
        "finding.dismissed",
        "finding",
        str(finding.id),
        finding.title,
        {
            "reason": reason,
            "until": until.isoformat() if until is not None else None,
            "repositoryId": str(finding.repository_id),
        },
    )
    db.flush()
    return finding


def reopen_finding(
    db: DbSession, principal: Principal, finding_id: str
) -> SecurityFinding:
    organization_id = require_org(principal)
    require_role(principal, TRIAGERS)
    finding = finding_of(db, organization_id, finding_id)
    if finding.status != "dismissed":
        raise ApiFailure("conflict", "Only a dismissed finding can be reopened")
    finding.status = "open"
    clear_dismissal(finding)
    audit(
        db,
        organization_id,
        principal.user,
        "finding.reopened",
        "finding",
        str(finding.id),
        finding.title,
        {"repositoryId": str(finding.repository_id)},
    )
    db.flush()
    return finding


def findings_page(
    db: DbSession,
    organization_id: uuid.UUID,
    cursor: str | None,
    limit: int,
    repository_id: str | None = None,
    severity: str | None = None,
    status: str | None = None,
) -> tuple[list[SecurityFinding], str | None]:
    """The organization's findings on the repositories it has connected, the
    most severe first and then the most recently raised."""
    try:
        offset = int(cursor) if cursor else 0
    except ValueError:
        raise ApiFailure("invalid", "Invalid cursor") from None
    if offset < 0:
        raise ApiFailure("invalid", "Invalid cursor")
    query = (
        select(SecurityFinding)
        .join(Repository, Repository.id == SecurityFinding.repository_id)
        .where(
            SecurityFinding.organization_id == organization_id,
            # A repository that was disconnected is no longer read, so what
            # was found in it cannot be kept up to date.
            Repository.status != "revoked",
        )
    )
    if repository_id is not None:
        try:
            wanted = uuid.UUID(repository_id)
        except ValueError:
            return [], None
        query = query.where(SecurityFinding.repository_id == wanted)
    if severity is not None:
        query = query.where(SecurityFinding.severity == severity)
    if status is not None:
        query = query.where(SecurityFinding.status == status)
    rank = case(
        {level: place for place, level in enumerate(SEVERITIES)},
        value=SecurityFinding.severity,
    )
    rows = db.scalars(
        query.order_by(rank, SecurityFinding.detected_at.desc(), SecurityFinding.id)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return list(rows[:limit]), (str(offset + limit) if len(rows) > limit else None)
