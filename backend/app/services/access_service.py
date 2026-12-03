from backend.app.core.exceptions import ForbiddenError
from backend.app.models.user import User


def is_admin(user: User) -> bool:
    return user.admin_profile is not None


def admin_dormitory_ids(user: User) -> tuple[int, ...]:
    return tuple(sorted(profile.dormitory_id for profile in user.dorm_admin_profiles))


def can_manage_dormitory(user: User, dormitory_id: int) -> bool:
    return is_admin(user) or dormitory_id in admin_dormitory_ids(user)


def require_admin(user: User) -> None:
    if not is_admin(user):
        raise ForbiddenError("System administrator access is required")


def require_dormitory_admin(user: User, dormitory_id: int) -> None:
    if not can_manage_dormitory(user, dormitory_id):
        raise ForbiddenError("You cannot manage this dormitory")
