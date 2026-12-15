
from datetime import date

from services.api_client import api


class LaundryService:

    @staticmethod
    def get_headers(access_token: str):
        return {
            "Authorization": f"Bearer {access_token}"
        }

    # Получение списка общежитий
    async def get_dormitories(self, access_token: str):
        return await api.get(
            "/dormitories",
            headers=self.get_headers(access_token)
        )

    # Получение информации об общежитии
    async def get_dormitory(
        self, dormitory_id: int, access_token: str
    ):
        return await api.get(
            f"/dormitories/{dormitory_id}",
            headers=self.get_headers(access_token)
        )

    # Получение информации об этаже
    async def get_floor(
        self, floor_id: int, access_token: str
    ):
        return await api.get(
            f"/floors/{floor_id}",
            headers=self.get_headers(access_token)
        )

    # Получение информации о стиральной машине
    async def get_washer(
        self, washer_id: int, access_token: str
    ):
        return await api.get(
            f"/washers/{washer_id}",
            headers=self.get_headers(access_token)
        )

    # Получение доступности машины на дату
    async def get_availability(
        self,
        washer_id: int,
        selected_date: date,
        access_token: str
    ):
        return await api.get(
            f"/washers/{washer_id}/availability",
            params={"date": selected_date.isoformat()},
            headers=self.get_headers(access_token)
        )


laundry_service = LaundryService()
