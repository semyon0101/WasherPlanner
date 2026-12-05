from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, with_config
from typing_extensions import TypedDict

from backend.app.schemas.floor import FloorDTO


def validate_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Invalid IANA timezone") from exc
    return value


DormitoryName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255, pattern=r"^[^\x00]*$")
]
DormitoryAddress = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000, pattern=r"^[^\x00]*$")
]
DormitoryTimezone = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=128),
    AfterValidator(validate_timezone),
]


class DormitoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: DormitoryName
    address: DormitoryAddress
    timezone: DormitoryTimezone


@with_config(ConfigDict(extra="forbid"))
class DormitoryUpdate(TypedDict, total=False):
    name: DormitoryName
    address: DormitoryAddress
    timezone: DormitoryTimezone


class DormitoryDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    address: str
    timezone: str


class DormitoryDetailDTO(DormitoryDTO):
    floors: list[FloorDTO]
