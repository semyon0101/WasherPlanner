from collections.abc import Sequence

from sqlalchemy import ColumnElement, Select, func, select, update
from sqlalchemy.orm import Session, joinedload, selectinload

from backend.app.models.floor import Floor
from backend.app.models.user import Admin, DormitoryAdmin, User


class UserRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    @staticmethod
    def ids_in_dormitories(dormitory_ids: tuple[int, ...]) -> Select:
        return (
            select(User.id)
            .join(Floor, Floor.id == User.floor_id)
            .where(Floor.dormitory_id.in_(dormitory_ids))
        )

    def get_by_id(self, user_id: int, with_roles: bool = False) -> User | None:
        stmt = select(User).where(User.id == user_id)
        if with_roles:
            stmt = stmt.options(
                joinedload(User.admin_profile),
                selectinload(User.dorm_admin_profiles),
            )
        return self.db.execute(stmt).scalar_one_or_none()

    def lock_by_id(self, user_id: int) -> User | None:
        stmt = (
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def lock_role_users(self, actor_id: int, target_id: int) -> set[int]:
        stmt = (
            select(User.id)
            .where(User.id.in_((actor_id, target_id)))
            .order_by(User.id)
            .with_for_update()
        )
        return set(self.db.scalars(stmt))

    def get_admin(self, user_id: int) -> Admin | None:
        return self.db.scalar(select(Admin).where(Admin.user_id == user_id))

    def get_dormitory_admin(self, user_id: int, dormitory_id: int) -> DormitoryAdmin | None:
        return self.db.scalar(
            select(DormitoryAdmin).where(
                DormitoryAdmin.user_id == user_id,
                DormitoryAdmin.dormitory_id == dormitory_id,
            )
        )

    def add_admin(self, user_id: int) -> None:
        self.db.add(Admin(user_id=user_id))

    def add_dormitory_admin(self, user_id: int, dormitory_id: int) -> None:
        self.db.add(DormitoryAdmin(user_id=user_id, dormitory_id=dormitory_id))

    def remove_role(self, profile: Admin | DormitoryAdmin) -> None:
        self.db.delete(profile)

    def list_page(
        self,
        filters: Sequence[ColumnElement[bool]],
        *,
        offset: int,
        limit: int,
    ) -> tuple[list[User], int]:
        users = select(User).where(*filters)
        total = self.db.scalar(select(func.count(User.id)).where(*filters)) or 0
        rows = self.db.scalars(
            users.options(joinedload(User.floor)).order_by(User.id).offset(offset).limit(limit)
        )
        return list(rows), total

    def get_by_telegram_id(self, telegram_id: int) -> User | None:
        stmt = select(User).where(User.telegram_id == telegram_id)
        return self.db.execute(stmt).scalar_one_or_none()

    def advance_token_version(self, user_id: int, expected_version: int) -> None:
        # A concurrent logout from the same generation must not revoke a newer login.
        statement = (
            update(User)
            .where(User.id == user_id, User.token_version == expected_version)
            .values(token_version=User.token_version + 1)
        )
        self.db.execute(statement)

    def create(self, telegram_id: int) -> User:
        user = User(telegram_id=telegram_id)
        self.db.add(user)
        self.db.flush()
        return user
