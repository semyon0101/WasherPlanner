"""Complaint flow against real FastAPI/SQLite and mocked Telegram."""
import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from backend.app.models import Dormitory, Floor, Washer
from backend.tests.support import ApiTestCase, app

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with patch.dict(os.environ, {"BOT_TOKEN": "test-token", "USE_BACKEND": "true"}):
    from handlers import complaints as handler
    from states import Complaint


class ComplaintIntegrationTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.user_id, headers = self.login(12345)
        self.token = headers["Authorization"].split()[1]
        _, other_headers = self.login(54321)
        self.other_token = other_headers["Authorization"].split()[1]

        with self.session_factory.begin() as db:
            dorm = Dormitory(name="Test dorm", address="Test", timezone="Europe/Moscow")
            floor = Floor(number=2, dormitory=dorm)
            # Disabled washers must still be reportable.
            washer = Washer(name="Test washer", floor=floor, is_available=False)
            db.add(washer)
            db.flush()
            self.dorm_id = dorm.id
            self.washer_id = washer.id

        self.message = SimpleNamespace(
            from_user=SimpleNamespace(id=12345),
            text="",
            answer=AsyncMock(return_value=SimpleNamespace(message_id=78)),
        )
        self.callback = SimpleNamespace(
            from_user=self.message.from_user, data="issue_confirm",
            message=SimpleNamespace(
                message_id=78, edit_reply_markup=AsyncMock(), answer=AsyncMock()
            ),
            answer=AsyncMock()
        )
        self.enterContext(patch.object(handler, "USE_BACKEND", True))
        self.enterContext(patch.object(handler, "get_access_token", return_value=self.token))
        handler.complaints.clear()
        handler.processing.clear()
        self.addCleanup(handler.complaints.clear)
        self.addCleanup(handler.processing.clear)
        client_class = httpx.AsyncClient
        self.enterContext(patch.object(
            httpx, "AsyncClient",
            side_effect=lambda **kwargs: client_class(
                transport=httpx.ASGITransport(app=app), **kwargs
            )
        ))

    def new_state(self):
        return FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=1, user_id=1))

    async def select_washer(self, state):
        await handler.start_complaint(self.message, state)
        self.message.text = f"Test dorm (ID: {self.dorm_id})"
        await handler.choose_complaint_building(self.message, state)
        self.message.text = "Этаж 2"
        await handler.choose_complaint_floor(self.message, state)
        self.message.text = f"Test washer (ID: {self.washer_id})"
        await handler.choose_complaint_washer(self.message, state)
        self.assertEqual(await state.get_state(), Complaint.entering_description.state)

    async def prepare_issue(self, state):
        self.message.text = "Не сливает воду"
        await handler.receive_complaint_description(self.message, state)
        self.assertEqual(await state.get_state(), Complaint.confirming.state)

    def test_submit_and_track_backend_issue(self):
        async def run():
            state = self.new_state()
            await self.select_washer(state)
            await self.prepare_issue(state)
            await handler.confirm_complaint(self.callback, state)
            self.assertIsNone(await state.get_state())
            self.assertFalse(handler.complaints)
            result = await handler.issue_service.get_my_issues(self.token)
            self.assertEqual(result["total"], 1)
            issue = result["items"][0]
            self.assertEqual(issue["target_type"], "WASHER")
            self.assertEqual(issue["target_id"], self.washer_id)
            self.assertEqual(issue["text"], "Не сливает воду")
            self.assertEqual(issue["reporter_id"], self.user_id)
            self.assertEqual(issue["status"], "OPEN")
            self.assertEqual((await handler.issue_service.get_my_issues(self.other_token))["total"], 0)

            self.message.answer.reset_mock()
            await handler.my_issues(self.message, state)
            messages = [call.args[0] for call in self.message.answer.call_args_list]
            self.assertTrue(any(f"Жалоба №{issue['id']}" in text and "Открыта" in text for text in messages))
            self.assertIn("Не сливает воду", messages)
            self.assertEqual(await state.get_state(), Complaint.viewing_issues.state)
            # A second callback after successful submission cannot create another issue.
            await handler.confirm_complaint(self.callback, state)
            self.assertEqual((await handler.issue_service.get_my_issues(self.token))["total"], 1)
        asyncio.run(run())

    def test_invalid_description_and_cancellation(self):
        async def run():
            state = self.new_state()
            await self.select_washer(state)
            for invalid in ("   ", "a" * 4001, None):
                self.message.text = invalid
                await handler.receive_complaint_description(self.message, state)
                self.assertEqual(await state.get_state(), Complaint.entering_description.state)
            await self.prepare_issue(state)
            self.callback.data = "issue_cancel"
            await handler.cancel_complaint(self.callback, state)
            self.assertIsNone(await state.get_state())
            self.assertEqual((await handler.issue_service.get_my_issues(self.token))["total"], 0)
        asyncio.run(run())

    def test_issue_list_pagination(self):
        async def run():
            for n in range(6):
                await handler.issue_service.create_washer_issue(self.washer_id, f"Report {n}", self.token)
            state = self.new_state()
            await handler.my_issues(self.message, state)
            self.assertEqual((await state.get_data())["issue_total_pages"], 2)
            self.message.text = handler.NEXT_PAGE
            await handler.navigate_issues(self.message, state)
            self.assertEqual((await state.get_data())["issue_page"], 2)
            self.message.text = handler.BACK
            await handler.navigate_issues(self.message, state)
            self.assertIsNone(await state.get_state())
        asyncio.run(run())

    def test_local_mode(self):
        async def run():
            with patch.object(handler, "USE_BACKEND", False):
                state = self.new_state()
                await handler.start_complaint(self.message, state)
                self.message.text = next(iter(handler.buildings))
                await handler.choose_complaint_building(self.message, state)
                self.message.text = next(iter(handler.buildings[self.message.text]))
                await handler.choose_complaint_floor(self.message, state)
                self.message.text = "Стиральная машина 1"
                await handler.choose_complaint_washer(self.message, state)
                await self.prepare_issue(state)
                await handler.confirm_complaint(self.callback, state)
                self.assertEqual(len(handler.complaints), 1)
                self.assertEqual((await handler.issue_service.get_my_issues(self.token))["total"], 0)
                await handler.my_issues(self.message, state)
                self.assertIn("Демонстрационный режим", self.message.answer.call_args.args[0])
        asyncio.run(run())
