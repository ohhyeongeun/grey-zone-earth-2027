from __future__ import annotations

import json
import random
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import Engine, text
from starlette.concurrency import run_in_threadpool

import tick_orchestrator
from snapshot_initializer import new_id
from ws_broadcaster import WorldConnectionManager, get_ws_manager

# =============================================================================
# 1. 8단계 행정직·선출직 사다리 정의
# =============================================================================

CAREER_LADDER: dict[int, dict[str, Any]] = {
    1: {"adm_level": 3, "track": "BUREAUCRAT",       "title_ko": "읍·면·동 주무관",       "min_perf": 0,    "min_rep": 0},
    2: {"adm_level": 3, "track": "BUREAUCRAT",       "title_ko": "읍·면·동장",             "min_perf": 120,  "min_rep": 20},
    3: {"adm_level": 2, "track": "BUREAUCRAT",       "title_ko": "시·군·구 국·과장",       "min_perf": 300,  "min_rep": 35},
    4: {"adm_level": 2, "track": "ELECTED_OFFICIAL", "title_ko": "시장·군수·구청장",       "min_perf": 250,  "min_rep": 40},
    5: {"adm_level": 1, "track": "BUREAUCRAT",       "title_ko": "시·도 부지사·실장",      "min_perf": 650,  "min_rep": 55},
    6: {"adm_level": 1, "track": "ELECTED_OFFICIAL", "title_ko": "시·도지사·광역시장",     "min_perf": 550,  "min_rep": 60},
    7: {"adm_level": 0, "track": "BUREAUCRAT",       "title_ko": "중앙부처 장·차관",       "min_perf": 1200, "min_rep": 75},
    8: {"adm_level": 0, "track": "ELECTED_OFFICIAL", "title_ko": "국가 지도자",            "min_perf": 900,  "min_rep": 80},
}

# 한국 행정계층 샘플 시드 (국가 -> 시·도 -> 시·군·구 -> 읍·면·동)
SAMPLE_KOR_HIERARCHY = [
    ("KOR",            "KOR", None,         0, "대한민국",   "South Korea",   37.56, 126.97, 1.00, 1.00),
    ("KOR-30",         "KOR", "KOR",        1, "대전광역시", "Daejeon",       36.35, 127.38, 0.03, 0.03),
    ("KOR-30-230",     "KOR", "KOR-30",     2, "대덕구",     "Daedeok-gu",    36.35, 127.41, 0.12, 0.14),
    ("KOR-30-230-540", "KOR", "KOR-30-230", 3, "신탄진동",   "Sintanjin-dong",36.45, 127.43, 0.08, 0.09),
    ("KOR-43",         "KOR", "KOR",        1, "충청북도",   "Chungbuk",      36.64, 127.49, 0.03, 0.04),
    ("KOR-43-111",     "KOR", "KOR-43",     2, "청주시 상당구", "Cheongju Sangdang", 36.63, 127.49, 0.15, 0.16),
    ("KOR-43-111-510", "KOR", "KOR-43-111", 3, "우암동",     "Uam-dong",      36.65, 127.49, 0.07, 0.08),
]


# =============================================================================
# 2. 행정직 승진 & 온라인 선거 서비스
# =============================================================================

