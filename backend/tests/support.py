import asyncio
import os
from unittest import TestCase
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.core.config import get_settings
from backend.app.db.base import Base
from backend.app.db.session import get_db
from backend.app.main import app


class ApiClient:
    async def _request(self, method: str, url: str, **kwargs) -> Response:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            return await client.request(method, url, **kwargs)

    def request(self, method: str, url: str, **kwargs) -> Response:
        return asyncio.run(self._request(method, url, **kwargs))

    def get(self, url: str, **kwargs) -> Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> Response:
        return self.request("POST", url, **kwargs)

    def patch(self, url: str, **kwargs) -> Response:
        return self.request("PATCH", url, **kwargs)

    def delete(self, url: str, **kwargs) -> Response:
        return self.request("DELETE", url, **kwargs)


class ApiTestCase(TestCase):
    def setUp(self) -> None:
        self.addCleanup(get_settings.cache_clear)
        self.enterContext(patch.dict(os.environ, {
            "POSTGRES_PASSWORD": "test-db-password",
            "JWT_SECRET_KEY": "test-secret-key-for-jwt-signatures",
            "JWT_ALGORITHM": "HS256",
            "ACCESS_TOKEN_EXPIRE_MINUTES": "60",
            "BOT_SERVICE_SECRET": "test-bot-secret",
        }))
        get_settings.cache_clear()

        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.addCleanup(engine.dispose)

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record) -> None:
            connection.execute("PRAGMA foreign_keys = ON")

        Base.metadata.create_all(engine)
        self.session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

        def override_db():
            with self.session_factory() as session:
                yield session

        self.enterContext(patch.dict(app.dependency_overrides, {get_db: override_db}))
        self.client = ApiClient()

    def login(self, telegram_id: int) -> tuple[int, dict[str, str]]:
        response = self.client.post(
            "/api/v1/auth/telegram/register",
            json={"telegram_id": telegram_id},
            headers={"X-Bot-Api-Secret": get_settings().BOT_SERVICE_SECRET},
        )
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        return data["user_id"], {"Authorization": f"Bearer {data['access_token']}"}
