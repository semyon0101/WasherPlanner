
from services.api_client import api


class UserService:

    @staticmethod
    def get_headers(access_token: str):
        return {
            "Authorization": f"Bearer {access_token}"
        }

    # Получение профиля пользователя
    async def get_profile(self, access_token: str):
        return await api.get(
            "/users/me",
            headers=self.get_headers(access_token)
        )

    # Выбор или изменение этажа проживания
    async def change_floor(
        self,
        floor_id: int,
        access_token: str
    ):
        return await api.patch(
            "/users/me/floor",
            json={"floor_id": floor_id},
            headers=self.get_headers(access_token)
        )


user_service = UserService()
