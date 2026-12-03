from datetime import UTC, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from backend.app.models.issue import IssueStatus, IssueTargetType
from backend.app.schemas.pagination import PaginationParams


class IssueCreateDTO(BaseModel):
    target_type: IssueTargetType
    target_id: Annotated[int, Field(gt=0, le=2**31 - 1, strict=True)]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]

    @field_validator("text")
    @classmethod
    def reject_null_characters(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Issue text cannot contain null characters")
        return value


class IssueStatusUpdateDTO(BaseModel):
    status: IssueStatus


class IssueListParams(PaginationParams):
    status: IssueStatus | None = None


class IssueDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    reporter_id: int
    target_type: IssueTargetType
    target_id: int
    text: str
    status: IssueStatus
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def as_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
