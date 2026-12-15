from datetime import UTC, datetime
from typing import Annotated

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    StringConstraints,
    computed_field,
    field_validator,
    with_config,
)
from typing_extensions import TypedDict

from backend.app.models.washer import WasherOperatingStatus
from backend.app.services.sensor_service import is_sensor_data_stale


WasherName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255, pattern=r"^[^\x00]*$")
]
WasherDescription = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=4000, pattern=r"^[^\x00]*$")
]
SensorDeviceId = Annotated[
    str, StringConstraints(to_lower=True, pattern=r"^[0-9A-Fa-f]{12}$")
]


class WasherCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: WasherName
    description: WasherDescription | None = None
    is_available: bool = True


@with_config(ConfigDict(extra="forbid"))
class WasherUpdate(TypedDict, total=False):
    name: WasherName
    description: WasherDescription | None
    is_available: bool
    device_id: SensorDeviceId | None


class SensorReading(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operating_status: WasherOperatingStatus
    measured_at: AwareDatetime

    @field_validator("measured_at", mode="before")
    @classmethod
    def normalize_measurement_time(cls, value: object) -> datetime:
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise ValueError("Measurement time must include a UTC offset")
        try:
            return value.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("Measurement time is outside the supported UTC range") from exc


class WasherSensorBindingDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    device_id: str | None


class WasherDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    floor_id: int
    is_available: bool
    operating_status: WasherOperatingStatus
    running_updated_at: datetime | None

    @field_validator("running_updated_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @computed_field
    @property
    def sensor_data_stale(self) -> bool:
        return is_sensor_data_stale(self.running_updated_at)
