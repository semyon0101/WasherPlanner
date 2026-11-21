from fastapi import FastAPI

from backend.app.api.v1.router import api_router

app = FastAPI(title="WasherPlanner")
app.include_router(api_router)
