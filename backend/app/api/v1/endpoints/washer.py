from datetime import date as CalendarDate
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from backend.app.api.dependencies import (
    BookingRepo,
    CurrentUser,
    DbSession,
    WasherRepo,
    verificate_current_user,
)
from backend.app.models.washer import Washer
from backend.app.schemas.booking import WasherAvailabilityDTO, WasherBookingDTO, WasherBookingFilters
from backend.app.schemas.pagination import PaginatedResponse
from backend.app.schemas.washer import WasherDTO, WasherSensorBindingDTO, WasherUpdate
from backend.app.services import booking_service, washer_service

router = APIRouter(prefix="/washers", dependencies=[Depends(verificate_current_user)])
WasherId = Annotated[int, Path(gt=0, le=2**31 - 1)]


@router.get("/{washer_id}", response_model=WasherDTO)
def read_washer(washer_id: WasherId, repo: WasherRepo) -> Washer:
    return washer_service.get_washer(repo, washer_id)


@router.get("/{washer_id}/sensor", response_model=WasherSensorBindingDTO)
def read_washer_sensor(washer_id: WasherId, repo: WasherRepo, actor: CurrentUser) -> Washer:
    return washer_service.get_managed_washer(repo, actor, washer_id)


@router.get("/{washer_id}/availability", response_model=WasherAvailabilityDTO)
def get_washer_availability(
    washer_id: WasherId,
    date: Annotated[CalendarDate, Query()],
    booking_repo: BookingRepo,
    washer_repo: WasherRepo,
) -> WasherAvailabilityDTO:
    return booking_service.get_washer_availability(booking_repo, washer_repo, washer_id, date)


@router.get("/{washer_id}/bookings", response_model=PaginatedResponse[WasherBookingDTO])
def list_washer_bookings(
    washer_id: WasherId,
    params: Annotated[WasherBookingFilters, Query()],
    booking_repo: BookingRepo,
    washer_repo: WasherRepo,
) -> PaginatedResponse[WasherBookingDTO]:
    return booking_service.list_washer_bookings(booking_repo, washer_repo, washer_id, params)


@router.patch("/{washer_id}", response_model=WasherDTO)
def update_washer(
    washer_id: WasherId, payload: WasherUpdate, db: DbSession, repo: WasherRepo, actor: CurrentUser
) -> Washer:
    return washer_service.update_washer(db, repo, actor, washer_id, payload)
