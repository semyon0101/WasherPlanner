from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.security import APIKeyHeader

from backend.app.api.dependencies import DbSession, UserRepo
from backend.app.api.exceptions import InternalServerError, UnauthorizedException
from backend.app.core.exceptions import JWTCreateError, TelegramTokenError
from backend.app.core.security import verify_bot_secret
from backend.app.schemas.auth import TelegramLoginDTO, TokenDTO
from backend.app.services.auth_service import (
    login_with_telegram,
    register_with_telegram,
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


@router.post("/telegram/register", dependencies=[Depends(authenticate_bot)])
def telegram_register(
    payload: TelegramLoginDTO, db: DbSession, users: UserRepo
) -> TokenDTO:
    try:
        return register_with_telegram(db, users, payload.telegram_id)
    except JWTCreateError as exc:
        raise InternalServerError("Could not issue access token") from exc
