from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base

if TYPE_CHECKING:
    from backend.app.models.floor import Floor
    from backend.app.models.user import DormitoryAdmin


class Dormitory(Base):
    __tablename__ = "dormitories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    address: Mapped[str]
    timezone: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    floors: Mapped[list["Floor"]] = relationship(
        back_populates="dormitory",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    admins: Mapped[list["DormitoryAdmin"]] = relationship(
        back_populates="dormitory",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
