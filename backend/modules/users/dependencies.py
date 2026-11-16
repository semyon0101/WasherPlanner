from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.core.database import get_db
from backend.core.exceptions import UnauthorizedException
from backend.core.security import decode_access_token
from backend.modules.users.models import User
from backend.modules.users.repository import UserRepository


def get_user_repo(db: Annotated[Session, Depends(get_db)]) -> UserRepository:
    return UserRepository(db)


bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    user_repo: Annotated[UserRepository, Depends(get_user_repo)],
    jwt: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> User:
    if jwt is None:
        raise UnauthorizedException("There is no jwt")
    user = user_repo.get_by_id(decode_access_token(jwt.credentials))
    if user is None:
        raise UnauthorizedException("There is no user with the id")

    return user
