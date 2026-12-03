import math
from collections.abc import Sequence
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, computed_field

T = TypeVar("T")


class PaginationParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1, le=2**31 - 1, description="Page number")
    page_size: int = Field(default=10, ge=1, le=100, description="Items per page")

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    @property
    def limit(self) -> int:
        return self.page_size


class PaginatedResponse(BaseModel, Generic[T]):
    model_config = ConfigDict(extra="forbid")

    items: Sequence[T]
    total: int
    page: int
    page_size: int

    def __init__(
        self,
        items: Sequence[T],
        total: int,
        params: PaginationParams,
    ) -> None:
        super().__init__(
            items=items,
            total=total,
            page=params.page,
            page_size=params.page_size,
        )

    @computed_field
    @property
    def total_pages(self) -> int:
        if self.total == 0:
            return 1
        return math.ceil(self.total / self.page_size)