class AdminElectionEngine:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def join_lowest_civil_service(
        self, world_id: str, character_id: str, adm3_unit_id: str
    ) -> dict[str, Any]:
        """모든 개인 캐릭터가 최하위 행정구역(ADM3: 읍·면·동 주무관)으로 공직 입문."""
        with self.engine.begin() as conn:
            unit = conn.execute(
                text("SELECT adm_level, name_ko FROM rw_admin_units WHERE unit_id = :uid"),
                {"uid": adm3_unit_id},
            ).mappings().first()
            if not unit or int(unit["adm_level"]) != 3:
                raise HTTPException(status_code=400, detail="최초 임용은 최하위 행정구역(ADM3: 읍·면·동)에서만 가능합니다.")

            game_date = conn.execute(
                text("SELECT current_date FROM sim_worlds WHERE world_id = :wid"),
                {"wid": world_id},
            ).scalar_one()

            conn.execute(
                text("""
                    INSERT INTO sim_public_careers
                    (world_id, character_id, assigned_unit_id, career_track, rank_level,
                     title_ko, performance_score, local_reputation, appointed_at_date)
                    VALUES (:wid, :cid, :uid, 'BUREAUCRAT', 1, '읍·면·동 주무관', 10.0, 15.0, :gdate)
                    ON CONFLICT (world_id, character_id) DO NOTHING
                """),
                {"wid": world_id, "cid": character_id, "uid": adm3_unit_id, "gdate": game_date},
            )
            return {
                "character_id": character_id,
                "assigned_unit_id": adm3_unit_id,
                "unit_name_ko": unit["name_ko"],
                "rank_level": 1,
                "title_ko": "읍·면·동 주무관",
            }

    def perform_admin_duty_and_promote(
        self, world_id: str, character_id: str, perf_gain: float = 45.0, rep_gain: float = 8.0
    ) -> dict[str, Any]:
        """행정 업무 수행으로 실적·평판을 쌓고, 관료직(1->2->3->5->7) 자동 승진 및 상위 구역 발령."""
        with self.engine.begin() as conn:
            row = conn.execute(
                text("""
                    SELECT pc.*, au.parent_unit_id, au.adm_level
                    FROM sim_public_careers pc
                    JOIN rw_admin_units au ON au.unit_id = pc.assigned_unit_id
                    WHERE pc.world_id = :wid AND pc.character_id = :cid
                """),
                {"wid": world_id, "cid": character_id},
            ).mappings().first()
            if not row:
                raise HTTPException(status_code=404, detail="공직에 임용되지 않은 캐릭터입니다.")

            new_perf = round(float(row["performance_score"]) + perf_gain, 1)
            new_rep = round(min(100.0, float(row["local_reputation"]) + rep_gain), 1)
            cur_rank = int(row["rank_level"])
            assigned_unit = row["assigned_unit_id"]
            promoted = False

            # 관료직 승진 경로 (1 -> 2 -> 3 -> 5 -> 7; 4/6/8은 선출직)
            bureaucrat_next = {1: 2, 2: 3, 3: 5, 5: 7}
            nxt_rank = bureaucrat_next.get(cur_rank)
            new_title = row["title_ko"]

            if nxt_rank:
                req = CAREER_LADDER[nxt_rank]
                if new_perf >= req["min_perf"] and new_rep >= req["min_rep"]:
                    cur_rank = nxt_rank
                    new_title = req["title_ko"]
                    promoted = True
                    # 상위 행정구역으로 전보 발령
                    if req["adm_level"] < int(row["adm_level"]) and row["parent_unit_id"]:
                        assigned_unit = row["parent_unit_id"]

            conn.execute(
                text("""
                    UPDATE sim_public_careers
                    SET assigned_unit_id = :uid, rank_level = :rk, title_ko = :title,
                        performance_score = :perf, local_reputation = :rep
                    WHERE world_id = :wid AND character_id = :cid
                """),
                {
                    "uid": assigned_unit, "rk": cur_rank, "title": new_title,
                    "perf": new_perf, "rep": new_rep, "wid": world_id, "cid": character_id,
                },
            )
            return {
                "character_id": character_id,
                "assigned_unit_id": assigned_unit,
                "rank_level": cur_rank,
                "title_ko": new_title,
                "performance_score": new_perf,
                "local_reputation": new_rep,
                "promoted": promoted,
            }

    def open_election_for_unit(
        self, world_id: str, unit_id: str, inactivity_threshold_ticks: int = 8
    ) -> dict[str, Any]:
        """
        멈춰있는(AI 대행 또는 현 지도자 장기 비활성) 국가/지자체 또는 임기 만료 구역에 온라인 선거 개설.
        """
        with self.engine.begin() as conn:
            w = conn.execute(
                text("SELECT current_date, tick_count FROM sim_worlds WHERE world_id = :wid"),
                {"wid": world_id},
            ).mappings().one()
            su = conn.execute(
                text("""
                    SELECT su.*, au.adm_level, au.name_ko
                    FROM sim_admin_units su
                    JOIN rw_admin_units au ON au.unit_id = su.unit_id
                    WHERE su.world_id = :wid AND su.unit_id = :uid
                """),
                {"wid": world_id, "uid": unit_id},
            ).mappings().first()
            if not su:
                raise HTTPException(status_code=404, detail=f"행정구역을 찾을 수 없습니다: {unit_id}")

            if su["adm_level"]==3:
                raise HTTPException(400,"선출직은 ADM2 이상입니다.")
            if conn.execute(text("SELECT 1 FROM sim_elections WHERE world_id=:w AND unit_id=:u AND status='VOTING'"),{"w":world_id,"u":unit_id}).scalar():
                raise HTTPException(409,"이미 투표 중입니다.")
            is_stagnant = (
                su["active_leader_char_id"] is None
                or (int(w["tick_count"]) - int(su["last_leader_active_tick"])) >= inactivity_threshold_ticks
            )
            is_term_due = su["term_end_date"] is not None and su["term_end_date"] <= w["current_date"]
            if not (is_stagnant or is_term_due):
                raise HTTPException(status_code=409, detail="현재 활성 지도자의 임기가 유지 중입니다.")

            election_id = new_id("elc")
            etype = "SPECIAL_VACANCY" if is_stagnant else "REGULAR"
            conn.execute(
                text("""
                    INSERT INTO sim_elections
                    (election_id, world_id, unit_id, adm_level, election_type, status, opened_at_date, voting_end_date)
                    VALUES (:eid, :wid, :uid, :lvl, :etype, 'VOTING', :odate, :odate)
                """),
                {
                    "eid": election_id, "wid": world_id, "uid": unit_id,
                    "lvl": int(su["adm_level"]), "etype": etype, "odate": w["current_date"],
                },
            )
            return {
                "election_id": election_id,
                "unit_id": unit_id,
                "unit_name_ko": su["name_ko"],
                "adm_level": int(su["adm_level"]),
                "election_type": etype,
                "status": "VOTING",
            }

    def register_candidate(
        self, world_id: str, election_id: str, character_id: str, pledge: str, budget: float
    ) -> dict[str, Any]:
        """개인이 해당 선거에 출마 등록 (개인 자금에서 선거 비용 차감)."""
        with self.engine.begin() as conn:
            elc = conn.execute(
                text("SELECT status, adm_level FROM sim_elections WHERE world_id = :wid AND election_id = :eid"),
                {"wid": world_id, "eid": election_id},
            ).mappings().first()
            if not elc or elc["status"] not in ("CAMPAIGNING", "VOTING"):
                raise HTTPException(status_code=400, detail="출마 가능한 선거 상태가 아닙니다.")

            if conn.execute(text("SELECT 1 FROM sim_election_candidates WHERE election_id=:e AND character_id=:c"),{"e":election_id,"c":character_id}).scalar():
                raise HTTPException(409,"이미 등록된 후보입니다.")
            if not conn.execute(text("UPDATE sim_characters SET personal_cash=personal_cash-:b WHERE world_id=:w AND character_id=:c AND is_alive=1 AND personal_cash>=:b"),{"w":world_id,"c":character_id,"b":budget}).rowcount:
                raise HTTPException(400,"후보 자격 또는 예산을 확인하세요.")
            conn.execute(
                text("""
                    INSERT INTO sim_election_candidates
                    (election_id, character_id, pledge_summary, campaign_budget)
                    VALUES (:eid, :cid, :pledge, :bud)
                    ON CONFLICT (election_id, character_id) DO UPDATE SET pledge_summary = EXCLUDED.pledge_summary
                """),
                {"eid": election_id, "cid": character_id, "pledge": pledge, "bud": budget},
            )
            return {"election_id": election_id, "character_id": character_id, "pledge": pledge}

    def cast_online_vote(
        self, world_id: str, election_id: str, voter_player_id: str, candidate_char_id: str
    ) -> dict[str, Any]:
        """접속 중인 온라인 플레이어의 1인 1표 행사."""
        with self.engine.begin() as conn:
            game_date = conn.execute(
                text("SELECT current_date FROM sim_worlds WHERE world_id = :wid"),
                {"wid": world_id},
            ).scalar_one()
            if not conn.execute(text("""SELECT 1 FROM sim_elections e JOIN sim_election_candidates c USING(election_id)
                JOIN sim_players p ON p.world_id=e.world_id WHERE e.world_id=:w AND e.status='VOTING'
                AND e.election_id=:e AND c.character_id=:c AND p.player_id=:p"""),
                {"w":world_id,"e":election_id,"c":candidate_char_id,"p":voter_player_id}).scalar():
                raise HTTPException(409,"유효한 투표 대상이 아닙니다.")
            vote=conn.execute(
                text("""
                    INSERT OR IGNORE INTO sim_election_votes (election_id, voter_player_id, candidate_char_id, cast_at_date)
                    VALUES (:eid, :vpid, :ccid, :gdate)
                """),
                {"eid": election_id, "vpid": voter_player_id, "ccid": candidate_char_id, "gdate": game_date},
            )
            if not vote.rowcount:
                raise HTTPException(409,"이미 투표했습니다.")
            conn.execute(
                text("""
                    UPDATE sim_election_candidates
                    SET player_votes = player_votes + 1
                    WHERE election_id = :eid AND character_id = :ccid
                """),
                {"eid": election_id, "ccid": candidate_char_id},
            )
            return {"election_id": election_id, "voter_player_id": voter_player_id, "voted_for": candidate_char_id}

    def finalize_election(self, world_id: str, election_id: str) -> dict[str, Any]:
        """
        온라인 플레이어 투표(가중치 높음) + 해당 행정구역 AI 시민 표심을 합산해 당선자 확정.
        당선된 개인 캐릭터는 해당 행정구역(또는 국가 전체)의 합법적 지도자로 취임한다.
        """
        with self.engine.begin() as conn:
            elc = conn.execute(
                text("""
                    SELECT e.*, au.name_ko, au.country_id, w.current_date, w.tick_count
                    FROM sim_elections e
                    JOIN rw_admin_units au ON au.unit_id = e.unit_id
                    JOIN sim_worlds w ON w.world_id = e.world_id
                    WHERE e.world_id = :wid AND e.election_id = :eid
                """),
                {"wid": world_id, "eid": election_id},
            ).mappings().first()
            if not elc or elc["status"] == "COMPLETED":
                raise HTTPException(status_code=400, detail="개표할 수 없는 선거입니다.")

            cands = conn.execute(
                text("""
                    SELECT ec.*, COALESCE(pc.local_reputation, 20.0) AS rep, COALESCE(pc.performance_score, 0.0) AS perf
                    FROM sim_election_candidates ec
                    LEFT JOIN sim_public_careers pc ON pc.world_id = :wid AND pc.character_id = ec.character_id
                    WHERE ec.election_id = :eid
                """),
                {"wid": world_id, "eid": election_id},
            ).mappings().all()
            if not cands:
                raise HTTPException(status_code=400, detail="등록된 후보자가 없습니다.")

            rng = random.Random(f"{elc['unit_id']}:{elc['opened_at_date']}")
            tally: list[dict[str, Any]] = []
            for c in cands:
                # AI 시민 표심 = 평판 + 실적 + 선거 자금 + 약간의 선거 변동성
                ai_votes = int(
                    (float(c["rep"]) * 12.0 + float(c["perf"]) * 0.8 + float(c["campaign_budget"]) * 25.0)
                    * rng.uniform(0.92, 1.08)
                )
                # 온라인 플레이어 1표당 강력한 조직표(250표 환산) 반영
                total_score = ai_votes + int(c["player_votes"]) * 250
                conn.execute(
                    text("UPDATE sim_election_candidates SET ai_citizen_votes = :av WHERE election_id = :eid AND character_id = :cid"),
                    {"av": ai_votes, "eid": election_id, "cid": c["character_id"]},
                )
                tally.append({
                    "character_id": c["character_id"],
                    "player_votes": int(c["player_votes"]),
                    "ai_citizen_votes": ai_votes,
                    "total_score": total_score,
                })

            tally.sort(key=lambda x: x["total_score"], reverse=True)
            winner_id = tally[0]["character_id"]
            adm_lvl = int(elc["adm_level"])
            elected_rank = {0: 8, 1: 6, 2: 4, 3: 2}[adm_lvl]
            elected_title = CAREER_LADDER[elected_rank]["title_ko"]

            # 1) 선거 완료 및 행정구역 지도자 교체
            conn.execute(
                text("""
                    UPDATE sim_elections
                    SET status = 'COMPLETED', winner_char_id = :win, result_summary_json = :res
                    WHERE election_id = :eid
                """),
                {"win": winner_id, "res": json.dumps(tally), "eid": election_id},
            )
            conn.execute(
                text("""
                    UPDATE sim_admin_units
                    SET active_leader_char_id = :win, last_leader_active_tick = :tc,term_end_date=date(:today,'+4 years')
                    WHERE world_id = :wid AND unit_id = :uid
                """),
                {"today":elc["current_date"],"win": winner_id, "tc": int(elc["tick_count"]), "wid": world_id, "uid": elc["unit_id"]},
            )

            # 2) 당선자 공직 커리어를 선출직 수장으로 승격 (국가 대선이면 sim_countries 통제권도 연동)
            conn.execute(
                text("""
                    INSERT INTO sim_public_careers
                    (world_id, character_id, assigned_unit_id, career_track, rank_level,
                     title_ko, performance_score, local_reputation, appointed_at_date)
                    VALUES (:wid, :cid, :uid, 'ELECTED_OFFICIAL', :rk, :title, 100.0, 60.0, :gdate)
                    ON CONFLICT (world_id, character_id) DO UPDATE SET
                        assigned_unit_id = EXCLUDED.assigned_unit_id,
                        career_track = 'ELECTED_OFFICIAL',
                        rank_level = EXCLUDED.rank_level,
                        title_ko = EXCLUDED.title_ko
                """),
                {
                    "wid": world_id, "cid": winner_id, "uid": elc["unit_id"],
                    "rk": elected_rank, "title": elected_title, "gdate": elc["current_date"],
                },
            )
            if adm_lvl == 0:
                conn.execute(
                    text("UPDATE sim_countries SET is_player_controlled = 1 WHERE world_id = :wid AND country_id = :cid"),
                    {"wid": world_id, "cid": elc["country_id"]},
                )

            # 3) 가상 역사 연대기 기록
            conn.execute(
                text("""
                    INSERT INTO sim_chronicle_events
                    (chronicle_id, world_id, game_date, event_type, headline, actor_ids_json, impact_summary_json)
                    VALUES (:id, :wid, :gdate, 'ELECTION', :hl, :actors, :imp)
                """),
                {
                    "id": new_id("chr"), "wid": world_id, "gdate": elc["current_date"],
                    "hl": f"[{elc['name_ko']}] 온라인 선거 개표 완료 — {elected_title} 선출",
                    "actors": json.dumps([winner_id, elc["unit_id"]]),
                    "imp": json.dumps({"election_id": election_id, "tally": tally}),
                },
            )
            return {
                "election_id": election_id,
                "unit_id": elc["unit_id"],
                "unit_name_ko": elc["name_ko"],
                "winner_char_id": winner_id,
                "elected_title_ko": elected_title,
                "tally": tally,
            }


