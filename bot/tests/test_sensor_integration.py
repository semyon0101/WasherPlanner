"""Sensor menu integration with real FastAPI and SQLite, mocked Telegram."""
import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import httpx
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from backend.app.core.config import get_settings
from backend.app.models import Dormitory, Floor, Washer
from backend.app.models.washer import WasherOperatingStatus
from backend.tests.support import ApiTestCase, app

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with patch.dict(os.environ, {"BOT_TOKEN": "test-token", "USE_BACKEND": "true"}):
    from handlers import sensors as handler
    from services.sensor_service import OPERATING_STATUS_LABELS, format_operating_status
    from states import SensorStatus


class SensorIntegrationTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, {"ESP_API_KEY": "test-esp-key"}))
        get_settings.cache_clear()
        _, headers = self.login(12345)
        self.token = headers["Authorization"].split()[1]
        with self.session_factory.begin() as db:
            dorm = Dormitory(name="Test dorm", address="Test", timezone="Europe/Moscow")
            floor = Floor(number=2, dormitory=dorm)
            washer = Washer(name="Test washer", floor=floor, device_id="aabbccddeeff")
            db.add(washer)
            db.flush()
            self.dorm_id = dorm.id
            self.washer_id = washer.id
            self.floor_id = floor.id

        self.message = SimpleNamespace(
            from_user=SimpleNamespace(id=12345), text="", answer=AsyncMock()
        )
        self.enterContext(patch.object(handler, "USE_BACKEND", True))
        self.enterContext(patch.object(handler, "get_access_token", return_value=self.token))
        client_class = httpx.AsyncClient
        self.enterContext(patch.object(
            httpx, "AsyncClient",
            side_effect=lambda **kwargs: client_class(
                transport=httpx.ASGITransport(app=app), **kwargs
            )
        ))

    def new_state(self):
        return FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=1, user_id=1))

    async def open_menu(self, state):
        await handler.show_sensor_menu(self.message, state)
        self.assertEqual(await state.get_state(), SensorStatus.choosing_building.state)
        self.message.text = f"Test dorm (ID: {self.dorm_id})"
        await handler.choose_sensor_building(self.message, state)
        self.assertEqual(await state.get_state(), SensorStatus.choosing_floor.state)
        self.message.text = "Этаж 2"
        await handler.choose_sensor_floor(self.message, state)
        self.assertEqual(await state.get_state(), SensorStatus.viewing_status.state)

    def test_device_reading_is_visible_on_refresh(self):
        async def run():
            state = self.new_state()
            await self.open_menu(state)
            text = self.message.answer.call_args.args[0]
            self.assertIn("Test washer", text)
            self.assertIn("Нет показаний датчика", text)

            base = datetime.now(UTC) - timedelta(seconds=30)
            # Send every supported status through the actual device endpoint,
            # then refresh the user-facing floor menu.
            for index, status in enumerate(WasherOperatingStatus):
                async with httpx.AsyncClient(base_url="http://testserver") as client:
                    result = await client.post(
                        "/api/v1/sensors/aabbccddeeff/readings",
                        headers={"X-ESP-Api-Key": "test-esp-key"},
                        json={
                            "operating_status": status.value,
                            "measured_at": (base + timedelta(seconds=index)).isoformat(),
                        },
                    )
                    self.assertEqual(result.status_code, 204, result.text)

                self.message.text = handler.REFRESH
                await handler.refresh_sensor_status(self.message, state)
                text = self.message.answer.call_args.args[0]
                self.assertIn(OPERATING_STATUS_LABELS[status.value], text)
                self.assertIn("Последнее показание:", text)
                self.assertNotIn("Демонстрационный режим", text)

            self.message.text = handler.BACK
            await handler.refresh_sensor_status(self.message, state)
            self.assertIsNone(await state.get_state())
        asyncio.run(run())

    def test_stale_data_and_maintenance(self):
        with self.session_factory.begin() as db:
            washer = db.get(Washer, self.washer_id)
            washer.running_updated_at = datetime.now(UTC) - timedelta(hours=1)
            washer.operating_status = WasherOperatingStatus.SPINNING
            washer.is_available = False

        async def run():
            await self.open_menu(self.new_state())
            text = self.message.answer.call_args.args[0]
            self.assertIn("Текущее состояние неизвестно", text)
            self.assertIn("Последнее известное состояние: 🌀 Отжим", text)
            self.assertIn("Машина недоступна для бронирования", text)
        asyncio.run(run())

    def test_unavailable_token(self):
        async def run():
            with patch.object(handler, "get_access_token", return_value=None):
                state = self.new_state()
                await handler.show_sensor_menu(self.message, state)
                self.assertIsNone(await state.get_state())
                self.assertIn("/start", self.message.answer.call_args.args[0])
        asyncio.run(run())

    def test_local_mode(self):
        async def run():
            with patch.object(handler, "USE_BACKEND", False):
                state = self.new_state()
                await handler.show_sensor_menu(self.message, state)
                self.message.text = next(iter(handler.buildings))
                await handler.choose_sensor_building(self.message, state)
                self.message.text = next(iter(handler.buildings[self.message.text]))
                await handler.choose_sensor_floor(self.message, state)
                self.assertIn("Демонстрационный режим", self.message.answer.call_args.args[0])
                self.message.text = handler.REFRESH
                await handler.refresh_sensor_status(self.message, state)
                self.assertIn("Демонстрационный режим", self.message.answer.call_args.args[0])
        asyncio.run(run())
