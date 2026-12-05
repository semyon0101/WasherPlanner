from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, ForeignKey, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base

if TYPE_CHECKING:
    from backend.app.models.booking import Booking
    from backend.app.models.dormitory import Dormitory
    from backend.app.models.floor import Floor
    from backend.app.models.issue import Issue


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    token_version: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    floor_id: Mapped[int | None] = mapped_column(
        ForeignKey("floors.id", ondelete="SET NULL")
    )

    admin_profile: Mapped["Admin | None"] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    dorm_admin_profiles: Mapped[list["DormitoryAdmin"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    bookings: Mapped[list["Booking"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    reported_issues: Mapped[list["Issue"]] = relationship(
        back_populates="reporter",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    floor: Mapped["Floor | None"] = relationship(back_populates="users")


class Admin(Base):
    """Superuser profile with system-wide privileges."""

    __tablename__ = "admins"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="admin_profile")


class DormitoryAdmin(Base):
    """Staff member profile scoped to manage a specific dormitory."""

    __tablename__ = "dormitory_admins"
    __table_args__ = (
        UniqueConstraint("user_id", "dormitory_id", name="uq_user_id_its_dormitory_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    dormitory_id: Mapped[int] = mapped_column(
        ForeignKey("dormitories.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    user: Mapped["User"] = relationship(back_populates="dorm_admin_profiles")
    dormitory: Mapped["Dormitory"] = relationship(back_populates="admins")
