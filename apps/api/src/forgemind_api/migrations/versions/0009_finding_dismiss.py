"""finding dismiss

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-07 07:10:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "security_findings",
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "security_findings",
        sa.Column("dismissed_by_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "security_findings",
        sa.Column("dismissed_by_name", sa.Text(), nullable=True),
    )
    op.add_column(
        "security_findings",
        sa.Column("dismiss_reason", sa.Text(), nullable=True),
    )
    op.add_column(
        "security_findings",
        sa.Column("dismiss_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_security_findings_dismissed_by_id_users"),
        "security_findings",
        "users",
        ["dismissed_by_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_security_findings_dismissed_by_id_users"),
        "security_findings",
        type_="foreignkey",
    )
    op.drop_column("security_findings", "dismiss_until")
    op.drop_column("security_findings", "dismiss_reason")
    op.drop_column("security_findings", "dismissed_by_name")
    op.drop_column("security_findings", "dismissed_by_id")
    op.drop_column("security_findings", "dismissed_at")
