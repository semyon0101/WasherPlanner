from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class UserDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    floor_id: int | None


class UserSecureDTO(UserDTO):
    telegram_id: int


class UserFloorUpdateDTO(BaseModel):
    floor_id: Annotated[int, Field(gt=0, strict=True)]
