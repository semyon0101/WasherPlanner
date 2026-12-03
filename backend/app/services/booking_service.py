from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import ColumnElement
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import (
    BadRequestError,
    ConfigurationError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from backend.app.models.booking import Booking, BookingStatus
from backend.app.models.user import User
from backend.app.models.washer import Washer
from backend.app.repositories.booking_repository import BookingRepository
from backend.app.repositories.user_repository import UserRepository
from backend.app.repositories.washer_repository import WasherRepository
from backend.app.schemas.booking import (
    AvailabilityWindowDTO,
    BookingCreateDTO,
    BookingFilters,
    WasherAvailabilityDTO,
)
from backend.app.services.access_service import can_manage_dormitory


ONE_MINUTE = timedelta(minutes=1)


def _ceil_to_minute(value: datetime) -> datetime:
    rounded = value.replace(second=0, microsecond=0)
    return rounded if value == rounded else rounded + ONE_MINUTE


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _washer_time_zone(washer: Washer) -> ZoneInfo:
    try:
        return ZoneInfo(washer.floor.dormitory.timezone)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ConfigurationError("Washer dormitory has an invalid time zone") from exc


def _local_day_bounds(day: date, timezone: ZoneInfo) -> tuple[datetime, datetime]:
    try:
        start = datetime.combine(day, time.min, timezone).astimezone(UTC)
        end = datetime.combine(day + timedelta(days=1), time.min, timezone).astimezone(UTC)
    except OverflowError as exc:
        raise BadRequestError("Date falls outside the supported range") from exc
    return start, end


def create_booking(
    db: Session,
    user_id: int,
    payload: BookingCreateDTO,
    *,
    bookings: BookingRepository,
    users: UserRepository,
    washers: WasherRepository,
) -> Booking:
    start, end = payload.start_time, payload.end_time
    if start.second or start.microsecond or end.second or end.microsecond:
        raise BadRequestError("Booking times must be specified to the minute")
    settings = get_settings()
    if not timedelta(minutes=settings.BOOKING_MIN_DURATION_MINUTES) <= end - start <= timedelta(
        minutes=settings.BOOKING_MAX_DURATION_MINUTES
    ):
        raise BadRequestError(
            "Booking duration must be between "
            f"{settings.BOOKING_MIN_DURATION_MINUTES} and "
            f"{settings.BOOKING_MAX_DURATION_MINUTES} minutes"
        )

    # Lock the user first to enforce the quota across washers, then lock the washer.
    if users.lock_by_id(user_id) is None:
        raise NotFoundError("User not found")
    washer = washers.lock_by_id(payload.washer_id)
    if washer is None:
        raise NotFoundError("Washer not found")
    if not washer.is_available:
        raise ConflictError("Washer is unavailable")

    now = datetime.now(UTC)
    if start < now or start > now + timedelta(days=settings.BOOKING_MAX_FUTURE_DAYS):
        raise BadRequestError(
            "Booking must start within the next "
            f"{settings.BOOKING_MAX_FUTURE_DAYS} days"
        )
    if bookings.count_future(user_id, now) >= settings.BOOKING_MAX_FUTURE_PER_USER:
        raise ConflictError(
            "You already have the maximum number of future bookings "
            f"({settings.BOOKING_MAX_FUTURE_PER_USER})"
        )
    if bookings.has_overlap(washer.id, start, end):
        raise ConflictError("Washer is already booked for this time")

    booking = bookings.create(user_id, washer.id, start, end)
    db.commit()
    return booking


def list_bookings(
    bookings: BookingRepository, washers: WasherRepository, params: BookingFilters,
) -> tuple[list[Booking], int]:
    filters: list[ColumnElement[bool]] = []
    if params.user_id is not None:
        filters.append(Booking.user_id == params.user_id)
    if params.washer_id is not None:
        filters.append(Booking.washer_id == params.washer_id)
    if params.dormitory_id is not None:
        filters.append(
            Booking.washer_id.in_(washers.ids_in_dormitories((params.dormitory_id,)))
        )
    if params.status is not None:
        filters.append(Booking.status == params.status)
    if params.date is not None:
        if params.washer_id is None:
            raise BadRequestError("washer_id is required when filtering by date")
        washer = washers.get_by_id(params.washer_id)
        if washer is None:
            raise NotFoundError("Washer not found")
        start, end = _local_day_bounds(params.date, _washer_time_zone(washer))
        filters.extend((Booking.start_time < end, Booking.end_time > start))
    if params.hours is not None:
        now = datetime.now(UTC)
        try:
            cutoff = now + timedelta(hours=params.hours)
        except OverflowError:
            cutoff = datetime.max.replace(tzinfo=UTC)
        filters.extend((
            Booking.status == BookingStatus.ACTIVE,
            Booking.end_time > now,
            Booking.start_time <= cutoff,
        ))
    return bookings.list_page(filters, offset=params.offset, limit=params.limit)


def get_washer_availability(
    bookings: BookingRepository,
    washers: WasherRepository,
    washer_id: int,
    requested_date: date,
) -> WasherAvailabilityDTO:
    washer = washers.get_by_id(washer_id)
    if washer is None:
        raise NotFoundError("Washer not found")

    timezone = _washer_time_zone(washer)
    day_start, next_day_start = _local_day_bounds(requested_date, timezone)
    settings = get_settings()
    now = datetime.now(UTC)
    earliest_start = _ceil_to_minute(max(day_start, now))
    horizon = now + timedelta(days=settings.BOOKING_MAX_FUTURE_DAYS)
    latest_start = min(
        horizon.replace(second=0, microsecond=0),
        _ceil_to_minute(next_day_start) - ONE_MINUTE,
    )
    result = WasherAvailabilityDTO(
        washer_id=washer.id,
        date=requested_date,
        timezone=timezone.key,
        min_duration_minutes=settings.BOOKING_MIN_DURATION_MINUTES,
        max_duration_minutes=settings.BOOKING_MAX_DURATION_MINUTES,
        latest_start=None,
        windows=[],
    )
    if not washer.is_available or earliest_start > latest_start:
        return result

    result.latest_start = latest_start
    min_duration = timedelta(minutes=settings.BOOKING_MIN_DURATION_MINUTES)
    # A booking can finish on the next local date or after the start-time horizon.
    search_end = latest_start + timedelta(minutes=settings.BOOKING_MAX_DURATION_MINUTES)
    cursor = earliest_start
    for busy_start, busy_end in bookings.list_active_intervals(washer.id, cursor, search_end):
        gap_end = _as_utc(busy_start).replace(second=0, microsecond=0)
        if gap_end - cursor >= min_duration:
            result.windows.append(AvailabilityWindowDTO(start_time=cursor, end_time=gap_end))
        cursor = max(cursor, _ceil_to_minute(_as_utc(busy_end)))
        if cursor > latest_start:
            break
    if cursor <= latest_start and search_end - cursor >= min_duration:
        result.windows.append(AvailabilityWindowDTO(start_time=cursor, end_time=search_end))
    return result


def get_booking(bookings: BookingRepository, booking_id: int) -> Booking:
    booking = bookings.get_by_id(booking_id)
    if booking is None:
        raise NotFoundError("Booking not found")
    return booking


def cancel_booking(
    db: Session, user: User, booking_id: int, *, bookings: BookingRepository,
) -> Booking:
    booking = bookings.lock_by_id(booking_id)
    if booking is None:
        raise NotFoundError("Booking not found")
    if booking.user_id != user.id and not can_manage_dormitory(
        user, booking.washer.floor.dormitory_id,
    ):
        raise ForbiddenError("You cannot cancel this booking")
    if booking.status == BookingStatus.CANCELLED:
        raise ConflictError("Booking is already cancelled")

    now = datetime.now(UTC)
    end = _as_utc(booking.end_time)
    if end <= now:
        raise ConflictError("A completed booking cannot be cancelled")
    booking.status = BookingStatus.CANCELLED
    booking.cancelled_at = now
    db.commit()
    return booking
