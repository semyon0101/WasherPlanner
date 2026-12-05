from datetime import UTC, datetime
from datetime import date as CalendarDate
from typing import Annotated

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
)

from backend.app.models.booking import BookingStatus
from backend.app.schemas.pagination import PaginationParams


class BookingCreateDTO(BaseModel):
    washer_id: Annotated[int, Field(gt=0, le=2**31 - 1, strict=True)]
    start_time: AwareDatetime
    end_time: AwareDatetime

    @field_validator("start_time", "end_time")
    @classmethod
    def normalize_time(cls, value: datetime) -> datetime:
        try:
            return value.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("Booking time is outside the supported UTC range") from exc


class BookingDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    washer_id: int
    user_id: int
    start_time: datetime
    end_time: datetime
    status: BookingStatus
    created_at: datetime
    cancelled_at: datetime | None

    @field_validator("start_time", "end_time", "created_at", "cancelled_at")
    @classmethod
    def normalize_time(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @computed_field
    @property
    def is_completed(self) -> bool:
        return self.status == BookingStatus.ACTIVE and self.end_time <= datetime.now(
            UTC
        )


class MyBookingFilters(PaginationParams):
    washer_id: Annotated[int | None, Field(gt=0, le=2**31 - 1)] = None
    dormitory_id: Annotated[int | None, Field(gt=0, le=2**31 - 1)] = None
    status: BookingStatus | None = None
    date: CalendarDate | None = None
    hours: Annotated[int | None, Field(ge=0)] = None


class BookingFilters(MyBookingFilters):
    user_id: Annotated[int | None, Field(gt=0, le=2**31 - 1)] = None


class WasherBookingFilters(PaginationParams):
    date: CalendarDate | None = None


class WasherBookingDTO(BaseModel):
    id: int
    duration_minutes: int


class AvailabilityWindowDTO(BaseModel):
    start_time: AwareDatetime
    end_time: AwareDatetime


class WasherAvailabilityDTO(BaseModel):
    washer_id: int
    date: CalendarDate
    timezone: str
    min_duration_minutes: int
    max_duration_minutes: int
    latest_start: AwareDatetime | None
    windows: list[AvailabilityWindowDTO]
