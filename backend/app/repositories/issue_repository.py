from sqlalchemy.orm import Session


class IssueRepository:
    def __init__(self, db: Session) -> None:
        self.db = db
