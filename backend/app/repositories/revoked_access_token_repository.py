from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models.revoked_access_token import RevokedAccessToken


class RevokedAccessTokenRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def contains(self, fingerprint: str) -> bool:
        return self.db.get(RevokedAccessToken, fingerprint) is not None

    def add(self, fingerprint: str, expires_at: int) -> None:
        try:
            with self.db.begin_nested():
                self.db.add(RevokedAccessToken(fingerprint=fingerprint, expires_at=expires_at))
                self.db.flush()
        except IntegrityError:
            # A concurrent logout may have recorded the same token already.
            if not self.contains(fingerprint):
                raise

    def remove_expired(self, now: int) -> None:
        self.db.execute(delete(RevokedAccessToken).where(RevokedAccessToken.expires_at <= now))
