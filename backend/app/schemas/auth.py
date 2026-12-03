from typing import Annotated, Literal

from pydantic import BaseModel, Field


class TelegramLoginDTO(BaseModel):
    telegram_id: Annotated[int, Field(gt=0, le=2**63 - 1, strict=True)]


class TokenDTO(BaseModel):
    access_token: str
    user_id: int
    token_type: Literal["bearer"] = "bearer"
