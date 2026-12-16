import os
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import text

from backend.app.core.config import get_settings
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

    def test_esp_reading_requires_shared_key_and_updates_bound_washer(self) -> None:
        key = "test-esp-key-for-catalog"
        self.enterContext(patch.dict(os.environ, {"ESP_API_KEY": key}))
        get_settings.cache_clear()
        washer_url = "/api/v1/washers/1"
        setup = self.client.patch(
            washer_url, headers=self.local_admin, json={"device_id": "AABBCCDDEEFF"}
        )
        self.assertEqual(setup.status_code, 200, setup.text)

        readings_url = "/api/v1/sensors/aabbccddeeff/readings"
        now = datetime.now(UTC)
        data = {"operating_status": "washing", "measured_at": now.isoformat()}
        for headers in ({}, self.resident, {"X-ESP-Api-Key": "wrong"}):
            with self.subTest(headers=bool(headers)):
                response = self.client.post(readings_url, headers=headers, json=data)
                self.assertEqual(response.status_code, 401, response.text)

        headers = {"X-ESP-Api-Key": key}
        unknown = self.client.post(
            "/api/v1/sensors/001122334455/readings", headers=headers, json=data
        )
        self.assertEqual(unknown.status_code, 404, unknown.text)
        invalid = self.client.post(readings_url, headers=headers, json=data | {"operating_status": "on"})
        self.assertEqual(invalid.status_code, 422, invalid.text)
        for invalid_time in (None, now.replace(tzinfo=None).isoformat(), int(now.timestamp())):
            response = self.client.post(
                readings_url, headers=headers, json=data | {"measured_at": invalid_time}
            )
            self.assertEqual(response.status_code, 422, response.text)
        self.assertIsNone(
            self.client.get(washer_url, headers=self.resident).json()["running_updated_at"]
        )

        clock = self.enterContext(patch("backend.app.services.sensor_service.datetime", wraps=datetime))
        clock.now.return_value = now
        for measured_at, offset in ((now - timedelta(seconds=5), 3), (now, -5)):
            response = self.client.post(
                "/api/v1/sensors/AABBCCDDEEFF/readings",
                headers=headers,
                json=data | {"measured_at": measured_at.astimezone(
                    timezone(timedelta(hours=offset))
                ).isoformat()},
            )
            self.assertEqual(response.status_code, 204, response.text)
            washer = self.client.get(washer_url, headers=self.resident).json()
            self.assertEqual(washer["operating_status"], "washing")
            self.assertFalse(washer["sensor_data_stale"])
            self.assertEqual(datetime.fromisoformat(washer["running_updated_at"]), measured_at)

        for measured_at, expected_status in (
            (now - timedelta(seconds=10), 204),
            (now, 204),
            (now + timedelta(seconds=1), 400),
        ):
            response = self.client.post(
                readings_url,
                headers=headers,
                json={"operating_status": "spinning", "measured_at": measured_at.isoformat()},
            )
            self.assertEqual(response.status_code, expected_status, response.text)
            washer = self.client.get(washer_url, headers=self.resident).json()
            self.assertEqual(washer["operating_status"], "washing")
            self.assertEqual(datetime.fromisoformat(washer["running_updated_at"]), now)

        self.assertEqual(
            self.client.get("/api/v1/washers/2", headers=self.resident).json()["operating_status"],
            "idle",
        )
        self.assertEqual(
            self.client.patch(washer_url, headers=self.local_admin, json={"device_id": None}).status_code,
            200,
        )
        washer = self.client.get(washer_url, headers=self.resident).json()
        self.assertEqual(washer["operating_status"], "idle")
        self.assertIsNone(washer["running_updated_at"])
        self.assertTrue(washer["sensor_data_stale"])
        self.assertEqual(self.client.post(readings_url, headers=headers, json=data).status_code, 404)

    def test_esp_accepts_and_persists_all_operating_statuses(self) -> None:
        key = "test-esp-key-for-statuses"
        self.enterContext(patch.dict(os.environ, {"ESP_API_KEY": key}))
        get_settings.cache_clear()
        washer_url = "/api/v1/washers/1"
        bound = self.client.patch(
            washer_url, headers=self.local_admin, json={"device_id": "aabbccddeeff"}
        )
        self.assertEqual(bound.status_code, 200, bound.text)
        now = datetime.now(UTC)
        statuses = (
            "idle", "starting", "washing", "rinsing", "spinning", "completed", "working_unknown",
        )
        for seconds_ago, status in zip(range(len(statuses), 0, -1), statuses, strict=True):
            with self.subTest(status=status):
                result = self.client.post(
                    "/api/v1/sensors/aabbccddeeff/readings",
                    headers={"X-ESP-Api-Key": key},
                    json={
                        "operating_status": status,
                        "measured_at": (now - timedelta(seconds=seconds_ago)).isoformat(),
                    },
                )
                self.assertEqual(result.status_code, 204, result.text)
                with self.session_factory() as db:
                    stored = db.scalar(text("SELECT operating_status FROM washers WHERE id = 1"))
                    self.assertEqual(stored, status)
                washer = self.client.get(washer_url, headers=self.resident).json()
                self.assertEqual(washer["operating_status"], status)

    def test_esp_readings_are_disabled_without_a_configured_key(self) -> None:
        self.enterContext(patch.dict(os.environ, {"ESP_API_KEY": ""}))
        get_settings.cache_clear()
        response = self.client.post(
            "/api/v1/sensors/aabbccddeeff/readings",
            headers={"X-ESP-Api-Key": "any-key"},
            json={"operating_status": "washing"},
        )
        self.assertEqual(response.status_code, 401, response.text)

    def test_washer_device_binding_requires_scope_and_is_unique(self) -> None:
        bindings = {"device_id": "AABBCCDDEEFF"}
        local_url = "/api/v1/washers/1"
        remote_url = "/api/v1/washers/2"
        local_sensor_url = f"{local_url}/sensor"
        self.assertEqual(self.client.get(local_sensor_url).status_code, 401)
        self.assertEqual(self.client.get(local_sensor_url, headers=self.resident).status_code, 403)
        self.assertEqual(
            self.client.get(f"{remote_url}/sensor", headers=self.local_admin).status_code, 403
        )
        self.assertEqual(
            self.client.patch(local_url, headers=self.resident, json=bindings).status_code, 403
        )
        self.assertEqual(
            self.client.patch(remote_url, headers=self.local_admin, json=bindings).status_code, 403
        )
        bound = self.client.patch(local_url, headers=self.local_admin, json=bindings)
        self.assertEqual(bound.status_code, 200, bound.text)
        for headers in (self.local_admin, self.global_admin):
            binding = self.client.get(local_sensor_url, headers=headers)
            self.assertEqual(binding.status_code, 200, binding.text)
            self.assertEqual(binding.json(), {"device_id": "aabbccddeeff"})
        self.assertNotIn("device_id", self.client.get(local_url, headers=self.resident).json())
        duplicate = self.client.patch(
            remote_url, headers=self.global_admin, json={"device_id": "aabbccddeeff"}
        )
        self.assertEqual(duplicate.status_code, 409, duplicate.text)
        cleared = self.client.patch(local_url, headers=self.local_admin, json={"device_id": None})
        self.assertEqual(cleared.status_code, 200, cleared.text)
        self.assertEqual(
            self.client.get(local_sensor_url, headers=self.local_admin).json(), {"device_id": None}
        )
        rebound = self.client.patch(remote_url, headers=self.global_admin, json=bindings)
        self.assertEqual(rebound.status_code, 200, rebound.text)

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
        self.assertEqual(washer["operating_status"], "idle")
        self.assertIsNone(washer["running_updated_at"])
        self.assertTrue(washer["sensor_data_stale"])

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
