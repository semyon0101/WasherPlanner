
from config import BOT_API_SECRET
from services.api_client import api, APIError


class AuthService:

    def get_headers(self):
        if not BOT_API_SECRET:
            raise APIError("Не настроен BOT_API_SECRET")

        return {
            "X-Bot-Api-Secret": BOT_API_SECRET
        }

    async def login(self, telegram_id: int):
        return await api.post(
            "/auth/telegram/login",
            json={"telegram_id": telegram_id},
            headers=self.get_headers()
        )

    async def register(self, telegram_id: int):
        return await api.post(
            "/auth/telegram/register",
            json={"telegram_id": telegram_id},
            headers=self.get_headers()
        )

    async def authenticate(self, telegram_id: int):
        try:
            return await self.login(telegram_id)

        except APIError as error:
            if error.status_code != 404:
                raise

        try:
            return await self.register(telegram_id)

        except APIError as error:
            if error.status_code == 409:
                return await self.login(telegram_id)

            raise


auth_service = AuthService()
