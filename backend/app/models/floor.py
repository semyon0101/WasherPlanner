from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base

if TYPE_CHECKING:
    from backend.app.models.dormitory import Dormitory
    from backend.app.models.user import User
    from backend.app.models.washer import Washer


class Floor(Base):
    __tablename__ = "floors"
    __table_args__ = (
        UniqueConstraint(
            "dormitory_id", "number", name="uq_floors_dormitory_id_number"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    dormitory_id: Mapped[int] = mapped_column(
        ForeignKey("dormitories.id", ondelete="CASCADE")
    )
    number: Mapped[int]

    dormitory: Mapped["Dormitory"] = relationship(back_populates="floors")
    users: Mapped[list["User"]] = relationship(
        back_populates="floor", passive_deletes=True
    )
    washers: Mapped[list["Washer"]] = relationship(
        back_populates="floor",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
