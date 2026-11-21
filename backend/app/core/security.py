import hmac
from datetime import UTC, datetime, timedelta

import jwt
from jwt.exceptions import ExpiredSignatureError, PyJWTError

from backend.app.core.config import get_settings
from backend.app.core.exceptions import (
    JWTCreateError,
    JWTExpiredError,
    JWTInvalidError,
    TelegramTokenError,
)


def verify_bot_secret(provided_secret: str) -> None:
    secret = get_settings().BOT_SERVICE_SECRET
    if not hmac.compare_digest(provided_secret.encode(), secret.encode()):
        raise TelegramTokenError("Invalid bot service secret")


def create_access_token(user_id: int) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    payload = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    try:
        return jwt.encode(
            payload=payload,
            key=settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
        )
    except PyJWTError as exc:
        raise JWTCreateError("Jwt can't be created") from exc


def decode_access_token(token: str) -> int:
    settings = get_settings()
    try:
        payload = jwt.decode(
            jwt=token,
            key=settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
        user_id = int(payload["sub"])
    except ExpiredSignatureError as exc:
        raise JWTExpiredError("Token has expired") from exc
    except (PyJWTError, TypeError, ValueError) as exc:
        raise JWTInvalidError("Invalid authentication credentials") from exc
    return user_id
