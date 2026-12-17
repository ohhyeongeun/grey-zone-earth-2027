from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Engine, text
from starlette.concurrency import run_in_threadpool

import tick_orchestrator
from snapshot_initializer import new_id
from ws_broadcaster import WorldConnectionManager, get_ws_manager

# =============================================================================
# 1. 대한민국 17개 시·도 및 주요국 대표 ADM1 시드 샘플
# =============================================================================

SAMPLE_ADM1_PROVINCES = [
    # 대한민국 주요 시·도 (17개 중 대표 6개 예시 — 실제 배포 시 Natural Earth 10m ADM1로 전체 적재)
    ("KOR-11", "KOR", "KR-11", "Seoul", "서울특별시", 37.56, 126.97, 0.18, 0.23, ["CAPITAL", "FINANCE", "AI_HUB"], ["KOR-41", "KOR-28"]),
    ("KOR-41", "KOR", "KR-41", "Gyeonggi", "경기도", 37.27, 127.01, 0.26, 0.25, ["SEMICONDUCTOR", "MANUFACTURING"], ["KOR-11", "KOR-28", "KOR-42", "KOR-43", "KOR-44"]),
    ("KOR-28", "KOR", "KR-28", "Incheon", "인천광역시", 37.45, 126.70, 0.06, 0.05, ["PORT", "AIRPORT", "BIO"], ["KOR-11", "KOR-41"]),
    ("KOR-26", "KOR", "KR-26", "Busan", "부산광역시", 35.18, 129.07, 0.06, 0.05, ["PORT", "LOGISTICS", "SHIPBUILDING"], ["KOR-48"]),
    ("KOR-43", "KOR", "KR-43", "Chungbuk", "충청북도", 36.64, 127.49, 0.03, 0.04, ["SEMICONDUCTOR", "BIO", "INLAND_HUB"], ["KOR-41", "KOR-44", "KOR-30"]),
    ("KOR-30", "KOR", "KR-30", "Daejeon", "대전광역시", 36.35, 127.38, 0.03, 0.03, ["R_AND_D", "DEFENSE_LAB"], ["KOR-43", "KOR-44"]),
    # 미국 대표 주(State) 예시
    ("USA-CA", "USA", "US-CA", "California", "캘리포니아주", 36.77, -119.41, 0.12, 0.14, ["AI_HUB", "PORT", "TECH"], ["USA-NV", "USA-AZ"]),
    ("USA-TX", "USA", "US-TX", "Texas", "텍사스주", 31.96, -99.90, 0.09, 0.09, ["ENERGY", "SEMICONDUCTOR", "PORT"], ["USA-NM", "USA-LA"]),
    ("USA-NY", "USA", "US-NY", "New York", "뉴욕주", 40.71, -74.00, 0.06, 0.08, ["FINANCE", "PORT"], ["USA-NJ", "USA-PA"]),
]


# =============================================================================
# 2. 프로빈스 점령 · 저항 · 할양 계산 엔진
# =============================================================================

@dataclass(frozen=True)
class OccupationStepResult:
    province_id: str
    province_name_ko: str
    owner_country_id: str
    controller_country_id: str
    occupation_status: str
    capture_progress: float
    infra_integrity: float
    captured_this_step: bool


