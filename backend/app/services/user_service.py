from sqlalchemy import ColumnElement
from sqlalchemy.orm import Session

from backend.app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from backend.app.models.user import DormitoryAdmin, User
from backend.app.repositories.dormitory_repository import DormitoryRepository
from backend.app.repositories.floor_repository import FloorRepository
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.user import UserFilters
from backend.app.services.access_service import (
    admin_dormitory_ids,
    can_manage_dormitory,
    is_admin,
    require_admin,
    require_dormitory_admin,
)


def change_floor(
    db: Session, floors: FloorRepository, user: User, floor_id: int | None,
) -> User:
    floor = None
    if floor_id is not None:
        floor = floors.get_by_id(floor_id)
        if floor is None:
            raise NotFoundError("Floor not found")
    user.floor = floor
    db.commit()
    return user


def can_read_telegram_id(reader: User, target: User) -> bool:
    if reader.id == target.id or is_admin(reader):
        return True
    if not reader.dorm_admin_profiles or target.floor_id is None:
        return False
    floor = target.floor
    return floor is not None and can_manage_dormitory(reader, floor.dormitory_id)


def list_users(
    users: UserRepository, reader: User, params: UserFilters,
) -> tuple[list[User], int]:
    dormitory_ids = admin_dormitory_ids(reader)
    global_access = is_admin(reader)
    if not global_access and not dormitory_ids:
        raise ForbiddenError("Administrator access is required")

    filters: list[ColumnElement[bool]] = []
    if params.dormitory_id is not None:
        require_dormitory_admin(reader, params.dormitory_id)
        filters.append(User.id.in_(users.ids_in_dormitories((params.dormitory_id,))))
    elif not global_access and (
        params.managed_dormitory_id is None or params.telegram_id is not None
    ):
        filters.append(User.id.in_(users.ids_in_dormitories(dormitory_ids)))

    if params.managed_dormitory_id is not None:
        require_dormitory_admin(reader, params.managed_dormitory_id)
        filters.append(User.dorm_admin_profiles.any(
            DormitoryAdmin.dormitory_id == params.managed_dormitory_id
        ))
    if params.telegram_id is not None:
        filters.append(User.telegram_id == params.telegram_id)
    if params.is_admin is not None:
        require_admin(reader)
        filters.append(User.admin_profile.has() if params.is_admin else ~User.admin_profile.has())

    return users.list_page(filters, offset=params.offset, limit=params.limit)


def get_user_with_roles(users: UserRepository, reader: User, user_id: int) -> User:
    require_admin(reader)
    user = users.get_by_id(user_id, with_roles=True)
    if user is None:
        raise NotFoundError("User not found")
    return user


def _lock_role_change(users: UserRepository, actor: User, target_id: int) -> None:
    require_admin(actor)
    # Lock both accounts in ID order and check the actor's current role after waiting.
    locked_ids = users.lock_role_users(actor.id, target_id)
    if users.get_admin(actor.id) is None:
        raise ForbiddenError("System administrator access is required")
    if target_id not in locked_ids:
        raise NotFoundError("User not found")


def update_admin_role(
    db: Session,
    users: UserRepository,
    actor: User,
    target_id: int,
    *,
    enabled: bool,
) -> None:
    _lock_role_change(users, actor, target_id)
    if not enabled and actor.id == target_id:
        raise ConflictError("Another system administrator must revoke your role")
    profile = users.get_admin(target_id)
    if enabled and profile is None:
        users.add_admin(target_id)
    elif not enabled and profile is not None:
        users.remove_role(profile)
    db.commit()


def update_dormitory_admin_role(
    db: Session,
    users: UserRepository,
    dormitories: DormitoryRepository,
    actor: User,
    target_id: int,
    dormitory_id: int,
    *,
    enabled: bool,
) -> None:
    _lock_role_change(users, actor, target_id)
    if dormitories.get_by_id(dormitory_id) is None:
        raise NotFoundError("Dormitory not found")
    profile = users.get_dormitory_admin(target_id, dormitory_id)
    if enabled and profile is None:
        users.add_dormitory_admin(target_id, dormitory_id)
    elif not enabled and profile is not None:
        users.remove_role(profile)
    db.commit()


def grant_admin_from_cli(db: Session, users: UserRepository, user_id: int) -> None:
    if users.lock_by_id(user_id) is None:
        raise NotFoundError("User not found")
    if users.get_admin(user_id) is None:
        users.add_admin(user_id)
    db.commit()
