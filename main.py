from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from admin_election_engine import admin_election_router
from dilemma_resolver import dilemma_router
from progression_engine import progression_router
from province_engine import province_router
from tick_orchestrator import router as tick_router
from ws_broadcaster import ws_router
from world_onboarding_api import onboarding_router

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_INDEX = BASE_DIR / "frontend" / "index.html"

app = FastAPI(
    title="GREY ZONE: EARTH 2027",
    version="2.3.0",
    description="3계층 세계 초기화, 거시·인구·정치·AI·가문 시뮬레이션, 실시간 WebSocket 및 3D 지구본 통합 서버",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(onboarding_router)
app.include_router(tick_router)
app.include_router(ws_router)
app.include_router(dilemma_router)
app.include_router(progression_router)
app.include_router(province_router)
app.include_router(admin_election_router)


@app.get("/health", tags=["System"])
def health_check() -> Dict[str, Any]:
    return {
        "status": "ok",
        "project": "GREY ZONE: EARTH 2027",
        "version": "2.3.0",
        "frontend_present": FRONTEND_INDEX.exists(),
    }


@app.get("/", include_in_schema=False)
def index() -> FileResponse | JSONResponse:
    if FRONTEND_INDEX.exists():
        return FileResponse(FRONTEND_INDEX)
    return JSONResponse(
        status_code=404,
        content={"detail": "frontend/index.html 파일을 찾을 수 없습니다."},
    )
