from sqlalchemy.orm import Session


class FloorRepository:
    def __init__(self, db: Session) -> None:
        self.db = db
