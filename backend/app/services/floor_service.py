from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.exceptions import ConflictError, NotFoundError
from backend.app.models.floor import Floor
from backend.app.models.user import User
from backend.app.repositories.dormitory_repository import DormitoryRepository
from backend.app.repositories.floor_repository import FloorRepository
from backend.app.services.access_service import require_dormitory_admin
from backend.app.services.dormitory_service import get_dormitory


def get_floor(repo: FloorRepository, floor_id: int, *, with_washers: bool = True) -> Floor:
    floor = repo.get_by_id(floor_id, with_washers=with_washers)
    if floor is None:
        raise NotFoundError("Floor not found")
    return floor


def create_floor(
    db: Session,
    floors: FloorRepository,
    dormitories: DormitoryRepository,
    actor: User,
    dormitory_id: int,
    number: int,
) -> Floor:
    get_dormitory(dormitories, dormitory_id, with_floors=False)
    require_dormitory_admin(actor, dormitory_id)
    try:
        floor = floors.create(dormitory_id, number)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Floor number already exists in this dormitory") from exc
    return floor


def update_floor(
    db: Session, repo: FloorRepository, actor: User, floor_id: int, number: int
) -> Floor:
    floor = get_floor(repo, floor_id, with_washers=False)
    require_dormitory_admin(actor, floor.dormitory_id)
    floor.number = number
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Floor number already exists in this dormitory") from exc
    return floor
