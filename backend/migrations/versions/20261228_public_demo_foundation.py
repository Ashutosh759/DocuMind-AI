"""Add document expiry and atomic public-demo usage counters.

Revision ID: public_demo_0002
Revises: 38f2443d1395
Create Date: 2026-12-28
"""

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "public_demo_0002"
down_revision: str | None = "38f2443d1395"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_documents_expires_at", "documents", ["expires_at"])
    op.create_table(
        "daily_usage_counters",
        sa.Column("counter_key", sa.String(length=220), nullable=False),
        sa.Column("used_units", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("used_units >= 0", name="used_units_nonnegative"),
        sa.PrimaryKeyConstraint("counter_key", name="pk_daily_usage_counters"),
    )


def downgrade() -> None:
    op.drop_table("daily_usage_counters")
    op.drop_index("ix_documents_expires_at", table_name="documents")
    op.drop_column("documents", "expires_at")
