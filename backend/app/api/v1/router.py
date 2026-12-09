from fastapi import APIRouter

from backend.app.api.v1.endpoints import (
    auth,
    bookings,
    dormitory,
    floor,
    issues,
    sensors,
    users,
    washer,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(bookings.router)
api_router.include_router(dormitory.router)
api_router.include_router(floor.router)
api_router.include_router(users.router)
api_router.include_router(issues.router)
api_router.include_router(sensors.router)
api_router.include_router(washer.router)
