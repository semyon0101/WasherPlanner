from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from backend.app.models.floor import Floor
from backend.app.models.washer import Washer


class WasherRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(
        self, floor_id: int, name: str, description: str | None, is_available: bool
    ) -> Washer:
        washer = Washer(
            floor_id=floor_id,
            name=name,
            description=description,
            is_available=is_available,
        )
        self.db.add(washer)
        self.db.flush()
        return washer

    @staticmethod
    def ids_in_dormitories(dormitory_ids: tuple[int, ...]) -> Select:
        return (
            select(Washer.id)
            .join(Floor, Floor.id == Washer.floor_id)
            .where(Floor.dormitory_id.in_(dormitory_ids))
        )

    def get_by_id(self, washer_id: int) -> Washer | None:
        stmt = select(Washer).where(Washer.id == washer_id)
        return self.db.scalars(stmt).one_or_none()

    def lock_by_id(self, washer_id: int) -> Washer | None:
        stmt = (
            select(Washer)
            .where(Washer.id == washer_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self.db.scalars(stmt).one_or_none()

    def lock_by_device_id(self, device_id: str) -> Washer | None:
        stmt = (
            select(Washer)
            .where(Washer.device_id == device_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self.db.scalars(stmt).one_or_none()
