from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from backend.app.api.v1.router import api_router
from backend.app.core.exceptions import (
    ApplicationError,
    BadRequestError,
    ConfigurationError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)

ERROR_STATUS = {
    BadRequestError: status.HTTP_400_BAD_REQUEST,
    ConfigurationError: status.HTTP_500_INTERNAL_SERVER_ERROR,
    ConflictError: status.HTTP_409_CONFLICT,
    ForbiddenError: status.HTTP_403_FORBIDDEN,
    NotFoundError: status.HTTP_404_NOT_FOUND,
}

app = FastAPI(title="WasherPlanner")
app.include_router(api_router)


@app.exception_handler(ApplicationError)
async def handle_application_error(_request: Request, exc: ApplicationError) -> JSONResponse:
    return JSONResponse(status_code=ERROR_STATUS[type(exc)], content={"detail": str(exc)})
