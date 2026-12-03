from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base

if TYPE_CHECKING:
    from backend.app.models.user import User


class IssueTargetType(StrEnum):
    WASHER = "WASHER"
    BOOKING = "BOOKING"
    USER = "USER"


class IssueStatus(StrEnum):
    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    REJECTED = "REJECTED"


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (
        Index("ix_issues_target_type_target_id", "target_type", "target_id"),
        Index("ix_issues_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    reporter_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    target_type: Mapped[IssueTargetType] = mapped_column(
        Enum(
            IssueTargetType,
            name="issue_target_type",
            native_enum=False,
            create_constraint=True,
        )
    )
    target_id: Mapped[int]
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[IssueStatus] = mapped_column(
        Enum(
            IssueStatus,
            name="issue_status",
            native_enum=False,
            create_constraint=True,
        ),
        server_default=IssueStatus.OPEN.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    reporter: Mapped["User"] = relationship(back_populates="reported_issues")