class ProvinceEngine:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def advance_occupation(
        self,
        world_id: str,
        province_id: str,
        attacker_country_id: str,
        offensive_power: float = 25.0,
    ) -> OccupationStepResult:
        """
        국지전(escalation_stage >= 4) 상태에서 특정 시·도 프로빈스 점령전 진행.
        - 요새화(fortification_level)와 방어국 전략 역량에 따라 점령 속도 감쇠
        - 전투 시 프로빈스 인프라(infra_integrity) 피해 발생
        - capture_progress >= 100 도달 시 controller_country_id 탈취 및 경제·전력 이관
        """
        with self.engine.begin() as conn:
            row = conn.execute(
                text("""
                    SELECT sp.*, rp.name_ko, rp.base_gdp_share, w.current_date
                    FROM sim_provinces sp
                    JOIN rw_provinces rp ON rp.province_id = sp.province_id
                    JOIN sim_worlds w ON w.world_id = sp.world_id
                    WHERE sp.world_id = :wid AND sp.province_id = :pid
                """),
                {"wid": world_id, "pid": province_id},
            ).mappings().first()

            if not row:
                raise HTTPException(status_code=404, detail=f"프로빈스를 찾을 수 없습니다: {province_id}")

            defender_id = row["controller_country_id"]
            if attacker_country_id == defender_id:
                raise HTTPException(status_code=400, detail="이미 통제 중인 프로빈스입니다.")

            # 양국 간 위기 단계가 4단계(국지전) 이상인지 검증
            ca, cb = sorted([attacker_country_id, defender_id])
            stage = conn.execute(
                text("""
                    SELECT escalation_stage FROM sim_bilateral_relations
                    WHERE world_id = :wid AND country_a = :ca AND country_b = :cb
                """),
                {"wid": world_id, "ca": ca, "cb": cb},
            ).scalar()
            if stage is None or int(stage) < 4:
                raise HTTPException(
                    status_code=403,
                    detail="프로빈스 점령전은 위기 고조 사다리 4단계(국지전) 이상에서만 개시할 수 있습니다.",
                )

            # 점령 진행도 및 전투 인프라 피해 계산
            fort = float(row["fortification_level"])
            defense_factor = 1.0 + (fort / 100.0) * 1.2
            delta_prog = max(5.0, offensive_power / defense_factor)
            new_prog = min(100.0, float(row["capture_progress"]) + delta_prog)
            new_infra = max(15.0, float(row["infra_integrity"]) - delta_prog * 0.35)

            captured = False
            new_controller = defender_id
            new_status = "CONTESTED"
            new_resist = float(row["resistance_level"])
            new_comply = float(row["compliance_level"])

            if new_prog >= 100.0:
                captured = True
                new_controller = attacker_country_id
                cores = json.loads(row["core_countries_json"] or "[]")
                is_core = attacker_country_id in cores
                new_status = "PEACE" if attacker_country_id == row["owner_country_id"] else "OCCUPIED"
                new_resist = 5.0 if is_core else 45.0
                new_comply = 95.0 if is_core else 20.0
                new_prog = 0.0 if new_status == "PEACE" else 100.0

                # 탈취 시 전력망·경제력 일부를 통제국으로 실시간 이관
                gw = float(row["power_grid_gw"]) * (new_infra / 100.0)
                conn.execute(
                    text("""
                        UPDATE sim_countries
                        SET power_grid_spare_gw = MAX(0.0, power_grid_spare_gw - :gw)
                        WHERE world_id = :wid AND country_id = :def_id
                    """),
                    {"gw": gw, "wid": world_id, "def_id": defender_id},
                )
                conn.execute(
                    text("""
                        UPDATE sim_countries
                        SET power_grid_spare_gw = power_grid_spare_gw + :gw
                        WHERE world_id = :wid AND country_id = :att_id
                    """),
                    {"gw": gw * (new_comply / 100.0), "wid": world_id, "att_id": attacker_country_id},
                )

                # 연대기 기록
                conn.execute(
                    text("""
                        INSERT INTO sim_chronicle_events
                        (chronicle_id, world_id, game_date, event_type, headline, actor_ids_json, impact_summary_json)
                        VALUES (:cid, :wid, :gdate, 'CRISIS', :hl, :actors, :imp)
                    """),
                    {
                        "cid": new_id("chr"), "wid": world_id, "gdate": row["current_date"],
                        "hl": f"[{attacker_country_id}] {row['name_ko']}({province_id}) 점령 — 통제권 이전",
                        "actors": json.dumps([attacker_country_id, defender_id, province_id]),
                        "imp": json.dumps({"infra_integrity": round(new_infra, 1), "resistance": new_resist}),
                    },
                )

            conn.execute(
                text("""
                    UPDATE sim_provinces
                    SET controller_country_id = :ctrl,
                        occupation_status = :st,
                        capture_progress = :prog,
                        attacker_country_id = :att,
                        resistance_level = :res,
                        compliance_level = :comp,
                        infra_integrity = :infra
                    WHERE world_id = :wid AND province_id = :pid
                """),
                {
                    "ctrl": new_controller, "st": new_status, "prog": round(new_prog, 1),
                    "att": None if captured else attacker_country_id,
                    "res": round(new_resist, 1), "comp": round(new_comply, 1),
                    "infra": round(new_infra, 1), "wid": world_id, "pid": province_id,
                },
            )

            return OccupationStepResult(
                province_id=province_id,
                province_name_ko=row["name_ko"],
                owner_country_id=row["owner_country_id"],
                controller_country_id=new_controller,
                occupation_status=new_status,
                capture_progress=round(new_prog, 1),
                infra_integrity=round(new_infra, 1),
                captured_this_step=captured,
            )

    def annex_occupied_province(self, world_id: str, province_id: str) -> dict[str, Any]:
        """평화협정 체결 시 점령 중인 프로빈스의 법적 소유권(owner_country_id) 공식 할양."""
        with self.engine.begin() as conn:
            row = conn.execute(
                text("""
                    SELECT sp.*, rp.name_ko, w.current_date
                    FROM sim_provinces sp
                    JOIN rw_provinces rp ON rp.province_id = sp.province_id
                    JOIN sim_worlds w ON w.world_id = sp.world_id
                    WHERE sp.world_id = :wid AND sp.province_id = :pid
                """),
                {"wid": world_id, "pid": province_id},
            ).mappings().first()

            if not row or row["occupation_status"] != "OCCUPIED":
                raise HTTPException(status_code=400, detail="점령(OCCUPIED) 상태의 프로빈스만 할양할 수 있습니다.")

            new_owner = row["controller_country_id"]
            old_owner = row["owner_country_id"]
            conn.execute(
                text("""
                    UPDATE sim_provinces
                    SET owner_country_id = :new_own, occupation_status = 'ANNEXED', capture_progress = 0.0
                    WHERE world_id = :wid AND province_id = :pid
                """),
                {"new_own": new_owner, "wid": world_id, "pid": province_id},
            )
            conn.execute(
                text("""
                    INSERT INTO sim_chronicle_events
                    (chronicle_id, world_id, game_date, event_type, headline, actor_ids_json, impact_summary_json)
                    VALUES (:cid, :wid, :gdate, 'TREATY', :hl, :actors, :imp)
                """),
                {
                    "cid": new_id("chr"), "wid": world_id, "gdate": row["current_date"],
                    "hl": f"평화협정 할양: {row['name_ko']}({province_id}) 소유권 {old_owner} -> {new_owner} 공식 이전",
                    "actors": json.dumps([new_owner, old_owner, province_id]),
                    "imp": json.dumps({"annexed": True}),
                },
            )
            return {"province_id": province_id, "old_owner": old_owner, "new_owner": new_owner, "status": "ANNEXED"}


