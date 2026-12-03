from typing import Annotated

from fastapi import APIRouter, Path, Query, status

from backend.app.api.dependencies import (
    BookingRepo,
    CurrentUser,
    DbSession,
    IssueRepo,
    UserRepo,
    WasherRepo,
)
from backend.app.models.issue import Issue
from backend.app.schemas.issue import (
    IssueCreateDTO,
    IssueDTO,
    IssueListParams,
    IssueStatusUpdateDTO,
)
from backend.app.schemas.pagination import PaginatedResponse
from backend.app.services import issue_service

router = APIRouter(prefix="/issues")
IssueId = Annotated[int, Path(gt=0, le=2**31 - 1)]


@router.post("", response_model=IssueDTO, status_code=status.HTTP_201_CREATED)
def create_issue(
    payload: IssueCreateDTO,
    db: DbSession,
    user: CurrentUser,
    issue_repo: IssueRepo,
    washer_repo: WasherRepo,
    booking_repo: BookingRepo,
    user_repo: UserRepo,
) -> Issue:
    return issue_service.create_issue(
        db,
        user,
        payload,
        issue_repo=issue_repo,
        washer_repo=washer_repo,
        booking_repo=booking_repo,
        user_repo=user_repo,
    )


@router.get("", response_model=PaginatedResponse[IssueDTO])
def list_issues(
    params: Annotated[IssueListParams, Query()],
    user: CurrentUser,
    issue_repo: IssueRepo,
) -> PaginatedResponse[IssueDTO]:
    return issue_service.list_issues(user, params, issue_repo=issue_repo)


@router.get("/me", response_model=PaginatedResponse[IssueDTO])
def list_my_issues(
    params: Annotated[IssueListParams, Query()],
    user: CurrentUser,
    issue_repo: IssueRepo,
) -> PaginatedResponse[IssueDTO]:
    return issue_service.list_reported_issues(user, params, issue_repo=issue_repo)


@router.get("/{issue_id}", response_model=IssueDTO)
def get_issue(issue_id: IssueId, user: CurrentUser, issue_repo: IssueRepo) -> Issue:
    return issue_service.get_issue(user, issue_id, issue_repo=issue_repo)


@router.patch("/{issue_id}/status", response_model=IssueDTO)
def update_issue_status(
    issue_id: IssueId,
    payload: IssueStatusUpdateDTO,
    db: DbSession,
    user: CurrentUser,
    issue_repo: IssueRepo,
) -> Issue:
    return issue_service.update_issue_status(
        db, user, issue_id, payload.status, issue_repo=issue_repo
    )
