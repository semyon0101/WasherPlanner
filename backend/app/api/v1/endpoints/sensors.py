from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from fastapi.security import APIKeyHeader

from backend.app.api.dependencies import DbSession, WasherRepo
from backend.app.core.security import is_valid_esp_api_key
from backend.app.schemas.washer import SensorDeviceId, SensorReading
from backend.app.services.sensor_service import record_sensor_reading


router = APIRouter(prefix="/sensors", tags=["sensors"])
esp_api_key_header = APIKeyHeader(
    name="X-ESP-Api-Key", scheme_name="ESPApiKey", auto_error=False,
)


def authenticate_esp(provided_key: Annotated[str | None, Depends(esp_api_key_header)]) -> None:
    if not is_valid_esp_api_key(provided_key):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid ESP API key")


@router.post(
    "/{device_id}/readings",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(authenticate_esp)],
)
def post_reading(
    device_id: Annotated[SensorDeviceId, Path()],
    payload: SensorReading,
    db: DbSession,
    washers: WasherRepo,
) -> None:
    record_sensor_reading(db, washers, device_id, payload.operating_status, payload.measured_at)
