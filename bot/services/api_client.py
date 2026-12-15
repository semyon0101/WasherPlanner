
import httpx

from config import API_BASE_URL, API_TIMEOUT


class APIError(Exception):
    def __init__(self, message: str, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class APIClient:

    async def request(
        self,
        method: str,
        endpoint: str,
        **kwargs
    ):
        url = f"{API_BASE_URL}/{endpoint.lstrip('/')}"

        try:
            async with httpx.AsyncClient(
                timeout=API_TIMEOUT
            ) as client:

                response = await client.request(
                    method,
                    url,
                    **kwargs
                )

                response.raise_for_status()

                if not response.content:
                    return None

                return response.json()

        except httpx.HTTPStatusError as error:
            raise APIError(
                f"Ошибка сервера: {error.response.status_code}",
                status_code=error.response.status_code
            ) from error

        except httpx.RequestError as error:
            raise APIError(
                "Не удалось подключиться к серверу"
            ) from error

    async def get(self, endpoint: str, **kwargs):
        return await self.request("GET", endpoint, **kwargs)

    async def post(self, endpoint: str, **kwargs):
        return await self.request("POST", endpoint, **kwargs)

    async def patch(self, endpoint: str, **kwargs):
        return await self.request("PATCH", endpoint, **kwargs)

    async def delete(self, endpoint: str, **kwargs):
        return await self.request("DELETE", endpoint, **kwargs)


api = APIClient()
