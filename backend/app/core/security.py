import hmac
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import jwt
from jwt.exceptions import ExpiredSignatureError, PyJWTError

from backend.app.core.config import get_settings
from backend.app.core.exceptions import (
    JWTCreateError,
    JWTExpiredError,
    JWTInvalidError,
    TelegramTokenError,
)


@dataclass(frozen=True, slots=True)
class AccessToken:
    user_id: int
    version: int
    expires_at: int
    fingerprint: str


def verify_bot_secret(provided_secret: str) -> None:
    secret = get_settings().BOT_SERVICE_SECRET
    if not hmac.compare_digest(provided_secret.encode(), secret.encode()):
        raise TelegramTokenError("Invalid bot service secret")


def is_valid_esp_api_key(provided_key: str | None) -> bool:
    expected_key = get_settings().ESP_API_KEY.get_secret_value()
    return bool(expected_key.strip()) and provided_key is not None and hmac.compare_digest(
        provided_key.encode(), expected_key.encode()
    )


def create_access_token(user_id: int, token_version: int) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    payload = {
        "sub": str(user_id),
        "jti": uuid4().hex,
        "token_version": token_version,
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


def decode_access_token(token: str) -> AccessToken:
    settings = get_settings()
    try:
        payload = jwt.decode(
            jwt=token,
            key=settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
        user_id = int(payload["sub"])
        # Tokens issued before versioning belong to the initial generation.
        token_version = payload.get("token_version", 0)
        if type(token_version) is not int or token_version < 0:
            raise JWTInvalidError("Invalid token version")
        expires_at = int(payload["exp"])
        if not 0 < expires_at <= 2**63 - 1:
            raise JWTInvalidError("Invalid token expiration")
    except ExpiredSignatureError as exc:
        raise JWTExpiredError("Token has expired") from exc
    except (PyJWTError, TypeError, ValueError, OverflowError) as exc:
        raise JWTInvalidError("Invalid authentication credentials") from exc

    # Identify the signed content independently of how the signature was encoded.
    signed_content = token.rsplit(".", 1)[0].encode("ascii")
    return AccessToken(user_id, token_version, expires_at, sha256(signed_content).hexdigest())