# =============================================================================
# 3. FastAPI 라우터 & WebSocket 실시간 선거 방송
# =============================================================================

admin_election_router = APIRouter(prefix="/api/worlds/{world_id}/admin", tags=["Admin Career & Online Elections"])


class JoinServiceReq(BaseModel):
    character_id: str
    adm3_unit_id: str


class CandidateReq(BaseModel):
    character_id: str
    pledge: str = Field(..., min_length=2, max_length=200)
    campaign_budget: float = Field(default=0.0, ge=0.0)


class VoteReq(BaseModel):
    voter_player_id: str
    candidate_char_id: str


@admin_election_router.post("/career/join")
async def join_civil_service_api(world_id: str, req: JoinServiceReq) -> dict[str, Any]:
    eng = AdminElectionEngine(tick_orchestrator.db_engine)
    return await run_in_threadpool(eng.join_lowest_civil_service, world_id, req.character_id, req.adm3_unit_id)


@admin_election_router.post("/career/{character_id}/work")
async def perform_duty_api(
    world_id: str,
    character_id: str,
    manager: WorldConnectionManager = Depends(get_ws_manager),
) -> dict[str, Any]:
    eng = AdminElectionEngine(tick_orchestrator.db_engine)
    res = await run_in_threadpool(eng.perform_admin_duty_and_promote, world_id, character_id)
    if res["promoted"]:
        await manager.broadcast_world(world_id, "ADMIN_PROMOTED", res)
    return res


