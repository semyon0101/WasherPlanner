from typing import Annotated

from fastapi import Depends, Path
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.app.api.exceptions import (
    NotFoundException,
    UnauthorizedException,
)
from backend.app.core.exceptions import JWTExpiredError, JWTInvalidError
from backend.app.core.security import decode_access_token
from backend.app.db.session import get_db
from backend.app.models.user import User
from backend.app.repositories.user_repository import UserRepository


def get_user_repo(db: Annotated[Session, Depends(get_db)]) -> UserRepository:
    return UserRepository(db)


bearer_scheme = HTTPBearer(auto_error=False)


def verificate_current_user(
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
    jwt: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> User:

    if jwt is None:
        raise UnauthorizedException("Missing bearer token")

    try:
        user_id = decode_access_token(jwt.credentials)
    except JWTExpiredError as exc:
        raise UnauthorizedException("Token has expired") from exc
    except JWTInvalidError as exc:
        raise UnauthorizedException("Invalid token") from exc

    user = user_repo.get_by_id(user_id)

    if user is None:
        raise NotFoundException("User not found")

    return user


def get_user_by_id(
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
    user_id: Annotated[int, Path()],
) -> User:
    user = user_repo.get_by_id(user_id)

    if user is None:
        raise NotFoundException("User not found")

    return user
