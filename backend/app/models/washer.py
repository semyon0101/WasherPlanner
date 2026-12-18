from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, String, Text, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base

if TYPE_CHECKING:
    from backend.app.models.booking import Booking
    from backend.app.models.floor import Floor


class WasherOperatingStatus(StrEnum):
    IDLE = "idle"
    STARTING = "starting"
    WASHING = "washing"
    RINSING = "rinsing"
    SPINNING = "spinning"
    COMPLETED = "completed"
    WORKING_UNKNOWN = "working_unknown"


class Washer(Base):
    __tablename__ = "washers"
    __table_args__ = (UniqueConstraint("device_id", name="uq_washers_device_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    description: Mapped[str | None] = mapped_column(Text)
    floor_id: Mapped[int] = mapped_column(
        ForeignKey("floors.id", ondelete="CASCADE"), index=True
    )
    is_available: Mapped[bool] = mapped_column(server_default=true())
    device_id: Mapped[str | None] = mapped_column(String(12))
    operating_status: Mapped[WasherOperatingStatus] = mapped_column(
        Enum(
            WasherOperatingStatus,
            values_callable=lambda statuses: [status.value for status in statuses],
            name="washer_operating_status",
            native_enum=False,
            create_constraint=True,
        ),
        server_default=WasherOperatingStatus.IDLE.value,
    )
    running_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    floor: Mapped["Floor"] = relationship(back_populates="washers")
    bookings: Mapped[list["Booking"]] = relationship(
        back_populates="washer", cascade="all, delete-orphan", passive_deletes=True
    )
