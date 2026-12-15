from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.exceptions import ConflictError, NotFoundError
from backend.app.models.user import User
from backend.app.models.washer import Washer, WasherOperatingStatus
from backend.app.repositories.floor_repository import FloorRepository
from backend.app.repositories.washer_repository import WasherRepository
from backend.app.schemas.washer import WasherCreate, WasherUpdate
from backend.app.services.access_service import require_dormitory_admin
from backend.app.services.floor_service import get_floor


def get_washer(repo: WasherRepository, washer_id: int) -> Washer:
    washer = repo.get_by_id(washer_id)
    if washer is None:
        raise NotFoundError("Washer not found")
    return washer


def get_managed_washer(repo: WasherRepository, actor: User, washer_id: int) -> Washer:
    washer = get_washer(repo, washer_id)
    require_dormitory_admin(actor, washer.floor.dormitory_id)
    return washer


def create_washer(
    db: Session,
    washers: WasherRepository,
    floors: FloorRepository,
    actor: User,
    floor_id: int,
    payload: WasherCreate,
) -> Washer:
    floor = get_floor(floors, floor_id, with_washers=False)
    require_dormitory_admin(actor, floor.dormitory_id)
    washer = washers.create(floor_id, payload.name, payload.description, payload.is_available)
    db.commit()
    return washer


def update_washer(
    db: Session, repo: WasherRepository, actor: User, washer_id: int, payload: WasherUpdate
) -> Washer:
    washer = repo.lock_by_id(washer_id)
    if washer is None:
        raise NotFoundError("Washer not found")
    require_dormitory_admin(actor, washer.floor.dormitory_id)
    if "name" in payload:
        washer.name = payload["name"]
    if "description" in payload:
        washer.description = payload["description"]
    if "is_available" in payload:
        washer.is_available = payload["is_available"]
    if "device_id" in payload and payload["device_id"] != washer.device_id:
        washer.device_id = payload["device_id"]
        washer.operating_status = WasherOperatingStatus.IDLE
        washer.running_updated_at = None
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Sensor device ID is already assigned to a washer") from exc
    return washer
