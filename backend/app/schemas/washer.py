from datetime import UTC, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, with_config
from typing_extensions import TypedDict


WasherName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255, pattern=r"^[^\x00]*$")
]
WasherDescription = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=4000, pattern=r"^[^\x00]*$")
]


class WasherCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: WasherName
    description: WasherDescription | None = None
    is_available: bool = True


@with_config(ConfigDict(extra="forbid"))
class WasherUpdate(TypedDict, total=False):
    name: WasherName
    description: WasherDescription | None
    is_available: bool


class WasherDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    floor_id: int
    is_available: bool
    is_running: bool
    running_updated_at: datetime | None

    @field_validator("running_updated_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
