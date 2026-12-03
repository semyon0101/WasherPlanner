from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from backend.app.api.dependencies import (
    CurrentUser,
    DbSession,
    DormitoryRepo,
    FloorRepo,
    UserRepo,
    get_user_by_id,
)
from backend.app.models.user import User
from backend.app.schemas.pagination import PaginatedResponse
from backend.app.schemas.user import (
    UserDTO,
    UserFilters,
    UserFloorUpdateDTO,
    UserProfileDTO,
    UserRolesDTO,
    UserSecureDTO,
)
from backend.app.services import user_service
from backend.app.services.access_service import admin_dormitory_ids, is_admin

router = APIRouter(prefix="/users", tags=["users"])
UserId = Annotated[int, Path(gt=0, le=2**31 - 1)]
DormitoryId = Annotated[int, Path(gt=0, le=2**31 - 1)]


def _visible_profile(reader: User, target: User) -> UserSecureDTO | UserDTO:
    if user_service.can_read_telegram_id(reader, target):
        return UserSecureDTO.model_validate(target)
    return UserDTO.model_validate(target)


def _own_profile(user: User) -> UserProfileDTO:
    return UserProfileDTO(
        id=user.id,
        created_at=user.created_at,
        floor_id=user.floor_id,
        telegram_id=user.telegram_id,
        is_admin=is_admin(user),
        admin_dormitory_ids=admin_dormitory_ids(user),
    )


@router.get("", response_model=PaginatedResponse[UserSecureDTO | UserDTO])
def list_users(
    reader: CurrentUser,
    users: UserRepo,
    params: Annotated[UserFilters, Query()],
) -> PaginatedResponse[UserSecureDTO | UserDTO]:
    rows, total = user_service.list_users(users, reader, params)
    return PaginatedResponse[UserSecureDTO | UserDTO](
        items=[_visible_profile(reader, user) for user in rows],
        total=total,
        params=params,
    )


@router.get("/me", response_model=UserProfileDTO)
def users_me(user: CurrentUser) -> UserProfileDTO:
    return _own_profile(user)


@router.patch("/me/floor", response_model=UserProfileDTO)
def users_change_floor(
    user: CurrentUser,
    payload: UserFloorUpdateDTO,
    db: DbSession,
    floors: FloorRepo,
) -> UserProfileDTO:
    return _own_profile(user_service.change_floor(db, floors, user, payload.floor_id))


@router.get("/{user_id}", response_model=UserSecureDTO | UserDTO)
def read_user(
    reader: CurrentUser,
    user: Annotated[User, Depends(get_user_by_id)],
) -> UserSecureDTO | UserDTO:
    return _visible_profile(reader, user)


@router.get("/{user_id}/roles", response_model=UserRolesDTO)
def read_user_roles(user_id: UserId, reader: CurrentUser, users: UserRepo) -> UserRolesDTO:
    user = user_service.get_user_with_roles(users, reader, user_id)
    return UserRolesDTO(is_admin=is_admin(user), admin_dormitory_ids=admin_dormitory_ids(user))


@router.put("/{user_id}/admin", status_code=status.HTTP_204_NO_CONTENT)
def grant_admin(user_id: UserId, actor: CurrentUser, users: UserRepo, db: DbSession) -> None:
    user_service.update_admin_role(db, users, actor, user_id, enabled=True)


@router.delete("/{user_id}/admin", status_code=status.HTTP_204_NO_CONTENT)
def revoke_admin(user_id: UserId, actor: CurrentUser, users: UserRepo, db: DbSession) -> None:
    user_service.update_admin_role(db, users, actor, user_id, enabled=False)


@router.put("/{user_id}/dormitory-admin/{dormitory_id}", status_code=status.HTTP_204_NO_CONTENT)
def grant_dormitory_admin(
    user_id: UserId,
    dormitory_id: DormitoryId,
    actor: CurrentUser,
    users: UserRepo,
    dormitories: DormitoryRepo,
    db: DbSession,
) -> None:
    user_service.update_dormitory_admin_role(
        db, users, dormitories, actor, user_id, dormitory_id, enabled=True,
    )


@router.delete("/{user_id}/dormitory-admin/{dormitory_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_dormitory_admin(
    user_id: UserId,
    dormitory_id: DormitoryId,
    actor: CurrentUser,
    users: UserRepo,
    dormitories: DormitoryRepo,
    db: DbSession,
) -> None:
    user_service.update_dormitory_admin_role(
        db, users, dormitories, actor, user_id, dormitory_id, enabled=False,
    )
