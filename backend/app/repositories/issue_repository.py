from collections.abc import Sequence

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from backend.app.models.issue import Issue


class IssueRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, issue: Issue) -> Issue:
        self.db.add(issue)
        self.db.flush()
        return issue

    def list_page(
        self,
        *,
        filters: Sequence[ColumnElement[bool]],
        offset: int,
        limit: int,
    ) -> tuple[Sequence[Issue], int]:
        statement = (
            select(Issue)
            .where(*filters)
            .order_by(Issue.created_at.desc(), Issue.id.desc())
            .offset(offset)
            .limit(limit)
        )
        total = self.db.scalar(select(func.count()).select_from(Issue).where(*filters))
        return self.db.scalars(statement).all(), total or 0

    def exists_by_id(
        self, issue_id: int, *, filters: Sequence[ColumnElement[bool]]
    ) -> bool:
        statement = select(Issue.id).where(Issue.id == issue_id, *filters)
        return bool(self.db.scalar(select(statement.exists())))

    def get_by_id(
        self, issue_id: int, *, filters: Sequence[ColumnElement[bool]] = (),
    ) -> Issue | None:
        statement = select(Issue).where(Issue.id == issue_id, *filters)
        return self.db.scalar(statement)

    def lock_by_id(self, issue_id: int) -> Issue | None:
        statement = select(Issue).where(Issue.id == issue_id)
        return self.db.scalar(
            statement.with_for_update().execution_options(populate_existing=True)
        )
