from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import TestCase

from httpx import Response

from backend.app.main import app
from backend.app.models.booking import Booking
from backend.app.models.dormitory import Dormitory
from backend.app.models.floor import Floor
from backend.app.models.user import Admin, DormitoryAdmin, User
from backend.app.repositories.user_repository import UserRepository
from backend.app.services.access_service import admin_dormitory_ids, is_admin
from backend.app.models.washer import Washer
from backend.tests.support import ApiTestCase


ISSUES_URL = "/api/v1/issues"


class IssueRoutesTest(TestCase):
    def test_issue_operations_are_registered(self) -> None:
        paths = app.openapi()["paths"]
        self.assertIn("post", paths.get(ISSUES_URL, {}))
        self.assertIn("get", paths.get(ISSUES_URL, {}))
        self.assertIn("patch", paths.get(f"{ISSUES_URL}/{{issue_id}}/status", {}))


class IssuesTest(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.reporter_id, self.reporter_headers = self.login(901)
        self.resident_id, _ = self.login(902)
        self.unassigned_id, _ = self.login(903)
        self.local_admin_id, self.local_headers = self.login(904)
        self.global_admin_id, self.global_headers = self.login(905)
        with self.session_factory.begin() as db:
            local_dormitory = Dormitory(
                name="Local", address="First street", timezone="UTC"
            )
            local_floor = Floor(number=1, dormitory=local_dormitory)
            other_floor = Floor(
                number=1,
                dormitory=Dormitory(
                    name="Other", address="Second street", timezone="UTC"
                ),
            )
            washer = Washer(name="Local washer", floor=local_floor)
            other_washer = Washer(name="Other washer", floor=other_floor)
            db.add_all([washer, other_washer])
            db.flush()
            db.add_all(
                [
                    Admin(user_id=self.global_admin_id),
                    DormitoryAdmin(
                        user_id=self.global_admin_id, dormitory_id=local_dormitory.id
                    ),
                    DormitoryAdmin(
                        user_id=self.local_admin_id, dormitory_id=local_dormitory.id
                    ),
                ]
            )
            db.get(User, self.resident_id).floor_id = local_floor.id
            start = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(days=1)
            booking = Booking(
                user_id=self.reporter_id,
                washer_id=washer.id,
                start_time=start,
                end_time=start + timedelta(hours=1),
            )
            db.add(booking)
            db.flush()
            self.washer_id = washer.id
            self.other_washer_id = other_washer.id
            self.booking_id = booking.id
            self.local_dormitory_id = local_dormitory.id

    def test_admin_dormitories_always_returns_assigned_scope(self) -> None:
        with self.session_factory() as db:
            users = UserRepository(db)
            global_admin = users.get_by_id(self.global_admin_id, with_roles=True)
            local_admin = users.get_by_id(self.local_admin_id, with_roles=True)
            regular_user = users.get_by_id(self.reporter_id, with_roles=True)

        self.assertEqual(admin_dormitory_ids(global_admin), (self.local_dormitory_id,))
        self.assertEqual(admin_dormitory_ids(local_admin), (self.local_dormitory_id,))
        self.assertEqual(admin_dormitory_ids(regular_user), ())
        self.assertTrue(is_admin(global_admin))
        self.assertFalse(is_admin(local_admin))
        self.assertFalse(is_admin(regular_user))

    def submit(self, target_type: str, target_id: int) -> dict[str, Any]:
        response = self.client.post(
            ISSUES_URL,
            headers=self.reporter_headers,
            json={
                "target_type": target_type,
                "target_id": target_id,
                "text": "  Low water  ",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def change_status(
        self, issue_id: int, headers: dict[str, str], status: str
    ) -> Response:
        return self.client.patch(
            f"{ISSUES_URL}/{issue_id}/status", headers=headers, json={"status": status}
        )

    def test_creation_validates_target_and_trims_text(self) -> None:
        issue = self.submit("WASHER", self.washer_id)
        self.assertEqual(issue["target_type"], "WASHER")
        self.assertEqual(issue["target_id"], self.washer_id)
        self.assertEqual(issue["reporter_id"], self.reporter_id)
        self.assertEqual(issue["text"], "Low water")
        self.assertEqual(issue["status"], "OPEN")
        self.assertTrue(issue["created_at"])

        payload = {"target_type": "WASHER", "target_id": self.washer_id, "text": "valid"}
        cases = (
            ({"text": "  \t "}, 422),
            ({"text": "a\x00b"}, 422),
            ({"target_type": "FLOOR"}, 422),
            ({"target_id": 0}, 422),
            ({"target_id": 2147483648}, 422),
            ({"target_id": 999}, 404),
            ({"target_type": "BOOKING", "target_id": 999}, 404),
            ({"target_type": "USER", "target_id": 999}, 404),
        )
        for overrides, expected in cases:
            with self.subTest(overrides=overrides):
                response = self.client.post(
                    ISSUES_URL, headers=self.reporter_headers, json=payload | overrides
                )
                self.assertEqual(response.status_code, expected, response.text)
        response = self.client.post(ISSUES_URL, json=payload)
        self.assertEqual(response.status_code, 401, response.text)

    def test_creation_limits_text_by_character_count(self) -> None:
        payload = {"target_type": "WASHER", "target_id": self.washer_id, "text": "Я" * 4000}
        accepted = self.client.post(ISSUES_URL, headers=self.reporter_headers, json=payload)
        self.assertEqual(accepted.status_code, 201)

        payload["text"] += "Я"
        rejected = self.client.post(ISSUES_URL, headers=self.reporter_headers, json=payload)
        self.assertEqual(rejected.status_code, 422)

    def test_booking_issue_is_visible_in_owner_dormitory(self) -> None:
        with self.session_factory.begin() as db:
            start = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(days=2)
            booking = Booking(
                user_id=self.resident_id,
                washer_id=self.other_washer_id,
                start_time=start,
                end_time=start + timedelta(hours=1),
            )
            db.add(booking)
            db.flush()
            booking_id = booking.id

        issue = self.submit("BOOKING", booking_id)
        response = self.client.patch(
            f"{ISSUES_URL}/{issue['id']}/status",
            headers=self.local_headers,
            json={"status": "RESOLVED"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "RESOLVED")

    def test_reporter_can_track_own_issues_but_not_others(self) -> None:
        own = self.submit("WASHER", self.washer_id)
        self.assertEqual(
            self.change_status(own["id"], self.local_headers, "RESOLVED").status_code, 200
        )
        other = self.client.post(
            ISSUES_URL,
            headers=self.global_headers,
            json={"target_type": "WASHER", "target_id": self.other_washer_id, "text": "Other"},
        )
        self.assertEqual(other.status_code, 201, other.text)
        mine = self.client.get(
            f"{ISSUES_URL}/me",
            headers=self.reporter_headers,
            params={"status": "RESOLVED", "page_size": 1},
        )
        self.assertEqual(mine.status_code, 200, mine.text)
        self.assertEqual(mine.json()["total"], 1)
        self.assertEqual(mine.json()["items"][0]["id"], own["id"])
        self.assertEqual(mine.json()["items"][0]["status"], "RESOLVED")

        for issue_id, headers, expected in (
            (own["id"], self.reporter_headers, 200),
            (own["id"], self.local_headers, 200),
            (other.json()["id"], self.reporter_headers, 404),
            (other.json()["id"], self.local_headers, 404),
            (other.json()["id"], self.global_headers, 200),
        ):
            with self.subTest(issue_id=issue_id, expected=expected):
                result = self.client.get(f"{ISSUES_URL}/{issue_id}", headers=headers)
                self.assertEqual(result.status_code, expected, result.text)

    def test_moderation_scope_is_applied_to_counts_pages_and_updates(self) -> None:
        washer = self.submit("WASHER", self.washer_id)
        booking = self.submit("BOOKING", self.booking_id)
        resident = self.submit("USER", self.resident_id)
        other_washer = self.submit("WASHER", self.other_washer_id)
        unassigned = self.submit("USER", self.unassigned_id)

        response = self.client.get(ISSUES_URL, headers=self.reporter_headers)
        self.assertEqual(response.status_code, 403, response.text)
        response = self.change_status(washer["id"], self.reporter_headers, "REJECTED")
        self.assertEqual(response.status_code, 403, response.text)

        for hidden in (other_washer, unassigned):
            response = self.change_status(hidden["id"], self.local_headers, "REJECTED")
            self.assertEqual(response.status_code, 404, response.text)

        response = self.change_status(booking["id"], self.local_headers, "RESOLVED")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "RESOLVED")
        response = self.change_status(unassigned["id"], self.global_headers, "REJECTED")
        self.assertEqual(response.status_code, 200, response.text)

        visible_ids = set()
        for page in (1, 2):
            response = self.client.get(
                ISSUES_URL,
                headers=self.local_headers,
                params={"status": "OPEN", "page": page, "page_size": 1},
            )
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual(result["total"], 2)
            self.assertEqual(result["total_pages"], 2)
            self.assertEqual(result["page"], page)
            self.assertEqual(len(result["items"]), 1)
            visible_ids.add(result["items"][0]["id"])
        self.assertEqual(visible_ids, {washer["id"], resident["id"]})

        with self.session_factory.begin() as db:
            db.get(User, self.resident_id).floor_id = None
        response = self.change_status(resident["id"], self.local_headers, "REJECTED")
        self.assertEqual(response.status_code, 404, response.text)

        response = self.client.get(ISSUES_URL, headers=self.global_headers)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["total"], 5)
        statuses = {item["id"]: item["status"] for item in result["items"]}
        self.assertEqual(statuses[other_washer["id"]], "OPEN")
        self.assertEqual(statuses[resident["id"]], "OPEN")
        self.assertEqual(statuses[booking["id"]], "RESOLVED")
        self.assertEqual(statuses[unassigned["id"]], "REJECTED")
