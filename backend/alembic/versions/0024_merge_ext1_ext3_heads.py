"""Merge the Extension 1 and Extension 3 migration branches."""

from typing import Sequence, Union

revision: str = "0024_merge_ext1_ext3_heads"
down_revision: Union[str, Sequence[str], None] = (
    "0023_phase2_smart_site_location",
    "0021_silent_citizen_followups",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
