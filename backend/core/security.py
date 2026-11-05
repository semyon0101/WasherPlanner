import hmac
from datetime import datetime, timedelta, timezone

import jwt
from jwt.exceptions import ExpiredSignatureError, PyJWTError

from backend.core.config import settings
from backend.core.exceptions import InternalServerError, UnauthorizedException


def verify_bot_secret(provided_secret: str) -> None:
    if not hmac.compare_digest(provided_secret, settings.BOT_SERVICE_SECRET):
        raise UnauthorizedException("Invalid bot service secret key")


def create_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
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
    except (PyJWTError, TypeError) as exc:
        raise InternalServerError("Failed to generate access token") from exc


def decode_access_token(token: str) -> int:
    try:
        payload = jwt.decode(
            jwt=token,
            key=settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
        user_id_raw = payload.get("sub")
        if user_id_raw is None:
            raise UnauthorizedException("Token missing subject identifier")
        return int(user_id_raw)
    except ExpiredSignatureError:
        raise UnauthorizedException("Token has expired")
    except (PyJWTError, TypeError, ValueError):
        raise UnauthorizedException("Invalid authentication credentials")
