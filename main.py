from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

import tick_orchestrator
from admin_election_engine import admin_election_router
from demo_database import prepare_database
from dilemma_resolver import dilemma_router
from progression_engine import progression_router
from province_engine import province_router
from tick_orchestrator import router as tick_router
from world_onboarding_api import onboarding_router
from ws_broadcaster import ws_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    prepare_database(tick_orchestrator.db_engine)
    yield


app = FastAPI(title="GREY ZONE: EARTH 2027", version="2.3.0", lifespan=lifespan)
app.include_router(progression_router)
app.include_router(province_router)
app.include_router(admin_election_router)
app.include_router(onboarding_router)
app.include_router(tick_router)
app.include_router(ws_router)
app.include_router(dilemma_router)

FRONTEND_INDEX = Path(__file__).parent / "frontend" / "index.html"

@app.get("/", include_in_schema=False)
def serve_frontend() -> FileResponse:
    return FileResponse(FRONTEND_INDEX)
