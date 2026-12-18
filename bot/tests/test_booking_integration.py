"""Integration tests with real FastAPI and SQLite, mocked Telegram messages."""
import asyncio
import os
import sys
from datetime import datetime, timedelta, UTC
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import httpx
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from backend.app.models import Dormitory, Floor, User, Washer
from backend.tests.support import ApiTestCase, app

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with patch.dict(os.environ, {"BOT_TOKEN": "test-token", "USE_BACKEND": "true"}):
    from handlers import booking as handler
    from states import Booking


class BookingIntegrationTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.user_id, headers = self.login(12345)
        self.token = headers["Authorization"].split()[1]
        with self.session_factory.begin() as db:
            dorm = Dormitory(name="Test dorm", address="Test", timezone="Europe/Moscow")
            floor = Floor(number=2, dormitory=dorm)
            washer = Washer(name="Test washer", floor=floor)
            db.add(washer)
            db.flush()
            db.get(User, self.user_id).floor_id = floor.id
            self.washer_id = washer.id
        self.day = datetime.now(ZoneInfo("Europe/Moscow")).date() + timedelta(days=1)
        self.user = SimpleNamespace(id=12345)
        self.confirm_message = SimpleNamespace(message_id=78)
        self.message = SimpleNamespace(
            from_user=self.user, text="23:30-00:30", message_id=78,
            answer=AsyncMock(return_value=self.confirm_message),
            edit_reply_markup=AsyncMock(), edit_text=AsyncMock(),
        )
        self.callback = SimpleNamespace(
            from_user=self.user, message=self.message, data="confirm_booking",
            bot=AsyncMock(), answer=AsyncMock(),
        )
        self.enterContext(patch.object(handler, "USE_BACKEND", True))
        self.enterContext(patch.object(handler, "get_access_token", return_value=self.token))
        self.enterContext(patch.object(handler, "send_booking_reminder", new_callable=AsyncMock))
        self.enterContext(patch.object(handler, "send_booking_end_notification", new_callable=AsyncMock))
        handler.bookings.clear()
        handler.processed_confirmations.clear()
        self.addCleanup(handler.bookings.clear)
        self.addCleanup(handler.processed_confirmations.clear)
        # Preserve the client's request code and swap only the transport.
        client_class = httpx.AsyncClient
        self.enterContext(patch.object(
            httpx, "AsyncClient",
            side_effect=lambda **kwargs: client_class(
                transport=httpx.ASGITransport(app=app), **kwargs
            )
        ))

    async def get_state(self):
        state = FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=1, user_id=1))
        await state.set_state(Booking.choosing_time)
        await state.set_data({
            "building": "Test dorm", "floor": "Этаж 2", "washer": "Test washer",
            "washer_id": self.washer_id, "date": self.day.strftime("%d.%m.%Y"),
            "timezone": "Europe/Moscow",
        })
        return state

    def test_create_list_cancel_backend(self):
        async def run():
            state = await self.get_state()
            await handler.choose_time(self.message, state)
            self.assertEqual(await state.get_state(), Booking.confirming_booking.state)
            await handler.confirm_booking(self.callback, state)
            await asyncio.sleep(0)
            self.assertIsNone(await state.get_state())
            self.assertFalse(handler.bookings)
            response = await handler.booking_service.get_my_bookings(self.token)
            booking = response["items"][0]
            self.assertEqual(response["total"], 1)
            self.assertEqual(booking["status"], "ACTIVE")
            start = datetime.fromisoformat(booking["start_time"])
            self.assertEqual(start.hour, 20)
            self.assertEqual(start.minute, 30)
            self.assertEqual(datetime.fromisoformat(booking["end_time"]) - start, timedelta(hours=1))
            self.message.answer.reset_mock()
            await handler.show_my_bookings(self.message, self.user.id)
            self.assertIn("Test washer", self.message.answer.call_args.args[0])
            self.callback.data = f"confirm_delete_{booking['id']}"
            # Check that the actual callback filter matches the cancel button.
            cancel_handler = next(item for item in handler.router.callback_query.handlers
                                  if item.callback == handler.confirm_delete_booking)
            self.assertTrue((await cancel_handler.check(self.callback, raw_state=None))[0])
            await handler.confirm_delete_booking(self.callback)
            self.assertEqual((await handler.booking_service.get_booking(booking["id"], self.token))["status"], "CANCELLED")
            await handler.show_my_bookings(self.message, self.user.id)
            self.assertIn("Отменено", self.message.answer.call_args.args[0])
            self.assertIsNone(self.message.answer.call_args.kwargs["reply_markup"])
        asyncio.run(run())

    def test_server_conflict_after_time_selection(self):
        async def run():
            state = await self.get_state()
            await handler.choose_time(self.message, state)
            self.assertEqual(await state.get_state(), Booking.confirming_booking.state)
            start = datetime.combine(self.day, datetime.min.time(), ZoneInfo("Europe/Moscow")) + timedelta(hours=23, minutes=30)
            await handler.booking_service.create_booking(
                self.washer_id, start, start + timedelta(hours=1), self.token
            )
            self.message.answer.reset_mock()
            await handler.confirm_booking(self.callback, state)
            await asyncio.sleep(0)
            self.assertIn("Не удалось создать бронь", self.message.answer.call_args.args[0])
            self.assertEqual((await handler.booking_service.get_my_bookings(self.token))["total"], 1)
            self.assertFalse(handler.bookings)
        asyncio.run(run())

    def test_unavailable_interval_and_stale_confirm(self):
        async def run():
            state = await self.get_state()
            self.message.text = "23:00-23:10"
            await handler.choose_time(self.message, state)
            self.assertEqual(await state.get_state(), Booking.choosing_time.state)
            await handler.confirm_booking(self.callback, state)
            self.assertEqual((await handler.booking_service.get_my_bookings(self.token))["total"], 0)
        asyncio.run(run())

    def test_local_create_and_cancel(self):
        async def run():
            with patch.object(handler, "USE_BACKEND", False):
                state = await self.get_state()
                await handler.choose_time(self.message, state)
                await handler.confirm_booking(self.callback, state)
                await asyncio.sleep(0)
                booking = next(iter(handler.bookings.values()))[0]
                self.callback.data = f"confirm_delete_{booking['id']}"
                await handler.confirm_delete_booking(self.callback)
                self.assertFalse(handler.bookings)
                self.assertEqual((await handler.booking_service.get_my_bookings(self.token))["total"], 0)
        asyncio.run(run())
