from datetime import UTC, datetime, timedelta

from backend.app.models import Admin, Dormitory, DormitoryAdmin, Floor, User, Washer
from backend.tests.support import ApiTestCase


class CatalogManagementTests(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        global_admin_id, self.global_admin = self.login(201)
        local_admin_id, self.local_admin = self.login(202)
        resident_id, self.resident = self.login(203)
        with self.session_factory.begin() as db:
            db.add_all(
                [
                    Dormitory(id=1, name="North", address="First", timezone="UTC"),
                    Dormitory(id=2, name="South", address="Second", timezone="UTC"),
                ]
            )
            db.flush()
            db.add_all(
                [
                    Admin(user_id=global_admin_id),
                    DormitoryAdmin(user_id=global_admin_id, dormitory_id=1),
                    DormitoryAdmin(user_id=local_admin_id, dormitory_id=1),
                    Floor(id=1, dormitory_id=1, number=1),
                    Floor(id=2, dormitory_id=2, number=1),
                ]
            )
            db.flush()
            db.get(User, resident_id).floor_id = 1
            db.add_all(
                [
                    Washer(id=1, floor_id=1, name="Washer North"),
                    Washer(id=2, floor_id=2, name="Washer South"),
                ]
            )

    def test_only_global_admin_creates_and_edits_dormitories(self) -> None:
        path = "/api/v1/dormitories"
        data = {"name": "  East  ", "address": "Third", "timezone": "Europe/Moscow"}
        response = self.client.post(path, headers=self.local_admin, json=data)
        self.assertEqual(response.status_code, 403, response.text)

        response = self.client.post(path, headers=self.global_admin, json=data)
        self.assertEqual(response.status_code, 201, response.text)
        dormitory = response.json()
        self.assertEqual(dormitory["name"], "East")
        self.assertEqual(dormitory["timezone"], "Europe/Moscow")

        path = f"{path}/{dormitory['id']}"
        response = self.client.patch(path, headers=self.local_admin, json={"address": "Fourth"})
        self.assertEqual(response.status_code, 403, response.text)
        response = self.client.patch(path, headers=self.global_admin, json={"address": "Fourth"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {**dormitory, "address": "Fourth"})

        for invalid in ({"timezone": "Invalid/Zone"}, {"name": "   "}, {"address": None}):
            with self.subTest(payload=invalid):
                response = self.client.patch(path, headers=self.global_admin, json=invalid)
                self.assertEqual(response.status_code, 422, response.text)

    def test_admin_can_create_and_renumber_floors_in_scope(self) -> None:
        for headers, dorm_id in ((self.local_admin, 2), (self.resident, 1)):
            response = self.client.post(
                f"/api/v1/dormitories/{dorm_id}/floors", headers=headers, json={"number": 0}
            )
            self.assertEqual(response.status_code, 403, response.text)

        response = self.client.patch("/api/v1/floors/2", headers=self.local_admin, json={"number": 2})
        self.assertEqual(response.status_code, 403, response.text)
        response = self.client.patch("/api/v1/floors/2", headers=self.global_admin, json={"number": 2})
        self.assertEqual(response.status_code, 200, response.text)

        path = "/api/v1/dormitories/1/floors"
        response = self.client.post(path, headers=self.local_admin, json={"number": 1})
        self.assertEqual(response.status_code, 409, response.text)
        response = self.client.post(path, headers=self.local_admin, json={"number": -1})
        self.assertEqual(response.status_code, 201, response.text)
        floor_path = f"/api/v1/floors/{response.json()['id']}"
        response = self.client.patch(floor_path, headers=self.local_admin, json={"number": 1})
        self.assertEqual(response.status_code, 409, response.text)
        response = self.client.patch(floor_path, headers=self.local_admin, json={"number": 2})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["number"], 2)

    def test_catalog_rejects_text_that_postgres_cannot_store(self) -> None:
        for method, path, payload, headers in (
            ("POST", "/api/v1/dormitories",
             {"name": "North\x00", "address": "First", "timezone": "UTC"}, self.global_admin),
            ("PATCH", "/api/v1/dormitories/1", {"address": "First\x00"}, self.global_admin),
            ("POST", "/api/v1/floors/1/washers", {"name": "Washer\x00"}, self.local_admin),
            ("PATCH", "/api/v1/washers/1", {"description": "First\x00"}, self.local_admin),
        ):
            with self.subTest(method=method, path=path):
                response = self.client.request(method, path, headers=headers, json=payload)
                self.assertEqual(response.status_code, 422, response.text)

    def test_washer_maintenance_preserves_bookings_and_blocks_new_ones(self) -> None:
        response = self.client.post(
            "/api/v1/floors/2/washers", headers=self.local_admin, json={"name": "New washer"}
        )
        self.assertEqual(response.status_code, 403, response.text)
        response = self.client.post(
            "/api/v1/floors/1/washers",
            headers=self.local_admin,
            json={"name": "New washer", "description": "Near the door"},
        )
        self.assertEqual(response.status_code, 201, response.text)
        washer = response.json()
        self.assertTrue(washer["is_available"])
        self.assertFalse(washer["is_running"])

        start = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(hours=2)
        booking = {
            "washer_id": washer["id"],
            "start_time": start.isoformat(),
            "end_time": (start + timedelta(hours=1)).isoformat(),
        }
        response = self.client.post("/api/v1/bookings", headers=self.resident, json=booking)
        self.assertEqual(response.status_code, 201, response.text)
        booking_id = response.json()["id"]

        response = self.client.patch(
            "/api/v1/washers/2", headers=self.local_admin, json={"is_available": False}
        )
        self.assertEqual(response.status_code, 403, response.text)
        washer_path = f"/api/v1/washers/{washer['id']}"
        response = self.client.patch(
            washer_path, headers=self.local_admin, json={"is_available": False, "description": None}
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["is_available"])
        self.assertIsNone(response.json()["description"])

        response = self.client.get(f"/api/v1/bookings/{booking_id}", headers=self.resident)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "ACTIVE")

        booking["start_time"] = (start + timedelta(hours=1)).isoformat()
        booking["end_time"] = (start + timedelta(hours=2)).isoformat()
        response = self.client.post("/api/v1/bookings", headers=self.resident, json=booking)
        self.assertEqual(response.status_code, 409, response.text)

        response = self.client.patch(
            washer_path, headers=self.local_admin, json={"is_available": True}
        )
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.post("/api/v1/bookings", headers=self.resident, json=booking)
        self.assertEqual(response.status_code, 201, response.text)
