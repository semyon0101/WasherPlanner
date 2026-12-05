from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.security import APIKeyHeader

from backend.app.api.dependencies import (
    CurrentAccessToken,
    CurrentUser,
    DbSession,
    RevokedAccessTokenRepo,
    UserRepo,
    verificate_current_user,
)
from backend.app.api.exceptions import InternalServerError, UnauthorizedException
from backend.app.core.exceptions import JWTCreateError, TelegramTokenError
from backend.app.core.security import verify_bot_secret
from backend.app.schemas.auth import TelegramLoginDTO, TokenDTO
from backend.app.services.auth_service import (
    login_with_telegram,
    register_with_telegram,
    revoke_access_token,
    revoke_all_access_tokens,
)

router = APIRouter(prefix="/auth")
bot_secret_header = APIKeyHeader(name="X-Bot-Api-Secret", auto_error=False)


def authenticate_bot(
    provided_secret: Annotated[str | None, Depends(bot_secret_header)],
) -> None:
    if provided_secret is None:
        raise UnauthorizedException("Missing bot service secret")
    try:
        verify_bot_secret(provided_secret)
    except TelegramTokenError as exc:
        raise UnauthorizedException("Invalid bot service secret") from exc


@router.post("/telegram/login", dependencies=[Depends(authenticate_bot)])
def telegram_login(payload: TelegramLoginDTO, users: UserRepo) -> TokenDTO:
    try:
        return login_with_telegram(users, payload.telegram_id)
    except JWTCreateError as exc:
        raise InternalServerError("Could not issue access token") from exc


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_all(db: DbSession, users: UserRepo, user: CurrentUser) -> None:
    revoke_all_access_tokens(db, users, user)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verificate_current_user)],
)
def logout(db: DbSession, revoked_tokens: RevokedAccessTokenRepo, token: CurrentAccessToken) -> None:
    revoke_access_token(db, revoked_tokens, token)


@router.post("/telegram/register", dependencies=[Depends(authenticate_bot)])
def telegram_register(
    payload: TelegramLoginDTO, db: DbSession, users: UserRepo
) -> TokenDTO:
    try:
        return register_with_telegram(db, users, payload.telegram_id)
    except JWTCreateError as exc:
        raise InternalServerError("Could not issue access token") from exc
