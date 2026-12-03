from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.washer import WasherDTO


class FloorWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: Annotated[int, Field(ge=-(2**31), le=2**31 - 1, strict=True)]


class FloorDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    dormitory_id: int
    number: int


class FloorDetailDTO(FloorDTO):
    washers: list[WasherDTO]
