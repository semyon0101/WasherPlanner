from sqlalchemy.orm import Session


class BookingRepository:
    def __init__(self, db: Session) -> None:
        self.db = db
