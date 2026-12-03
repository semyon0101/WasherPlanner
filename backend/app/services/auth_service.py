from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.exceptions import ConflictError, JWTCreateError, NotFoundError
from backend.app.core.security import create_access_token
from backend.app.repositories.user_repository import UserRepository
from backend.app.schemas.auth import TokenDTO


def login_with_telegram(users: UserRepository, telegram_id: int) -> TokenDTO:
    user = users.get_by_telegram_id(telegram_id)
    if user is None:
        raise NotFoundError("User not found")
    return TokenDTO(access_token=create_access_token(user.id), user_id=user.id)


def register_with_telegram(db: Session, users: UserRepository, telegram_id: int) -> TokenDTO:
    if users.get_by_telegram_id(telegram_id) is not None:
        raise ConflictError("User already exists")
    try:
        user = users.create(telegram_id)
        token = TokenDTO(access_token=create_access_token(user.id), user_id=user.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("User already exists") from None
    except JWTCreateError:
        db.rollback()
        raise
    return token
