from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from backend.app.models.dormitory import Dormitory
from backend.app.models.floor import Floor


class DormitoryRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_all(self) -> Sequence[Dormitory]:
        return self.db.scalars(select(Dormitory).order_by(Dormitory.id)).all()

    def create(self, name: str, address: str, timezone: str) -> Dormitory:
        dormitory = Dormitory(name=name, address=address, timezone=timezone)
        self.db.add(dormitory)
        self.db.flush()
        return dormitory

    def get_by_id(self, dormitory_id: int, with_floors: bool = False) -> Dormitory | None:
        dormitory = self.db.get(Dormitory, dormitory_id)
        if dormitory is None or not with_floors:
            return dormitory

        floors = self.db.scalars(
            select(Floor)
            .where(Floor.dormitory_id == dormitory_id)
            .order_by(Floor.number, Floor.id)
        ).all()
        set_committed_value(dormitory, "floors", floors)
        return dormitory
