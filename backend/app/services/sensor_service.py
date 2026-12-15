from datetime import UTC, datetime

from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.exceptions import BadRequestError, NotFoundError
from backend.app.models.washer import WasherOperatingStatus
from backend.app.repositories.washer_repository import WasherRepository


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def is_sensor_data_stale(updated_at: datetime | None) -> bool:
    if updated_at is None:
        return True
    elapsed_seconds = (datetime.now(UTC) - _as_utc(updated_at)).total_seconds()
    return elapsed_seconds >= get_settings().WASHER_SENSOR_STALE_AFTER_SECONDS


def record_sensor_reading(
    db: Session,
    washers: WasherRepository,
    device_id: str,
    operating_status: WasherOperatingStatus,
    measured_at: datetime,
) -> None:
    if measured_at > datetime.now(UTC):
        raise BadRequestError("Measurement time cannot be in the future")
    washer = washers.lock_by_device_id(device_id)
    if washer is None:
        raise NotFoundError("Sensor is not assigned to a washer")
    if washer.running_updated_at is not None and measured_at <= _as_utc(washer.running_updated_at):
        return
    washer.operating_status = operating_status
    washer.running_updated_at = measured_at
    db.commit()
