from collections.abc import Sequence

from sqlalchemy.orm import Session

from backend.app.core.exceptions import NotFoundError
from backend.app.models.dormitory import Dormitory
from backend.app.models.user import User
from backend.app.repositories.dormitory_repository import DormitoryRepository
from backend.app.schemas.dormitory import DormitoryCreate, DormitoryUpdate
from backend.app.services.access_service import require_admin


def list_dormitories(repo: DormitoryRepository) -> Sequence[Dormitory]:
    return repo.list_all()


def get_dormitory(
    repo: DormitoryRepository, dormitory_id: int, *, with_floors: bool = True
) -> Dormitory:
    dormitory = repo.get_by_id(dormitory_id, with_floors=with_floors)
    if dormitory is None:
        raise NotFoundError("Dormitory not found")
    return dormitory


def create_dormitory(
    db: Session, repo: DormitoryRepository, actor: User, payload: DormitoryCreate
) -> Dormitory:
    require_admin(actor)
    dormitory = repo.create(payload.name, payload.address, payload.timezone)
    db.commit()
    return dormitory


def update_dormitory(
    db: Session, repo: DormitoryRepository, actor: User, dormitory_id: int, payload: DormitoryUpdate
) -> Dormitory:
    require_admin(actor)
    dormitory = get_dormitory(repo, dormitory_id, with_floors=False)
    if "name" in payload:
        dormitory.name = payload["name"]
    if "address" in payload:
        dormitory.address = payload["address"]
    if "timezone" in payload:
        dormitory.timezone = payload["timezone"]
    db.commit()
    return dormitory
