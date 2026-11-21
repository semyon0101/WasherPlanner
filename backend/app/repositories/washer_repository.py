from sqlalchemy.orm import Session


class WasherRepository:
    def __init__(self, db: Session) -> None:
        self.db = db
