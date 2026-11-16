from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from backend.modules.users.models import User


class UserRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_id(self, user_id: int, with_roles: bool = False) -> User | None:
        stmt = select(User).where(User.id == user_id)
        if with_roles:
            stmt = stmt.options(
                joinedload(User.admin_profile),
                selectinload(User.dorm_admin_profiles),
            )
        return self.db.execute(stmt).scalar_one_or_none()

    def get_by_telegram_id(self, telegram_id: int) -> User | None:
        stmt = select(User).where(User.telegram_id == telegram_id)
        return self.db.execute(stmt).scalar_one_or_none()

    def create(self, telegram_id: int) -> User:
        user = User(telegram_id=telegram_id)
        self.db.add(user)
        self.db.flush()
        return user
