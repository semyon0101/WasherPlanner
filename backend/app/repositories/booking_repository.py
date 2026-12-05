from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.orm import Session

from backend.app.models.booking import Booking, BookingStatus


class BookingRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    @staticmethod
    def matching_ids(*filters: ColumnElement[bool]) -> Select:
        return select(Booking.id).where(*filters)

    def get_by_id(
        self, booking_id: int, *, filters: Sequence[ColumnElement[bool]] = (),
    ) -> Booking | None:
        stmt = select(Booking).where(Booking.id == booking_id, *filters)
        return self.db.scalar(stmt)

    def lock_by_id(
        self, booking_id: int, *, filters: Sequence[ColumnElement[bool]] = (),
    ) -> Booking | None:
        stmt = (
            select(Booking)
            .where(Booking.id == booking_id, *filters)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self.db.scalar(stmt)

    def create(
        self, user_id: int, washer_id: int, start_time: datetime, end_time: datetime,
    ) -> Booking:
        booking = Booking(
            user_id=user_id, washer_id=washer_id, start_time=start_time, end_time=end_time,
        )
        self.db.add(booking)
        self.db.flush()
        return booking

    def has_overlap(self, washer_id: int, start_time: datetime, end_time: datetime) -> bool:
        statement = select(Booking.id).where(
            *self._active_overlap_filters(washer_id, start_time, end_time)
        )
        return bool(self.db.scalar(select(statement.exists())))

    def list_active_intervals(
        self, washer_id: int, start_time: datetime, end_time: datetime,
    ) -> list[tuple[datetime, datetime]]:
        statement = (
            select(Booking.start_time, Booking.end_time)
            .where(*self._active_overlap_filters(washer_id, start_time, end_time))
            .order_by(Booking.start_time)
        )
        return [(start, end) for start, end in self.db.execute(statement)]

    @staticmethod
    def _active_overlap_filters(
        washer_id: int, start_time: datetime, end_time: datetime,
    ) -> tuple[ColumnElement[bool], ...]:
        return (
            Booking.washer_id == washer_id,
            Booking.status == BookingStatus.ACTIVE,
            Booking.start_time < end_time,
            Booking.end_time > start_time,
        )

    def count_future(self, user_id: int, now: datetime) -> int:
        stmt = select(func.count()).select_from(Booking).where(
            Booking.user_id == user_id,
            Booking.status == BookingStatus.ACTIVE,
            Booking.start_time > now,
        )
        return self.db.scalar(stmt) or 0

    def list_page(
        self, filters: list[ColumnElement[bool]], *, offset: int, limit: int,
    ) -> tuple[list[Booking], int]:
        total = self.db.scalar(select(func.count()).select_from(Booking).where(*filters)) or 0
        stmt = (
            select(Booking)
            .where(*filters)
            .order_by(Booking.start_time, Booking.id)
            .offset(offset)
            .limit(limit)
        )
        return list(self.db.scalars(stmt)), total
