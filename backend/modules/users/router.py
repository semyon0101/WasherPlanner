from typing import Annotated

from fastapi import APIRouter, Depends

from backend.modules.users.dependencies import get_current_user
from backend.modules.users.models import User
from backend.modules.users.schemas import UserSecureDTO

router = APIRouter(prefix="/users")


@router.get("/me", response_model=UserSecureDTO)
def users_me(user: Annotated[User, Depends(get_current_user)]):
    return UserSecureDTO()
