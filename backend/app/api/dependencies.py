from typing import Annotated

from fastapi import Depends, Path
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.app.api.exceptions import (
    NotFoundException,
    UnauthorizedException,
)
from backend.app.core.exceptions import JWTExpiredError, JWTInvalidError
from backend.app.core.security import AccessToken, decode_access_token
from backend.app.db.session import get_db
from backend.app.models.user import User
from backend.app.repositories.booking_repository import BookingRepository
from backend.app.repositories.dormitory_repository import DormitoryRepository
from backend.app.repositories.floor_repository import FloorRepository
from backend.app.repositories.issue_repository import IssueRepository
from backend.app.repositories.revoked_access_token_repository import RevokedAccessTokenRepository
from backend.app.repositories.user_repository import UserRepository
from backend.app.repositories.washer_repository import WasherRepository

DbSession = Annotated[Session, Depends(get_db)]


def get_user_repo(db: DbSession) -> UserRepository:
    return UserRepository(db)


def get_booking_repo(db: DbSession) -> BookingRepository:
    return BookingRepository(db)


def get_dormitory_repo(db: DbSession) -> DormitoryRepository:
    return DormitoryRepository(db)


def get_floor_repo(db: DbSession) -> FloorRepository:
    return FloorRepository(db)


def get_issue_repo(db: DbSession) -> IssueRepository:
    return IssueRepository(db)


def get_washer_repo(db: DbSession) -> WasherRepository:
    return WasherRepository(db)


def get_revoked_access_token_repo(db: DbSession) -> RevokedAccessTokenRepository:
    return RevokedAccessTokenRepository(db)


UserRepo = Annotated[UserRepository, Depends(get_user_repo)]
BookingRepo = Annotated[BookingRepository, Depends(get_booking_repo)]
DormitoryRepo = Annotated[DormitoryRepository, Depends(get_dormitory_repo)]
FloorRepo = Annotated[FloorRepository, Depends(get_floor_repo)]
IssueRepo = Annotated[IssueRepository, Depends(get_issue_repo)]
WasherRepo = Annotated[WasherRepository, Depends(get_washer_repo)]
RevokedAccessTokenRepo = Annotated[
    RevokedAccessTokenRepository, Depends(get_revoked_access_token_repo)
]


bearer_scheme = HTTPBearer(auto_error=False)


def get_current_access_token(
    jwt: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> AccessToken:
    if jwt is None:
        raise UnauthorizedException("Missing bearer token")

    try:
        token = decode_access_token(jwt.credentials)
    except JWTExpiredError as exc:
        raise UnauthorizedException("Token has expired") from exc
    except JWTInvalidError as exc:
        raise UnauthorizedException("Invalid token") from exc

    if not 0 < token.user_id <= 2**31 - 1:
        raise UnauthorizedException("Invalid token")
    return token


CurrentAccessToken = Annotated[AccessToken, Depends(get_current_access_token)]


def verificate_current_user(
    user_repo: UserRepo, revoked_tokens: RevokedAccessTokenRepo, token: CurrentAccessToken,
) -> User:
    user = user_repo.get_by_id(token.user_id, with_roles=True)
    if user is None:
        raise NotFoundException("User not found")
    if user.token_version != token.version or revoked_tokens.contains(token.fingerprint):
        raise UnauthorizedException("Token has been revoked")

    return user


CurrentUser = Annotated[User, Depends(verificate_current_user)]


def get_user_by_id(
    user_repo: UserRepo,
    user_id: Annotated[int, Path(gt=0, le=2**31 - 1)],
) -> User:
    user = user_repo.get_by_id(user_id)

    if user is None:
        raise NotFoundException("User not found")

    return user
