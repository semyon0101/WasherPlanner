from typing import Annotated

from fastapi import APIRouter, Depends

from backend.app.api.dependencies import get_user_by_id, verificate_current_user
from backend.app.models.user import User
from backend.app.schemas.user import UserDTO, UserFloorUpdateDTO, UserSecureDTO

router = APIRouter(prefix="/users")


@router.get("/me", response_model=UserSecureDTO)
def users_me(user: Annotated[User, Depends(verificate_current_user)]):
    return user


@router.patch("/me/floor", response_model=UserSecureDTO)
def users_change_floor(
    user: Annotated[User, Depends(verificate_current_user)],
    payload: UserFloorUpdateDTO,
):
    return user


@router.get(
    "/{user_id}",
    response_model=UserDTO,
    dependencies=[Depends(verificate_current_user)],
)
def read_user(user: Annotated[User, Depends(get_user_by_id)]):
    return user