@admin_election_router.post("/elections/open")
async def open_election_api(
    world_id: str,
    unit_id: str = Query(..., description="선거를 개설할 행정구역 ID (예: KOR, KOR-30, KOR-30-230)"),
    manager: WorldConnectionManager = Depends(get_ws_manager),
) -> dict[str, Any]:
    eng = AdminElectionEngine(tick_orchestrator.db_engine)
    res = await run_in_threadpool(eng.open_election_for_unit, world_id, unit_id)
    await manager.broadcast_world(world_id, "ELECTION_OPENED", res)
    return res


@admin_election_router.post("/elections/{election_id}/candidates")
async def register_candidate_api(world_id: str, election_id: str, req: CandidateReq) -> dict[str, Any]:
    eng = AdminElectionEngine(tick_orchestrator.db_engine)
    return await run_in_threadpool(eng.register_candidate, world_id, election_id, req.character_id, req.pledge, req.campaign_budget)


@admin_election_router.post("/elections/{election_id}/vote")
async def cast_vote_api(world_id: str, election_id: str, req: VoteReq,manager:WorldConnectionManager=Depends(get_ws_manager)) -> dict[str, Any]:
    if not await manager.online(world_id,req.voter_player_id):
        raise HTTPException(403,"온라인 참가자만 투표할 수 있습니다.")
    eng = AdminElectionEngine(tick_orchestrator.db_engine)
    return await run_in_threadpool(eng.cast_online_vote, world_id, election_id, req.voter_player_id, req.candidate_char_id)


@admin_election_router.post("/elections/{election_id}/finalize")
async def finalize_election_api(
    world_id: str,
    election_id: str,
    manager: WorldConnectionManager = Depends(get_ws_manager),
) -> dict[str, Any]:
    eng = AdminElectionEngine(tick_orchestrator.db_engine)
    res = await run_in_threadpool(eng.finalize_election, world_id, election_id)
    await manager.broadcast_world(world_id, "ELECTION_RESULT", res)
    return res


@admin_election_router.get("/elections")
def elections(world_id:str):
    with tick_orchestrator.db_engine.connect() as conn:
        return [dict(row) for row in conn.execute(text("""
        SELECT e.election_id,u.name_ko,c.character_id,c.pledge_summary,p.full_name
        FROM sim_elections e JOIN rw_admin_units u USING(unit_id)
        LEFT JOIN sim_election_candidates c USING(election_id)
        LEFT JOIN sim_characters p ON p.character_id=c.character_id AND p.world_id=e.world_id
        WHERE e.world_id=:w AND e.status='VOTING' ORDER BY e.opened_at_date DESC
        """),{"w":world_id}).mappings()]
