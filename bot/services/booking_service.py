
from datetime import datetime, UTC

from services.api_client import api


class BookingService:

    @staticmethod
    def get_headers(access_token: str):
        return {
            "Authorization": f"Bearer {access_token}"
        }

    # Создание бронирования
    async def create_booking(
        self,
        washer_id: int,
        start_time: datetime,
        end_time: datetime,
        access_token: str
    ):
        if (
            start_time.utcoffset() is None
            or end_time.utcoffset() is None
        ):
            raise ValueError("Не указан часовой пояс")

        return await api.post(
            "/bookings",
            json={
                "washer_id": washer_id,
                "start_time": start_time.astimezone(UTC).isoformat(),
                "end_time": end_time.astimezone(UTC).isoformat()
            },
            headers=self.get_headers(access_token)
        )

    # Получение своих бронирований
    async def get_my_bookings(
        self,
        access_token: str,
        page: int = 1,
        page_size: int = 10
    ):
        return await api.get(
            "/bookings/me",
            params={
                "page": page,
                "page_size": page_size
            },
            headers=self.get_headers(access_token)
        )

    # Получение конкретного бронирования
    async def get_booking(
        self,
        booking_id: int,
        access_token: str
    ):
        return await api.get(
            f"/bookings/{booking_id}",
            headers=self.get_headers(access_token)
        )

    # Отмена бронирования
    async def cancel_booking(
        self,
        booking_id: int,
        access_token: str
    ):
        return await api.delete(
            f"/bookings/{booking_id}",
            headers=self.get_headers(access_token)
        )


booking_service = BookingService()
