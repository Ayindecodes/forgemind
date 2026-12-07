"""Repository connections, their analyses and the findings raised on them."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from forgemind_api.models.base import Base, IdMixin, TimestampsMixin, enum

CONNECTION_STATUSES = ("connected", "analyzing", "error", "revoked")
SEVERITIES = ("critical", "high", "medium", "low", "info")
CONFIDENCES = ("confirmed", "likely", "suspected")
FINDING_CATEGORIES = (
    "vulnerable_dependency",
    "exposed_credential",
    "injection",
    "deserialization",
    "xss",
    "access_control",
    "subprocess",
    "configuration",
    "missing_tests",
    "other",
)


class Repository(IdMixin, TimestampsMixin, Base):
    """A GitHub repository connected to an organization through the App."""

    __tablename__ = "repositories"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    installation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("github_installations.id", ondelete="SET NULL")
    )
    github_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    private: Mapped[bool] = mapped_column(Boolean, nullable=False)
    default_branch: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        enum("connection_status", *CONNECTION_STATUSES), nullable=False
    )
    status_message: Mapped[str | None] = mapped_column(Text)
    # [{ name, share }], share between 0 and 1.
    languages: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    last_analyzed_commit: Mapped[str | None] = mapped_column(Text)
    last_analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The indexing of a repository that is "analyzing": how many times it has
    # been picked up, when it was last put on the queue, which worker holds
    # it, and when that worker last proved it. A worker that no longer holds
    # it writes nothing.
    index_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    index_dispatched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    index_worker_id: Mapped[str | None] = mapped_column(Text)
    index_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Its default branch moved after a worker picked it up, so what that
    # worker finds may be of a commit the branch has left: it is indexed once
    # more when the worker is done.
    index_again: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    __table_args__ = (
        UniqueConstraint("organization_id", "github_id"),
        Index("ix_repositories_organization_id_status", "organization_id", "status"),
        Index(
            "ix_repositories_analyzing",
            "index_heartbeat_at",
            postgresql_where=text("status = 'analyzing'"),
        ),
    )


class RepositoryAnalysis(IdMixin, Base):
    """What was learned about a repository at one commit."""

    __tablename__ = "repository_analyses"

    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    commit: Mapped[str] = mapped_column(Text, nullable=False)
    analyzed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    # frameworks, entryPoints, modules, dependencies, testCommands,
    # buildCommands, documentation, concerns: the contract's analysis shape.
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (UniqueConstraint("repository_id", "commit"),)


class SourceDeclaration(IdMixin, Base):
    """A top-level declaration found by parsing source at one commit."""

    __tablename__ = "source_declarations"

    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    commit: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    line: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "repository_id",
            "commit",
            "name",
            "path",
            "line",
            name="uq_source_declarations_location",
        ),
        Index(
            "ix_source_declarations_lookup",
            "repository_id",
            "commit",
            "name",
        ),
    )


class SecurityFinding(IdMixin, Base):
    """Something found in a repository, at the commit it was last found at."""

    __tablename__ = "security_findings"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(
        enum("finding_severity", *SEVERITIES), nullable=False
    )
    confidence: Mapped[str] = mapped_column(
        enum("finding_confidence", *CONFIDENCES), nullable=False
    )
    category: Mapped[str] = mapped_column(
        enum("finding_category", *FINDING_CATEGORIES), nullable=False
    )
    # The commit `path` and `line` are a place in: the last one it was found at.
    commit: Mapped[str] = mapped_column(Text, nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    line: Mapped[int | None] = mapped_column(Integer)
    evidence: Mapped[str] = mapped_column(Text, nullable=False, default="")
    remediation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    advisory_url: Mapped[str | None] = mapped_column(Text)
    tool: Mapped[str] = mapped_column(Text, nullable=False)
    # For a finding a scan of the repository raised: the rule it was raised
    # under, and what tells it from every other finding on the repository, so
    # that the next scan knows it again. Neither holds anything that was read.
    rule: Mapped[str | None] = mapped_column(Text)
    fingerprint: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        enum("finding_status", "open", "fixed", "dismissed"),
        nullable=False,
        default="open",
    )
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    # When a scan first failed to find it again, and at which commit.
    fixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fixed_commit: Mapped[str | None] = mapped_column(Text)
    # Set aside by a person: who, when, why, and optionally until when.
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    dismissed_by_name: Mapped[str | None] = mapped_column(Text)
    dismiss_reason: Mapped[str | None] = mapped_column(Text)
    dismiss_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_security_findings_repository_id_status", "repository_id", "status"),
        Index(
            "ix_security_findings_fingerprint",
            "repository_id",
            "fingerprint",
            unique=True,
            postgresql_where=text("fingerprint IS NOT NULL"),
        ),
    )
