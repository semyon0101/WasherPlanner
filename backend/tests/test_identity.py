from unittest.mock import patch

from sqlalchemy import func, select

from backend.app.core.config import get_settings
from backend.app.core.exceptions import JWTCreateError
from backend.app.models.dormitory import Dormitory
from backend.app.models.floor import Floor
from backend.app.models.user import Admin, DormitoryAdmin, User
from backend.app.repositories.user_repository import UserRepository
from backend.tests.support import ApiTestCase


class IdentityTests(ApiTestCase):
    def test_profiles_require_valid_jwt(self):
        url = "/api/v1/users/me"
        self.assertEqual(self.client.get(url).status_code, 401)
        invalid = self.client.get(url, headers={"Authorization": "Bearer invalid"})
        self.assertEqual(invalid.status_code, 401)

    def test_bot_secret_required_and_login_is_repeatable(self):
        body = {"telegram_id": 5_000_000_001}
        login_url = "/api/v1/auth/telegram/login"
        register_url = "/api/v1/auth/telegram/register"
        self.assertEqual(self.client.post(register_url, json=body).status_code, 401)
        rejected = self.client.post(
            register_url, json=body, headers={"X-Bot-Api-Secret": "wrong-secret"}
        )
        self.assertEqual(rejected.status_code, 401)
        login_headers = {"X-Bot-Api-Secret": get_settings().BOT_SERVICE_SECRET}
        for invalid_id in (0, True, "5001", 2**63):
            with self.subTest(telegram_id=invalid_id):
                invalid = self.client.post(
                    register_url, json={"telegram_id": invalid_id}, headers=login_headers
                )
                self.assertEqual(invalid.status_code, 422)
        user_id, headers = self.login(body["telegram_id"])
        repeated = self.client.post(login_url, json=body, headers=login_headers)
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json()["user_id"], user_id)
        self.assertEqual(repeated.json()["token_type"], "bearer")
        self.assertEqual(
            self.client.post(register_url, json=body, headers=login_headers).status_code,
            409,
        )
        me = self.client.get("/api/v1/users/me", headers=headers)
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["telegram_id"], body["telegram_id"])
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(func.count(User.id))), 1)

    def test_login_does_not_create_unknown_user(self):
        body = {"telegram_id": 5_000_000_008}
        headers = {"X-Bot-Api-Secret": get_settings().BOT_SERVICE_SECRET}
        result = self.client.post(
            "/api/v1/auth/telegram/login", json=body, headers=headers
        )
        self.assertEqual(result.status_code, 404)
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(func.count(User.id))), 0)

    def test_failed_token_creation_rolls_back_new_user(self):
        with patch(
            "backend.app.services.auth_service.create_access_token",
            side_effect=JWTCreateError(),
        ):
            result = self.client.post(
                "/api/v1/auth/telegram/register",
                json={"telegram_id": 5007},
                headers={"X-Bot-Api-Secret": get_settings().BOT_SERVICE_SECRET},
            )
        self.assertEqual(result.status_code, 500)
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(func.count(User.id))), 0)

    def test_register_reports_conflict_if_user_is_inserted_after_initial_lookup(self):
        telegram_id = 5_000_000_002
        self.login(telegram_id)
        original_lookup = UserRepository.get_by_telegram_id
        lookups = 0

        def find_user(repo, found_telegram_id):
            nonlocal lookups
            lookups += 1
            if lookups == 1:
                return None
            return original_lookup(repo, found_telegram_id)

        with patch.object(UserRepository, "get_by_telegram_id", find_user):
            result = self.client.post(
                "/api/v1/auth/telegram/register",
                json={"telegram_id": telegram_id},
                headers={"X-Bot-Api-Secret": get_settings().BOT_SERVICE_SECRET},
            )
            self.assertEqual(result.status_code, 409)
        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(func.count(User.id))), 1)

    def test_switch_floor_persists_and_unknown_floor_preserves_selection(self):
        user_id, headers = self.login(5001)
        floor_id, _ = self.create_floors()
        url = "/api/v1/users/me/floor"
        changed = self.client.patch(url, json={"floor_id": floor_id}, headers=headers)
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.json()["floor_id"], floor_id)
        missing = self.client.patch(
            url, json={"floor_id": floor_id + 100}, headers=headers
        )
        self.assertEqual(missing.status_code, 404)
        with self.session_factory() as db:
            self.assertEqual(db.get(User, user_id).floor_id, floor_id)

    def test_dormitory_admin_sees_private_id_only_in_assigned_dormitory(self):
        resident, resident_headers = self.login(5002)
        outsider, _ = self.login(5003)
        manager, manager_headers = self.login(5004)
        global_admin, global_headers = self.login(5005)
        _, member_headers = self.login(5006)
        floor_id, other_floor_id = self.create_floors()
        with self.session_factory() as db:
            db.get(User, resident).floor_id = floor_id
            db.get(User, outsider).floor_id = other_floor_id
            db.add(
                DormitoryAdmin(
                    user_id=manager, dormitory_id=db.get(Floor, floor_id).dormitory_id
                )
            )
            db.add(Admin(user_id=global_admin))
            db.commit()
        cases = (
            (resident, member_headers, None),
            (resident, resident_headers, 5002),
            (resident, manager_headers, 5002),
            (outsider, manager_headers, None),
            (outsider, global_headers, 5003),
        )
        for user_id, headers, expected_telegram_id in cases:
            with self.subTest(user_id=user_id, telegram_id=expected_telegram_id):
                result = self.client.get(f"/api/v1/users/{user_id}", headers=headers)
                self.assertEqual(result.status_code, 200)
                if expected_telegram_id is None:
                    self.assertNotIn("telegram_id", result.json())
                else:
                    self.assertEqual(result.json()["telegram_id"], expected_telegram_id)

    def create_floors(self) -> tuple[int, int]:
        with self.session_factory() as db:
            dormitories = [
                Dormitory(name=name, address=name, timezone="UTC")
                for name in ("First", "Second")
            ]
            floors = [Floor(number=1, dormitory=dormitory) for dormitory in dormitories]
            db.add_all(floors)
            db.flush()
            floor_ids = floors[0].id, floors[1].id
            db.commit()
            return floor_ids