# =============================================================================
# 3. FastAPI 라우터 & WebSocket 브로드캐스트 연동
# =============================================================================

province_router = APIRouter(prefix="/api/worlds/{world_id}/provinces", tags=["Provinces & Occupation"])


class CaptureRequest(BaseModel):
    attacker_country_id: str
    offensive_power: float = Field(default=30.0, ge=5.0, le=100.0)


@province_router.post("/{province_id}/occupy")
async def occupy_province_endpoint(
    world_id: str,
    province_id: str,
    req: CaptureRequest,
    manager: WorldConnectionManager = Depends(get_ws_manager),
) -> dict[str, Any]:
    eng = ProvinceEngine(tick_orchestrator.db_engine)
    res = await run_in_threadpool(
        eng.advance_occupation, world_id, province_id, req.attacker_country_id, req.offensive_power
    )
    if res.captured_this_step:
        await manager.broadcast_world(
            world_id,
            "PROVINCE_CAPTURED",
            {
                "province_id": res.province_id,
                "province_name_ko": res.province_name_ko,
                "owner_country_id": res.owner_country_id,
                "controller_country_id": res.controller_country_id,
                "occupation_status": res.occupation_status,
                "infra_integrity": res.infra_integrity,
            },
        )
    return res.__dict__


@province_router.post("/{province_id}/annex")
async def annex_province_endpoint(
    world_id: str,
    province_id: str,
    manager: WorldConnectionManager = Depends(get_ws_manager),
) -> dict[str, Any]:
    eng = ProvinceEngine(tick_orchestrator.db_engine)
    res = await run_in_threadpool(eng.annex_occupied_province, world_id, province_id)
    await manager.broadcast_world(world_id, "PROVINCE_ANNEXED", res)
    return res
