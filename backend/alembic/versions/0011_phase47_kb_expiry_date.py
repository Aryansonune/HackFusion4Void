"""Add nullable expiry_date column to knowledge_documents for policy validity filtering.

Revision ID: 0011_phase47_kb_expiry_date
Revises: 0010_phase46_sla_escalations
Create Date: 2026-12-24 18:10:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0011_phase47_kb_expiry_date"
down_revision: Union[str, Sequence[str], None] = "0010_phase46_sla_escalations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "knowledge_documents",
        sa.Column("expiry_date", sa.Date(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("knowledge_documents", "expiry_date")
