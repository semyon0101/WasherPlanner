from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from backend.app.models.floor import Floor
from backend.app.models.washer import Washer


class FloorRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, dormitory_id: int, number: int) -> Floor:
        floor = Floor(dormitory_id=dormitory_id, number=number)
        self.db.add(floor)
        self.db.flush()
        return floor

    def get_by_id(self, floor_id: int, with_washers: bool = False) -> Floor | None:
        floor = self.db.get(Floor, floor_id)
        if floor is None or not with_washers:
            return floor

        washers = self.db.scalars(
            select(Washer)
            .where(Washer.floor_id == floor_id)
            .order_by(Washer.id)
        ).all()
        set_committed_value(floor, "washers", washers)
        return floor
