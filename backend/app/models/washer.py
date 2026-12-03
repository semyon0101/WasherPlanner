from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Text, false, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base

if TYPE_CHECKING:
    from backend.app.models.booking import Booking
    from backend.app.models.floor import Floor


class Washer(Base):
    __tablename__ = "washers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    description: Mapped[str | None] = mapped_column(Text)
    floor_id: Mapped[int] = mapped_column(
        ForeignKey("floors.id", ondelete="CASCADE"), index=True
    )
    is_available: Mapped[bool] = mapped_column(server_default=true())
    is_running: Mapped[bool] = mapped_column(server_default=false())
    running_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    floor: Mapped["Floor"] = relationship(back_populates="washers")
    bookings: Mapped[list["Booking"]] = relationship(
        back_populates="washer", cascade="all, delete-orphan", passive_deletes=True
    )
