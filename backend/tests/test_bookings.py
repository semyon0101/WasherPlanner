from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import patch

from httpx import Response

from backend.app.models import Booking, Dormitory, DormitoryAdmin, Floor, Washer
from backend.app.models.booking import BookingStatus
from backend.tests.support import ApiTestCase


class BookingTests(ApiTestCase):
    endpoint = "/api/v1/bookings"

    def setUp(self) -> None:
        super().setUp()
        self.owner_id, self.owner = self.login(101)
        self.other_id, self.other = self.login(102)
        self.admin_id, self.admin = self.login(103)
        self.start = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(hours=2)
        with self.session_factory.begin() as db:
            dorm = Dormitory(name="North", address="North Street", timezone="Europe/Moscow")
            other_dorm = Dormitory(name="South", address="South Street", timezone="UTC")
            floor = Floor(number=1, dormitory=dorm)
            other_floor = Floor(number=1, dormitory=other_dorm)
            washers = [
                Washer(name="North washer", floor=floor, is_running=True),
                Washer(name="Unavailable", floor=floor, is_available=False),
                Washer(name="South washer", floor=other_floor),
            ]
            db.add_all(washers)
            db.flush()
            db.add(DormitoryAdmin(user_id=self.admin_id, dormitory_id=dorm.id))
            self.dormitory_id = dorm.id
            self.washer_id, self.unavailable_id, self.other_washer_id = [w.id for w in washers]

    def reserve(
        self,
        start: datetime,
        end: datetime,
        *,
        headers: dict[str, str] | None = None,
        washer_id: int | None = None,
    ) -> Response:
        return self.client.post(
            self.endpoint,
            headers=headers or self.owner,
            json={
                "washer_id": washer_id or self.washer_id,
                "start_time": start.isoformat(),
                "end_time": end.isoformat(),
            },
        )

    def test_overlap_conflicts_but_adjacent_bookings_are_allowed(self) -> None:
        end = self.start + timedelta(hours=1)
        created = self.reserve(self.start, end)
        self.assertEqual(created.status_code, 201, created.text)
        data = created.json()
        self.assertEqual(data["user_id"], self.owner_id)
        self.assertEqual(data["status"], "ACTIVE")
        self.assertEqual(data["start_time"], self.start.isoformat().replace("+00:00", "Z"))

        conflict = self.reserve(self.start + timedelta(minutes=15), end, headers=self.other)
        self.assertEqual(conflict.status_code, 409)
        adjacent = self.reserve(end, end + timedelta(hours=1), headers=self.other)
        self.assertEqual(adjacent.status_code, 201, adjacent.text)
        response = self.client.get(f"{self.endpoint}/{data['id']}", headers=self.other)
        self.assertEqual(response.json(), data)

    def test_time_and_availability_checks(self) -> None:
        for start, duration, status in (
            (self.start, -30, 400),
            (self.start, 29, 400),
            (self.start, 181, 400),
            (self.start - timedelta(days=1), 30, 400),
            (self.start + timedelta(days=15), 30, 400),
            (self.start.replace(second=1), 30, 400),
            (self.start.replace(tzinfo=None), 30, 422),
        ):
            with self.subTest(start=start, duration=duration):
                result = self.reserve(start, start + timedelta(minutes=duration))
                self.assertEqual(result.status_code, status, result.text)

        unavailable = self.reserve(
            self.start, self.start + timedelta(minutes=30), washer_id=self.unavailable_id,
        )
        self.assertEqual(unavailable.status_code, 409)

    def test_future_quota_is_shared_across_washers(self) -> None:
        for n in range(3):
            start = self.start + timedelta(hours=n)
            result = self.reserve(start, start + timedelta(minutes=30))
            self.assertEqual(result.status_code, 201, result.text)

        result = self.reserve(
            self.start, self.start + timedelta(minutes=30), washer_id=self.other_washer_id,
        )
        self.assertEqual(result.status_code, 409)

    def test_cancellation_requires_ownership_or_dormitory_admin(self) -> None:
        end = self.start + timedelta(minutes=30)
        local = self.reserve(self.start, end).json()
        remote = self.reserve(self.start, end, washer_id=self.other_washer_id).json()

        for data, headers in ((local, self.other), (remote, self.admin)):
            response = self.client.delete(f"{self.endpoint}/{data['id']}", headers=headers)
            self.assertEqual(response.status_code, 403)

        for data, headers in ((local, self.admin), (remote, self.owner)):
            url = f"{self.endpoint}/{data['id']}"
            response = self.client.delete(url, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["status"], "CANCELLED")
            self.assertIsNotNone(response.json()["cancelled_at"])
            repeated = self.client.delete(url, headers=headers)
            self.assertEqual(repeated.status_code, 409)

        self.assertEqual(self.reserve(self.start, end).status_code, 201)

    def test_running_booking_can_be_cancelled_but_completed_cannot(self) -> None:
        now = datetime.now(UTC).replace(second=0, microsecond=0)
        with self.session_factory.begin() as db:
            completed = Booking(
                user_id=self.owner_id,
                washer_id=self.washer_id,
                start_time=now - timedelta(hours=2),
                end_time=now - timedelta(hours=1),
            )
            running = Booking(
                user_id=self.owner_id,
                washer_id=self.washer_id,
                start_time=now - timedelta(minutes=10),
                end_time=now + timedelta(minutes=30),
            )
            db.add_all([completed, running])
            db.flush()
            completed_url = f"{self.endpoint}/{completed.id}"
            running_url = f"{self.endpoint}/{running.id}"

        self.assertTrue(self.client.get(completed_url, headers=self.owner).json()["is_completed"])
        self.assertEqual(self.client.delete(completed_url, headers=self.owner).status_code, 409)
        cancelled = self.client.delete(running_url, headers=self.owner)
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        self.assertEqual(cancelled.json()["status"], "CANCELLED")
        self.assertFalse(cancelled.json()["is_completed"])

    def test_filters_use_local_day_and_apply_pagination(self) -> None:
        moscow = timezone(timedelta(hours=3))
        midnight = (self.start + timedelta(days=1)).astimezone(moscow).replace(hour=0, minute=0)
        start = midnight - timedelta(minutes=30)
        self.assertEqual(self.reserve(start, midnight + timedelta(minutes=30)).status_code, 201)
        self.assertEqual(self.reserve(
            midnight + timedelta(hours=1), midnight + timedelta(hours=2), headers=self.other,
        ).status_code, 201)
        response = self.client.get(
            self.endpoint,
            headers=self.other,
            params={"washer_id": self.washer_id, "date": midnight.date().isoformat(), "page_size": 1},
        )
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["total_pages"], 2)
        self.assertEqual(data["items"][0]["user_id"], self.owner_id)

        filtered = self.client.get(
            self.endpoint, headers=self.owner, params={"user_id": self.owner_id, "hours": 1},
        )
        self.assertEqual(filtered.json()["total"], 0)

    def test_day_filter_requires_washer_and_invalid_timezone_has_error_response(self) -> None:
        params = {"date": self.start.date().isoformat()}
        response = self.client.get(self.endpoint, headers=self.owner, params=params)
        self.assertEqual(response.status_code, 400, response.text)

        with self.session_factory.begin() as db:
            db.get(Washer, self.washer_id).floor.dormitory.timezone = "MSK"
        response = self.client.get(
            self.endpoint, headers=self.owner, params=params | {"washer_id": self.washer_id},
        )
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {"detail": "Washer dormitory has an invalid time zone"})

    def test_reminder_filter_omits_cancelled_bookings(self) -> None:
        end = self.start + timedelta(hours=1)
        created = self.reserve(self.start, end).json()
        self.client.delete(f"{self.endpoint}/{created['id']}", headers=self.owner)
        active = self.reserve(self.start, end, headers=self.other).json()
        response = self.client.get(self.endpoint, params={"hours": 3}, headers=self.other)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([row["id"] for row in response.json()["items"]], [active["id"]])

    def test_my_bookings_use_the_authenticated_user(self) -> None:
        end = self.start + timedelta(minutes=30)
        mine = self.reserve(self.start, end).json()
        self.assertEqual(
            self.reserve(end, end + timedelta(minutes=30), headers=self.other).status_code,
            201,
        )
        response = self.client.get(f"{self.endpoint}/me", headers=self.owner)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 1)
        self.assertEqual(response.json()["items"], [mine])
        override = self.client.get(
            f"{self.endpoint}/me", headers=self.owner, params={"user_id": self.other_id}
        )
        self.assertEqual(override.status_code, 422, override.text)

    def test_booking_filters_combine_dormitory_and_status(self) -> None:
        end = self.start + timedelta(minutes=30)
        cancelled = self.reserve(self.start, end).json()
        self.assertEqual(
            self.client.delete(f"{self.endpoint}/{cancelled['id']}", headers=self.owner).status_code,
            200,
        )
        self.assertEqual(self.reserve(self.start, end).status_code, 201)
        remote = self.reserve(self.start, end, washer_id=self.other_washer_id)
        self.assertEqual(remote.status_code, 201, remote.text)
        self.assertEqual(
            self.client.delete(
                f"{self.endpoint}/{remote.json()['id']}", headers=self.owner
            ).status_code,
            200,
        )
        for endpoint in (self.endpoint, f"{self.endpoint}/me"):
            result = self.client.get(
                endpoint,
                headers=self.owner,
                params={"dormitory_id": self.dormitory_id, "status": "CANCELLED"},
            )
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["total"], 1)
            self.assertEqual(result.json()["items"][0]["id"], cancelled["id"])

    def test_availability_uses_local_day_and_ignores_cancelled_bookings(self) -> None:
        midnight = datetime(2030, 3, 10, 21, tzinfo=UTC)
        intervals = (
            (midnight - timedelta(minutes=30), midnight + timedelta(minutes=30), BookingStatus.ACTIVE),
            (midnight + timedelta(hours=1), midnight + timedelta(hours=2), BookingStatus.CANCELLED),
            (midnight + timedelta(hours=22), midnight + timedelta(days=1, minutes=30), BookingStatus.ACTIVE),
        )
        with self.session_factory.begin() as db:
            db.add_all(
                [
                    Booking(
                        user_id=self.owner_id,
                        washer_id=self.washer_id,
                        start_time=start,
                        end_time=end,
                        status=status,
                    )
                    for start, end, status in intervals
                ]
            )

        with patch("backend.app.services.booking_service.datetime", wraps=datetime) as clock:
            clock.now.return_value = midnight - timedelta(days=1)
            response = self.client.get(
                f"/api/v1/washers/{self.washer_id}/availability",
                headers=self.owner,
                params={"date": "2030-03-11"},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["timezone"], "Europe/Moscow")
        self.assertEqual(
            response.json()["windows"],
            [{"start_time": "2030-03-10T21:30:00Z", "end_time": "2030-03-11T19:00:00Z"}],
        )

    def test_availability_horizon_limits_the_start_and_allows_ending_after_it(self) -> None:
        with patch("backend.app.services.booking_service.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2030, 3, 11, 12, 0, 15, tzinfo=UTC)
            url = f"/api/v1/washers/{self.washer_id}/availability"
            for requested_date, latest_start, windows in (
                (
                    "2030-03-11",
                    "2030-03-11T20:59:00Z",
                    [{"start_time": "2030-03-11T12:01:00Z", "end_time": "2030-03-11T23:59:00Z"}],
                ),
                (
                    "2030-03-25",
                    "2030-03-25T12:00:00Z",
                    [{"start_time": "2030-03-24T21:00:00Z", "end_time": "2030-03-25T15:00:00Z"}],
                ),
                ("2030-03-26", None, []),
            ):
                with self.subTest(date=requested_date):
                    response = self.client.get(url, headers=self.owner, params={"date": requested_date})
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()["latest_start"], latest_start)
                    self.assertEqual(response.json()["windows"], windows)
            disabled = self.client.get(
                f"/api/v1/washers/{self.unavailable_id}/availability",
                headers=self.owner,
                params={"date": "2030-03-11"},
            )
            self.assertEqual(disabled.status_code, 200, disabled.text)
            self.assertEqual(disabled.json()["windows"], [])
