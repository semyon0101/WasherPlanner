from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from backend.app.api.dependencies import (
    CurrentUser,
    DbSession,
    DormitoryRepo,
    FloorRepo,
    verificate_current_user,
)
from backend.app.models.dormitory import Dormitory
from backend.app.models.floor import Floor
from backend.app.schemas.dormitory import (
    DormitoryCreate,
    DormitoryDetailDTO,
    DormitoryDTO,
    DormitoryUpdate,
)
from backend.app.schemas.floor import FloorDTO, FloorWrite
from backend.app.services import dormitory_service, floor_service

router = APIRouter(
    prefix="/dormitories", dependencies=[Depends(verificate_current_user)]
)
DormitoryId = Annotated[int, Path(gt=0, le=2**31 - 1)]


@router.get("", response_model=list[DormitoryDTO])
def list_dormitories(repo: DormitoryRepo) -> Sequence[Dormitory]:
    return dormitory_service.list_dormitories(repo)


@router.post("", response_model=DormitoryDTO, status_code=status.HTTP_201_CREATED)
def create_dormitory(
    payload: DormitoryCreate, db: DbSession, repo: DormitoryRepo, actor: CurrentUser
) -> Dormitory:
    return dormitory_service.create_dormitory(db, repo, actor, payload)


@router.get("/{dormitory_id}", response_model=DormitoryDetailDTO)
def read_dormitory(dormitory_id: DormitoryId, repo: DormitoryRepo) -> Dormitory:
    return dormitory_service.get_dormitory(repo, dormitory_id)


@router.patch("/{dormitory_id}", response_model=DormitoryDTO)
def update_dormitory(
    dormitory_id: DormitoryId,
    payload: DormitoryUpdate,
    db: DbSession,
    repo: DormitoryRepo,
    actor: CurrentUser,
) -> Dormitory:
    return dormitory_service.update_dormitory(db, repo, actor, dormitory_id, payload)


@router.post("/{dormitory_id}/floors", response_model=FloorDTO, status_code=status.HTTP_201_CREATED)
def create_floor(
    dormitory_id: DormitoryId,
    payload: FloorWrite,
    db: DbSession,
    floors: FloorRepo,
    dormitories: DormitoryRepo,
    actor: CurrentUser,
) -> Floor:
    return floor_service.create_floor(db, floors, dormitories, actor, dormitory_id, payload.number)
