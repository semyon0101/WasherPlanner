from datetime import datetime

from pydantic import BaseModel

from backend.modules.bookings.schemas import BookingDTO
from backend.modules.infrastructure.schemas import FloorDTO


class AdminDTO(BaseModel):
    id: int
    user_id: int
    created_at: datetime


class DormitoryAdminDTO(BaseModel):
    id: int
    user_id: int
    dormitory_id: int
    created_at: datetime


class UserDTO(BaseModel):
    id: int
    created_at: datetime
    floor: FloorDTO | None
    admin_profile: AdminDTO | None
    dormitory_profiles: list[DormitoryAdminDTO]
    bookings: list[BookingDTO]


class UserSecureDTO(UserDTO):
    telegram_id: int
