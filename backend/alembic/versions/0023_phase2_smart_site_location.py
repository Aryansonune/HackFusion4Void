"""Add nullable Phase 2 Smart Site Location columns to grievances table."""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0023_phase2_smart_site_location"
down_revision: str | Sequence[str] | None = "0022_ext1_grievance_policy_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("grievances", sa.Column("location_source", sa.String(length=16), nullable=True))
    op.add_column("grievances", sa.Column("latitude", sa.Float(), nullable=True))
    op.add_column("grievances", sa.Column("longitude", sa.Float(), nullable=True))
    op.add_column("grievances", sa.Column("location_accuracy_m", sa.Float(), nullable=True))
    op.add_column("grievances", sa.Column("location_address", sa.Text(), nullable=True))
    op.add_column("grievances", sa.Column("reverse_geocoded_address", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("grievances", "reverse_geocoded_address")
    op.drop_column("grievances", "location_address")
    op.drop_column("grievances", "location_accuracy_m")
    op.drop_column("grievances", "longitude")
    op.drop_column("grievances", "latitude")
    op.drop_column("grievances", "location_source")
