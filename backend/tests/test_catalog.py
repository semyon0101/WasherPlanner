import os
from datetime import UTC, datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

from backend.app.core.config import get_settings
from backend.app.main import app
from backend.app.models.dormitory import Dormitory
from backend.app.models.floor import Floor
from backend.app.models.washer import Washer, WasherOperatingStatus
from backend.app.repositories.dormitory_repository import DormitoryRepository
from backend.tests.support import ApiTestCase


CATALOG_PATHS = (
    "/dormitories",
    "/dormitories/{dormitory_id}",
    "/floors/{floor_id}",
    "/washers/{washer_id}",
)


class CatalogSchemaTests(TestCase):
    def test_documented_routes_require_bearer_authentication(self) -> None:
        paths = app.openapi()["paths"]
        for path in CATALOG_PATHS:
            with self.subTest(path=path):
                self.assertEqual(
                    paths[f"/api/v1{path}"]["get"]["security"],
                    [{"HTTPBearer": []}],
                )


class CatalogApiTests(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        with self.session_factory() as db:
            db.add_all(
                [
                    Dormitory(id=1, name="North", address="First", timezone="UTC"),
                    Dormitory(id=2, name="South", address="Second", timezone="Europe/Moscow"),
                ]
            )
            db.flush()
            db.add_all(
                [
                    Floor(id=1, dormitory_id=1, number=3),
                    Floor(id=2, dormitory_id=1, number=1),
                ]
            )
            db.flush()
            db.add_all(
                [
                    Washer(
                        id=2,
                        floor_id=2,
                        name="Washer B",
                        operating_status=WasherOperatingStatus.WASHING,
                        running_updated_at=datetime(2026, 12, 3, 10, tzinfo=UTC),
                    ),
                    Washer(id=1, floor_id=2, name="Washer A", description="Near the door"),
                ]
            )
            db.commit()
        _, self.headers = self.login(1001)

    def test_catalog_lists_dormitories_floors_and_washers(self) -> None:
        self.enterContext(patch.dict(os.environ, {"WASHER_SENSOR_STALE_AFTER_SECONDS": "300"}))
        get_settings.cache_clear()
        clock = self.enterContext(patch("backend.app.services.sensor_service.datetime", wraps=datetime))
        clock.now.return_value = datetime(2026, 12, 3, 10, 5, tzinfo=UTC)
        response = self.client.get("/api/v1/dormitories", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [(entry["id"], entry["timezone"]) for entry in response.json()],
            [(1, "UTC"), (2, "Europe/Moscow")],
        )

        response = self.client.get("/api/v1/dormitories/1", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([floor["number"] for floor in response.json()["floors"]], [1, 3])

        response = self.client.get("/api/v1/floors/2", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([washer["id"] for washer in response.json()["washers"]], [1, 2])

        response = self.client.get("/api/v1/washers/2", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "id": 2,
                "floor_id": 2,
                "name": "Washer B",
                "description": None,
                "is_available": True,
                "operating_status": "washing",
                "running_updated_at": "2026-12-03T10:00:00Z",
                "sensor_data_stale": True,
            },
        )

    def test_washer_sensor_freshness_uses_configured_threshold(self) -> None:
        self.enterContext(patch.dict(os.environ, {"WASHER_SENSOR_STALE_AFTER_SECONDS": "120"}))
        get_settings.cache_clear()
        now = datetime.now(UTC)
        clock = self.enterContext(patch("backend.app.services.sensor_service.datetime", wraps=datetime))
        clock.now.return_value = now
        with self.session_factory.begin() as db:
            db.get(Washer, 2).running_updated_at = now - timedelta(seconds=30)
            db.add(Washer(
                id=3,
                floor_id=2,
                name="Washer C",
                operating_status=WasherOperatingStatus.SPINNING,
                running_updated_at=now - timedelta(seconds=120),
            ))

        for washer_id, status, stale in (
            (1, "idle", True), (2, "washing", False), (3, "spinning", True),
        ):
            with self.subTest(washer_id=washer_id):
                result = self.client.get(f"/api/v1/washers/{washer_id}", headers=self.headers)
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json()["operating_status"], status)
                self.assertIs(result.json()["sensor_data_stale"], stale)
        floor = self.client.get("/api/v1/floors/2", headers=self.headers)
        self.assertEqual(floor.status_code, 200, floor.text)
        self.assertEqual(
            [washer["sensor_data_stale"] for washer in floor.json()["washers"]],
            [True, False, True],
        )

    def test_dormitory_repository_can_load_sorted_floors_on_request(self) -> None:
        with self.session_factory() as db:
            repository = DormitoryRepository(db)
            dormitory = repository.get_by_id(1, with_floors=True)
            self.assertEqual([floor.number for floor in dormitory.floors], [1, 3])

            empty_dormitory = repository.get_by_id(2, with_floors=True)
            self.assertEqual(empty_dormitory.floors, [])

            without_floors = repository.get_by_id(1)
            self.assertEqual(without_floors.id, 1)

    def test_catalog_returns_not_found_for_missing_records(self) -> None:
        for collection in ("dormitories", "floors", "washers"):
            with self.subTest(collection=collection):
                response = self.client.get(
                    f"/api/v1/{collection}/999", headers=self.headers
                )
                self.assertEqual(response.status_code, 404)

    def test_catalog_rejects_anonymous_requests(self) -> None:
        for path in ("/dormitories", "/dormitories/1", "/floors/1", "/washers/1"):
            with self.subTest(path=path):
                response = self.client.get(f"/api/v1{path}")
                self.assertEqual(response.status_code, 401)
