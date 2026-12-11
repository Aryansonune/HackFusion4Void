"""ORM model for grievance_category_master.csv (authoritative policy source)."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class GrievanceCategoryMaster(Base):
    """Synthetic Category Master preserving all 12 source CSV columns."""

    __tablename__ = "grievance_category_master"
    __table_args__ = (
        CheckConstraint("sla_days > 0", name="sla_days_positive"),
    )

    category_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    category: Mapped[str] = mapped_column(String(128), nullable=False)
    subcategory: Mapped[str] = mapped_column(String(255), nullable=False)
    responsible_department_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey(
            "department_directory.department_id",
            name="fk_category_master_resp_dept",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    responsible_department: Mapped[str] = mapped_column(String(255), nullable=False)
    default_assignee: Mapped[str] = mapped_column(String(255), nullable=False)
    sla_days: Mapped[int] = mapped_column(Integer, nullable=False)
    sensitive: Mapped[bool] = mapped_column(Boolean, nullable=False)
    identity_hiding: Mapped[bool] = mapped_column(Boolean, nullable=False)
    default_priority: Mapped[str] = mapped_column(String(32), nullable=False)
    auto_resolution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    policy_note: Mapped[str] = mapped_column(Text, nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
