from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


class Washer(Base):
    """Placeholder for the washer table."""

    __tablename__ = "washers"
    id: Mapped[int] = mapped_column(primary_key=True)
