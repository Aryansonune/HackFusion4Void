"""ORM model for department_directory.csv (20 synthetic routing records)."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DepartmentDirectory(Base):
    """Synthetic department directory preserving all 10 source CSV columns."""

    __tablename__ = "department_directory"

    department_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    department_name: Mapped[str] = mapped_column(String(255), nullable=False)
    service_scope: Mapped[str] = mapped_column(Text, nullable=False)
    jurisdiction_type: Mapped[str] = mapped_column(String(64), nullable=False)
    jurisdiction_mapping: Mapped[str] = mapped_column(Text, nullable=False)
    contact_email_demo: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_channel: Mapped[str] = mapped_column(String(128), nullable=False)
    mock_webhook_id: Mapped[str] = mapped_column(String(64), nullable=False)
    is_real_contact: Mapped[bool] = mapped_column(Boolean, nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
