from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.pagination import PaginationParams


class UserDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    floor_id: int | None


class UserSecureDTO(UserDTO):
    telegram_id: int


class UserRolesDTO(BaseModel):
    is_admin: bool
    admin_dormitory_ids: tuple[int, ...]


class UserProfileDTO(UserSecureDTO, UserRolesDTO):
    pass


class UserFloorUpdateDTO(BaseModel):
    floor_id: Annotated[int, Field(gt=0, le=2**31 - 1, strict=True)] | None


class UserFilters(PaginationParams):
    dormitory_id: int | None = Field(default=None, gt=0, le=2**31 - 1)
    managed_dormitory_id: int | None = Field(default=None, gt=0, le=2**31 - 1)
    telegram_id: int | None = Field(default=None, gt=0, le=2**63 - 1)
    is_admin: bool | None = None
