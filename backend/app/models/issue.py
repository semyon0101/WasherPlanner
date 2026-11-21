from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


class Issue(Base):
    """Placeholder for the issue table."""

    __tablename__ = "issues"
    id: Mapped[int] = mapped_column(primary_key=True)
