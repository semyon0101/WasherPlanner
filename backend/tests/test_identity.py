from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import jwt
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

    def test_logout_revokes_only_the_presented_token(self) -> None:
        logout_url = "/api/v1/auth/logout"
        profile_url = "/api/v1/users/me"
        self.assertEqual(self.client.post(logout_url).status_code, 401)
        now = datetime.now(UTC)
        with patch("backend.app.core.security.datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            user_id, first = self.login(5014)
            second_response = self.client.post(
                "/api/v1/auth/telegram/login",
                json={"telegram_id": 5014},
                headers={"X-Bot-Api-Secret": get_settings().BOT_SERVICE_SECRET},
            )
        self.assertEqual(second_response.status_code, 200)
        second = {"Authorization": f"Bearer {second_response.json()['access_token']}"}
        self.assertNotEqual(first, second)
        revoked = self.client.post(logout_url, headers=first)
        self.assertEqual(revoked.status_code, 204, revoked.text)
        self.assertEqual(revoked.content, b"")
        self.assertEqual(self.client.get(profile_url, headers=first).status_code, 401)
        self.assertEqual(self.client.post(logout_url, headers=first).status_code, 401)
        current = self.client.get(profile_url, headers=second)
        self.assertEqual(current.status_code, 200, current.text)
        self.assertEqual(current.json()["id"], user_id)
        self.assertEqual(
            self.client.post("/api/v1/auth/logout-all", headers=second).status_code, 204
        )
        self.assertEqual(self.client.get(profile_url, headers=second).status_code, 401)

    def test_logout_all_revokes_only_callers_existing_tokens(self) -> None:
        profile_url = "/api/v1/users/me"
        logout_url = "/api/v1/auth/logout-all"
        login_url = "/api/v1/auth/telegram/login"
        self.assertEqual(self.client.post(logout_url).status_code, 401)

        with patch("backend.app.core.security.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime.now(UTC) - timedelta(minutes=1)
            user_id, first = self.login(5011)
        _, other_account = self.login(5012)
        bot_headers = {"X-Bot-Api-Secret": get_settings().BOT_SERVICE_SECRET}
        second_response = self.client.post(login_url, json={"telegram_id": 5011}, headers=bot_headers)
        self.assertEqual(second_response.status_code, 200)
        second = {"Authorization": f"Bearer {second_response.json()['access_token']}"}
        self.assertNotEqual(first, second)
        self.assertEqual(self.client.get(profile_url, headers=second).status_code, 200)

        revoked = self.client.post(logout_url, headers=first)
        self.assertEqual(revoked.status_code, 204, revoked.text)
        self.assertEqual(revoked.content, b"")
        for headers in (first, second):
            self.assertEqual(self.client.get(profile_url, headers=headers).status_code, 401)
        self.assertEqual(self.client.post(logout_url, headers=first).status_code, 401)
        self.assertEqual(self.client.get(profile_url, headers=other_account).status_code, 200)

        next_login = self.client.post(login_url, json={"telegram_id": 5011}, headers=bot_headers)
        self.assertEqual(next_login.status_code, 200)
        fresh = {"Authorization": f"Bearer {next_login.json()['access_token']}"}
        profile = self.client.get(profile_url, headers=fresh)
        self.assertEqual(profile.status_code, 200, profile.text)
        self.assertEqual(profile.json()["id"], user_id)
        self.assertEqual(self.client.get(profile_url, headers=second).status_code, 401)

    def test_legacy_token_can_be_revoked_with_either_logout(self) -> None:
        user_id, _ = self.login(5013)
        settings = get_settings()
        now = datetime.now(UTC)
        profile_url = "/api/v1/users/me"
        for endpoint, lifetime in (("logout", 1), ("logout-all", 2)):
            with self.subTest(endpoint=endpoint):
                token = jwt.encode(
                    {"sub": str(user_id), "iat": now, "exp": now + timedelta(hours=lifetime)},
                    settings.JWT_SECRET_KEY,
                    algorithm=settings.JWT_ALGORITHM,
                )
                headers = {"Authorization": f"Bearer {token}"}
                self.assertEqual(self.client.get(profile_url, headers=headers).status_code, 200)
                response = self.client.post(f"/api/v1/auth/{endpoint}", headers=headers)
                self.assertEqual(response.status_code, 204, response.text)
                self.assertEqual(self.client.get(profile_url, headers=headers).status_code, 401)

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
