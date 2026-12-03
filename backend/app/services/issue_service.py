from sqlalchemy import ColumnElement, and_, or_
from sqlalchemy.orm import Session

from backend.app.core.exceptions import ForbiddenError, NotFoundError
from backend.app.models.booking import Booking
from backend.app.models.issue import Issue, IssueStatus, IssueTargetType
from backend.app.models.user import User
from backend.app.repositories.booking_repository import BookingRepository
from backend.app.repositories.issue_repository import IssueRepository
from backend.app.repositories.user_repository import UserRepository
from backend.app.repositories.washer_repository import WasherRepository
from backend.app.schemas.issue import IssueCreateDTO, IssueDTO, IssueListParams
from backend.app.schemas.pagination import PaginatedResponse
from backend.app.services.access_service import admin_dormitory_ids, is_admin


def _visible_in_dormitories(dormitory_ids: tuple[int, ...]) -> ColumnElement[bool]:
    washers_in_scope = WasherRepository.ids_in_dormitories(dormitory_ids)
    users_in_scope = UserRepository.ids_in_dormitories(dormitory_ids)
    bookings_in_scope = BookingRepository.matching_ids(
        or_(
            Booking.washer_id.in_(washers_in_scope),
            Booking.user_id.in_(users_in_scope),
        )
    )
    return or_(
        and_(
            Issue.target_type == IssueTargetType.WASHER,
            Issue.target_id.in_(washers_in_scope),
        ),
        and_(
            Issue.target_type == IssueTargetType.BOOKING,
            Issue.target_id.in_(bookings_in_scope),
        ),
        and_(
            Issue.target_type == IssueTargetType.USER,
            Issue.target_id.in_(users_in_scope),
        ),
    )


def _issue_filters(user: User) -> list[ColumnElement[bool]]:
    if is_admin(user):
        return []
    dormitory_ids = admin_dormitory_ids(user)
    if not dormitory_ids:
        raise ForbiddenError("Administrator access required")
    return [_visible_in_dormitories(dormitory_ids)]


def create_issue(
    db: Session,
    reporter: User,
    payload: IssueCreateDTO,
    *,
    issue_repo: IssueRepository,
    washer_repo: WasherRepository,
    booking_repo: BookingRepository,
    user_repo: UserRepository,
) -> Issue:
    match payload.target_type:
        case IssueTargetType.WASHER:
            target = washer_repo.get_by_id(payload.target_id)
        case IssueTargetType.BOOKING:
            target = booking_repo.get_by_id(payload.target_id)
        case IssueTargetType.USER:
            target = user_repo.get_by_id(payload.target_id)

    if target is None:
        raise NotFoundError("Issue target not found")

    issue = issue_repo.add(
        Issue(
            reporter_id=reporter.id,
            target_type=payload.target_type,
            target_id=payload.target_id,
            text=payload.text,
        )
    )
    db.commit()
    return issue


def list_issues(
    user: User, params: IssueListParams, *, issue_repo: IssueRepository
) -> PaginatedResponse[IssueDTO]:
    return _issue_page(issue_repo, params, _issue_filters(user))


def list_reported_issues(
    user: User, params: IssueListParams, *, issue_repo: IssueRepository
) -> PaginatedResponse[IssueDTO]:
    return _issue_page(issue_repo, params, [Issue.reporter_id == user.id])


def _issue_page(
    issue_repo: IssueRepository, params: IssueListParams, filters: list[ColumnElement[bool]],
) -> PaginatedResponse[IssueDTO]:
    if params.status is not None:
        filters.append(Issue.status == params.status)
    issues, total = issue_repo.list_page(
        filters=filters,
        offset=params.offset,
        limit=params.limit,
    )
    return PaginatedResponse[IssueDTO](
        items=[IssueDTO.model_validate(issue) for issue in issues],
        total=total,
        params=params,
    )


def get_issue(user: User, issue_id: int, *, issue_repo: IssueRepository) -> Issue:
    filters: list[ColumnElement[bool]] = []
    if not is_admin(user):
        dormitory_ids = admin_dormitory_ids(user)
        can_read: ColumnElement[bool] = Issue.reporter_id == user.id
        if dormitory_ids:
            can_read = or_(can_read, _visible_in_dormitories(dormitory_ids))
        filters.append(can_read)
    issue = issue_repo.get_by_id(issue_id, filters=filters)
    if issue is None:
        raise NotFoundError("Issue not found")
    return issue


def update_issue_status(
    db: Session,
    user: User,
    issue_id: int,
    status: IssueStatus,
    *,
    issue_repo: IssueRepository,
) -> Issue:
    filters = _issue_filters(user)
    issue = issue_repo.lock_by_id(issue_id)
    if issue is None:
        raise NotFoundError("Issue not found")
    if filters and not issue_repo.exists_by_id(issue_id, filters=filters):
        raise NotFoundError("Issue not found")
    issue.status = status
    db.commit()
    return issue
