from unittest.mock import patch

from backend.app.models.dormitory import Dormitory
from backend.app.models.floor import Floor
from backend.app.models.user import Admin, User
from backend.tests.support import ApiTestCase


class UserManagementTests(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin_id, self.admin_headers = self.login(201)
        self.manager_id, self.manager_headers = self.login(202)
        self.resident_id, self.resident_headers = self.login(203)
        self.other_id, self.other_headers = self.login(204)
        with self.session_factory() as db:
            floors = [
                Floor(number=1, dormitory=Dormitory(name=name, address=name, timezone="UTC"))
                for name in ("First", "Second")
            ]
            db.add_all(floors)
            db.flush()
            self.first_id, self.second_id = (floor.dormitory_id for floor in floors)
            resident = db.get_one(User, self.resident_id)
            outsider = db.get_one(User, self.other_id)
            resident.floor_id = floors[0].id
            outsider.floor_id = floors[1].id
            db.add(Admin(user_id=self.admin_id))
            db.commit()

    def test_operator_can_bootstrap_an_existing_account(self) -> None:
        from backend.app.cli import main

        with patch("backend.app.cli.get_session_factory", return_value=self.session_factory):
            for _ in range(2):
                self.assertEqual(main(["grant-admin", str(self.other_id)]), 0)
        profile = self.client.get("/api/v1/users/me", headers=self.other_headers).json()
        self.assertTrue(profile["is_admin"])

    def assign_manager(self):
        return self.client.request(
            "PUT",
            f"/api/v1/users/{self.manager_id}/dormitory-admin/{self.first_id}",
            headers=self.admin_headers,
        )

    def test_manager_grants_are_idempotent_and_revoke_with_same_token(self) -> None:
        profile = "/api/v1/users/me"
        grant_url = f"/api/v1/users/{self.manager_id}/dormitory-admin/{self.first_id}"
        self.assertEqual(
            self.client.request("PUT", grant_url, headers=self.manager_headers).status_code, 403
        )
        for _ in range(2):
            self.assertEqual(self.assign_manager().status_code, 204)
        me = self.client.get(profile, headers=self.manager_headers).json()
        self.assertFalse(me["is_admin"])
        self.assertEqual(me["admin_dormitory_ids"], [self.first_id])
        for _ in range(2):
            self.assertEqual(self.client.delete(grant_url, headers=self.admin_headers).status_code, 204)
        self.assertEqual(
            self.client.get(profile, headers=self.manager_headers).json()["admin_dormitory_ids"], []
        )

    def test_system_admin_can_have_dormitory_roles_and_revoke_another_admin(self) -> None:
        admin_url = f"/api/v1/users/{self.manager_id}/admin"
        self.assertEqual(
            self.client.delete(f"/api/v1/users/{self.admin_id}/admin", headers=self.admin_headers)
            .status_code, 409
        )
        self.assertEqual(self.assign_manager().status_code, 204)
        for _ in range(2):
            self.assertEqual(
                self.client.request("PUT", admin_url, headers=self.admin_headers).status_code, 204
            )
        roles = self.client.get(
            f"/api/v1/users/{self.manager_id}/roles", headers=self.admin_headers
        )
        self.assertEqual(roles.json(), {
            "is_admin": True, "admin_dormitory_ids": [self.first_id],
        })
        directory = self.client.get(
            "/api/v1/users", params={"dormitory_id": self.second_id}, headers=self.manager_headers
        )
        self.assertEqual([u["id"] for u in directory.json()["items"]], [self.other_id])
        self.assertEqual(self.client.delete(admin_url, headers=self.admin_headers).status_code, 204)
        roles = self.client.get("/api/v1/users/me", headers=self.manager_headers).json()
        self.assertFalse(roles["is_admin"])
        self.assertEqual(roles["admin_dormitory_ids"], [self.first_id])

    def test_directory_checks_scope_before_exposing_private_profiles(self) -> None:
        url = "/api/v1/users"
        self.assertEqual(self.assign_manager().status_code, 204)
        self.assertEqual(self.client.get(url, headers=self.resident_headers).status_code, 403)
        result = self.client.get(url, headers=self.manager_headers)
        self.assertEqual(result.status_code, 200)
        self.assertEqual([(item["id"], item["telegram_id"]) for item in result.json()["items"]],
                         [(self.resident_id, 203)])
        self.assertEqual(
            self.client.get(url, params={"dormitory_id": self.second_id}, headers=self.manager_headers)
            .status_code, 403
        )
        self.assertEqual(
            self.client.get(url, params={"telegram_id": 204}, headers=self.manager_headers)
            .json()["total"], 0
        )
        staff = self.client.get(
            url, params={"managed_dormitory_id": self.first_id}, headers=self.manager_headers
        )
        self.assertEqual([item["id"] for item in staff.json()["items"]], [self.manager_id])

    def test_resident_can_clear_floor(self) -> None:
        url = "/api/v1/users/me/floor"
        self.assertEqual(self.client.patch(url, json={}, headers=self.resident_headers).status_code, 422)
        result = self.client.patch(url, json={"floor_id": None}, headers=self.resident_headers)
        self.assertEqual(result.status_code, 200)
        self.assertIsNone(self.client.get("/api/v1/users/me", headers=self.resident_headers).json()["floor_id"])

    def test_directory_keeps_out_of_scope_staff_telegram_id_private(self) -> None:
        self.assertEqual(self.assign_manager().status_code, 204)
        assigned = self.client.request(
            "PUT",
            f"/api/v1/users/{self.other_id}/dormitory-admin/{self.first_id}",
            headers=self.admin_headers,
        )
        self.assertEqual(assigned.status_code, 204)
        url = "/api/v1/users"
        filters = {"managed_dormitory_id": self.first_id}
        staff = self.client.get(url, params=filters, headers=self.manager_headers)
        profiles = {item["id"]: item for item in staff.json()["items"]}
        self.assertIn(self.other_id, profiles)
        self.assertNotIn("telegram_id", profiles[self.other_id])
        result = self.client.get(
            url, params={**filters, "telegram_id": 204}, headers=self.manager_headers,
        )
        self.assertEqual(result.json()["total"], 0)
