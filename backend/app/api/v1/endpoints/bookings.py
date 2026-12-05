from typing import Annotated

from fastapi import APIRouter, Path, Query, status

from backend.app.api.dependencies import (
    BookingRepo,
    CurrentUser,
    DbSession,
    UserRepo,
    WasherRepo,
)
from backend.app.models.booking import Booking
from backend.app.models.user import User
from backend.app.schemas.booking import (
    BookingCreateDTO,
    BookingDTO,
    BookingFilters,
    MyBookingFilters,
)
from backend.app.schemas.pagination import PaginatedResponse
from backend.app.services import booking_service

router = APIRouter(prefix="/bookings", tags=["bookings"])
BookingId = Annotated[int, Path(gt=0, le=2**31 - 1)]


@router.get("", response_model=PaginatedResponse[BookingDTO])
def list_bookings(
    bookings: BookingRepo,
    washers: WasherRepo,
    user: CurrentUser,
    params: Annotated[BookingFilters, Query()],
) -> PaginatedResponse[BookingDTO]:
    return _booking_page(bookings, washers, user, params)


@router.get("/me", response_model=PaginatedResponse[BookingDTO])
def list_my_bookings(
    bookings: BookingRepo,
    washers: WasherRepo,
    user: CurrentUser,
    params: Annotated[MyBookingFilters, Query()],
) -> PaginatedResponse[BookingDTO]:
    filters = BookingFilters(**params.model_dump(), user_id=user.id)
    return _booking_page(bookings, washers, user, filters)


def _booking_page(
    bookings: BookingRepo, washers: WasherRepo, user: User, params: BookingFilters
) -> PaginatedResponse[BookingDTO]:
    rows, total = booking_service.list_bookings(bookings, washers, user, params)
    return PaginatedResponse[BookingDTO](
        items=[BookingDTO.model_validate(booking) for booking in rows],
        total=total,
        params=params,
    )


@router.post(
    "",
    response_model=BookingDTO,
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {
            "description": "Time conflict, booking limit reached or washer unavailable"
        }
    },
)
def create_booking(
    db: DbSession,
    user: CurrentUser,
    payload: BookingCreateDTO,
    bookings: BookingRepo,
    users: UserRepo,
    washers: WasherRepo,
) -> Booking:
    return booking_service.create_booking(
        db, user.id, payload, bookings=bookings, users=users, washers=washers
    )


@router.get("/{booking_id}", response_model=BookingDTO)
def get_booking(
    bookings: BookingRepo, user: CurrentUser, booking_id: BookingId
) -> Booking:
    return booking_service.get_booking(bookings, user, booking_id)


@router.delete("/{booking_id}", response_model=BookingDTO)
def cancel_booking(
    db: DbSession,
    user: CurrentUser,
    booking_id: BookingId,
    bookings: BookingRepo,
) -> Booking:
    return booking_service.cancel_booking(db, user, booking_id, bookings=bookings)
