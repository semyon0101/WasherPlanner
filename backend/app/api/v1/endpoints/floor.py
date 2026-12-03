from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from backend.app.api.dependencies import (
    CurrentUser,
    DbSession,
    FloorRepo,
    WasherRepo,
    verificate_current_user,
)
from backend.app.models.floor import Floor
from backend.app.models.washer import Washer
from backend.app.schemas.floor import FloorDTO, FloorDetailDTO, FloorWrite
from backend.app.schemas.washer import WasherCreate, WasherDTO
from backend.app.services import floor_service, washer_service

router = APIRouter(prefix="/floors", dependencies=[Depends(verificate_current_user)])
FloorId = Annotated[int, Path(gt=0, le=2**31 - 1)]


@router.get("/{floor_id}", response_model=FloorDetailDTO)
def read_floor(floor_id: FloorId, repo: FloorRepo) -> Floor:
    return floor_service.get_floor(repo, floor_id)


@router.patch("/{floor_id}", response_model=FloorDTO)
def update_floor(
    floor_id: FloorId, payload: FloorWrite, db: DbSession, repo: FloorRepo, actor: CurrentUser
) -> Floor:
    return floor_service.update_floor(db, repo, actor, floor_id, payload.number)


@router.post("/{floor_id}/washers", response_model=WasherDTO, status_code=status.HTTP_201_CREATED)
def create_washer(
    floor_id: FloorId,
    payload: WasherCreate,
    db: DbSession,
    washers: WasherRepo,
    floors: FloorRepo,
    actor: CurrentUser,
) -> Washer:
    return washer_service.create_washer(db, washers, floors, actor, floor_id, payload)
