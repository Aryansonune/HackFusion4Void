"""ORM models for Phase 4.5 deterministic duplicate-grievance groups and links."""

from datetime import datetime
from enum import Enum
import uuid

import sqlalchemy as sa
from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


class DuplicateGroupStatus(str, Enum):
    """Lifecycle status for a duplicate-grievance group (independent of grievance status)."""

    OPEN = "OPEN"
    CLOSED = "CLOSED"


class DuplicateMemberRole(str, Enum):
    """Role of a grievance inside a duplicate group."""

    PRIMARY = "PRIMARY"
    DUPLICATE = "DUPLICATE"


class DuplicateGroup(Base):
    """Human-approved grouping of related/duplicate grievances preserving all originals."""

    __tablename__ = "duplicate_groups"
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'CLOSED')",
            name="valid_dup_group_status",
        ),
        Index("ix_dup_groups_dept_status", "department_id", "status"),
    )

    group_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    primary_grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "grievances.grievance_id",
            name="fk_dup_groups_primary_grievance",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    department_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "department_directory.department_id",
            name="fk_dup_groups_department",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    category_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "grievance_category_master.category_id",
            name="fk_dup_groups_category",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=DuplicateGroupStatus.OPEN.value,
    )
    created_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_dup_groups_created_by_user",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        onupdate=utc_now,
    )


class DuplicateGroupMember(Base):
    """Link associating a grievance with a human-confirmed duplicate group."""

    __tablename__ = "duplicate_group_members"
    __table_args__ = (
        UniqueConstraint("group_id", "grievance_id", name="uq_dup_member_group_grievance"),
        CheckConstraint(
            "member_role IN ('PRIMARY', 'DUPLICATE')",
            name="valid_dup_member_role",
        ),
        CheckConstraint(
            "similarity_score IS NULL OR (similarity_score >= 0.0 AND similarity_score <= 1.0)",
            name="valid_dup_member_score",
        ),
        Index("ix_dup_members_group_role", "group_id", "member_role"),
    )

    member_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    group_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "duplicate_groups.group_id",
            name="fk_dup_members_group",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    grievance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "grievances.grievance_id",
            name="fk_dup_members_grievance",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    member_role: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=DuplicateMemberRole.DUPLICATE.value,
    )
    similarity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    matching_reasons_json: Mapped[list[str]] = mapped_column(
        sa.JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    linked_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_dup_members_linked_by_user",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    linked_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
    )
