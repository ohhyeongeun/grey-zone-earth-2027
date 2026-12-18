from __future__ import annotations

import functools
import inspect
import json
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Engine, text
from starlette.concurrency import run_in_threadpool

import tick_orchestrator
from snapshot_initializer import new_id
from ws_broadcaster import WorldConnectionManager, get_ws_manager

# =============================================================================
# 1. 역할별 5단계 승급 사다리(Tier 1~5) 및 권한 해금 카탈로그
# =============================================================================

TIER_LADDER: dict[str, dict[int, dict[str, Any]]] = {
    "NATION": {
        1: {
            "title_ko": "기초 운영국",
            "min_xp": 0, "min_renown": 0, "min_milestones": 0,
            "unlocks": ["BASIC_BUDGET", "TAX_POLICY", "TRADE_AGREEMENT", "OSINT_FEED"],
            "bonus_trait": None,
        },
        2: {
            "title_ko": "지역 중견국",
            "min_xp": 300, "min_renown": 20, "min_milestones": 0,
            "unlocks": ["STRATEGIC_RESERVE", "SOVEREIGN_LOAN", "MEGA_PROJECT_T1"],
            "bonus_trait": {"code": "REGIONAL_ANCHOR", "modifiers": {"bond_spread_discount": 0.002}},
        },
        3: {
            "title_ko": "핵심 공급망 허브",
            "min_xp": 850, "min_renown": 45, "min_milestones": 1,
            "unlocks": ["OWN_LEO_SATELLITE", "OVERSEAS_SUPPLY_INVEST", "CBAM_TARIFF", "MEGA_PROJECT_T2"],
            "bonus_trait": {"code": "SUPPLY_CHAIN_HUB", "modifiers": {"trade_power_bonus": 0.12}},
        },
        4: {
            "title_ko": "대륙 주도국",
            "min_xp": 1700, "min_renown": 75, "min_milestones": 2,
            "unlocks": ["CURRENCY_SWAP_HUB", "COVERT_GREY_ZONE_OPS", "BACKCHANNEL_DIPLOMACY"],
            "bonus_trait": {"code": "CONTINENTAL_POWER", "modifiers": {"diplomatic_leverage": 0.18}},
        },
        5: {
            "title_ko": "글로벌 패권국",
            "min_xp": 3000, "min_renown": 110, "min_milestones": 3,
            "unlocks": ["GLOBAL_PAYMENT_RAIL", "INTERNATIONAL_ORDER_CHARTER", "SOVEREIGN_AI_GRID"],
            "bonus_trait": {"code": "ARCHITECT_OF_ORDER", "modifiers": {"reserve_currency_inertia": 0.25}},
        },
    },
    "INDIVIDUAL": {
        1: {
            "title_ko": "무명 분석가",
            "min_xp": 0, "min_renown": 0, "min_milestones": 0,
            "unlocks": ["CAREER_ACTION", "PERSONAL_INVEST", "OSINT_REPORT", "OPPORTUNITY_RADAR"],
            "bonus_trait": None,
        },
        2: {
            "title_ko": "독립 컨설턴트",
            "min_xp": 300, "min_renown": 20, "min_milestones": 0,
            "unlocks": ["PAID_SUBSCRIBERS", "FOUND_DYNASTY", "FAMILY_OFFICE"],
            "bonus_trait": {"code": "MARKET_INSIDER", "modifiers": {"signal_lead_quarters": 1}},
        },
        3: {
            "title_ko": "부티크 연구소장",
            "min_xp": 850, "min_renown": 45, "min_milestones": 1,
            "unlocks": ["FOUND_CORPORATION", "HIRE_ANALYSTS", "INTEL_EXCHANGE_SELL"],
            "bonus_trait": {"code": "INSTITUTION_BUILDER", "modifiers": {"intel_accuracy_bonus": 0.10}},
        },
        4: {
            "title_ko": "글로벌 씽크탱크·펀드 대표",
            "min_xp": 1700, "min_renown": 75, "min_milestones": 2,
            "unlocks": ["STATE_POLICY_CONTRACT", "HOLDING_GOVERNANCE", "LOBBY_PARLIAMENT"],
            "bonus_trait": {"code": "SHADOW_ADVISOR", "modifiers": {"lobby_success_bonus": 0.15}},
        },
        5: {
            "title_ko": "킹메이커",
            "min_xp": 3000, "min_renown": 110, "min_milestones": 3,
            "unlocks": ["SUPRANATIONAL_THINKTANK", "KINGMAKER_BACKCHANNEL", "GLOBAL_PATRONAGE_PACT"],
            "bonus_trait": {"code": "KINGMAKER", "modifiers": {"dynasty_influence_mult": 1.35}},
        },
    },
    "CORPORATION": {
        1: {
            "title_ko": "스타트업",
            "min_xp": 0, "min_renown": 0, "min_milestones": 0,
            "unlocks": ["CORP_OPERATIONS", "R_AND_D_BASIC", "DEBT_FINANCING", "SUPPLY_CONTRACT"],
            "bonus_trait": None,
        },
        2: {
            "title_ko": "성장 중견기업",
            "min_xp": 300, "min_renown": 20, "min_milestones": 0,
            "unlocks": ["VC_SERIES_ROUND", "FOUNDATION_AI_GEN1", "VERTICAL_MA_SMALL"],
            "bonus_trait": {"code": "SCALING_OPERATOR", "modifiers": {"cogs_efficiency": 0.04}},
        },
        3: {
            "title_ko": "국가 대표 상장기업",
            "min_xp": 850, "min_renown": 45, "min_milestones": 1,
            "unlocks": ["PUBLIC_IPO", "FOUNDATION_AI_GEN2", "SMR_POWER_ACQUISITION"],
            "bonus_trait": {"code": "NATIONAL_CHAMPION", "modifiers": {"borrowing_spread_discount": 0.005}},
        },
        4: {
            "title_ko": "다국적 지주회사",
            "min_xp": 1700, "min_renown": 75, "min_milestones": 2,
            "unlocks": ["HOLDING_CONVERSION", "SYSTEMIC_STATE_BARGAIN", "FOUNDATION_AI_GEN3", "COVERT_CYBER_DEFENSE"],
            "bonus_trait": {"code": "SYSTEMIC_TITAN", "modifiers": {"subsidy_negotiation_bonus": 0.20}},
        },
        5: {
            "title_ko": "초국가적 메가코프",
            "min_xp": 3000, "min_renown": 110, "min_milestones": 3,
            "unlocks": ["GLOBAL_MEGACORP_MONOPOLY", "SOVEREIGN_AI_GEN4", "PRIVATE_LEO_CONSTELLATION"],
            "bonus_trait": {"code": "SOVEREIGN_MEGACORP", "modifiers": {"market_cap_mult": 1.15}},
        },
    },
    "ORGANIZATION": {
        1: {"title_ko": "신생 전문기관", "min_xp": 0, "min_renown": 0, "min_milestones": 0, "unlocks": ["ORG_RESEARCH", "INTEL_VERIFICATION", "PUBLIC_REPORTING"], "bonus_trait": None},
        2: {"title_ko": "공인 분석기관", "min_xp": 300, "min_renown": 20, "min_milestones": 0, "unlocks": ["MULTI_INT_FUSION", "MEDIA_SYNDICATION"], "bonus_trait": None},
        3: {"title_ko": "국가 자문기관", "min_xp": 850, "min_renown": 45, "min_milestones": 1, "unlocks": ["RED_TEAM_AUDIT", "GOVERNMENT_BRIEFING"], "bonus_trait": {"code": "CREDIBLE_INSTITUTE", "modifiers": {"verification_speed": 0.20}}},
        4: {"title_ko": "초국가 연구네트워크", "min_xp": 1700, "min_renown": 75, "min_milestones": 2, "unlocks": ["GLOBAL_OSINT_GRID", "DISINFO_COUNTER_OPS"], "bonus_trait": None},
        5: {"title_ko": "글로벌 오라클", "min_xp": 3000, "min_renown": 110, "min_milestones": 3, "unlocks": ["INTERNATIONAL_STANDARD_AUDIT", "UN_SECURITY_BRIEFING"], "bonus_trait": {"code": "GLOBAL_ORACLE", "modifiers": {"soft_power_influence": 0.25}}},
    },
    "INT_ORG": {
        1: {"title_ko": "지역 협의체", "min_xp": 0, "min_renown": 0, "min_milestones": 0, "unlocks": ["MEDIATION_CHANNEL", "HUMANITARIAN_AID", "MULTILATERAL_GRANT"], "bonus_trait": None},
        2: {"title_ko": "국제 조정기구", "min_xp": 300, "min_renown": 20, "min_milestones": 0, "unlocks": ["EMERGENCY_FOOD_BRIDGE", "SANCTION_MONITORING"], "bonus_trait": None},
        3: {"title_ko": "다자 위기관리기구", "min_xp": 850, "min_renown": 45, "min_milestones": 1, "unlocks": ["IMF_EMERGENCY_FACILITY", "CEASEFIRE_OBSERVERS"], "bonus_trait": {"code": "CRISIS_MEDIATOR", "modifiers": {"deescalation_power": 0.15}}},
        4: {"title_ko": "글로벌 규범 제정기구", "min_xp": 1700, "min_renown": 75, "min_milestones": 2, "unlocks": ["AI_SAFETY_TREATY", "GLOBAL_CARBON_PACT"], "bonus_trait": None},
        5: {"title_ko": "세계질서 수호기구", "min_xp": 3000, "min_renown": 110, "min_milestones": 3, "unlocks": ["MULTILATERAL_ORDER_CHARTER", "GLOBAL_STABILITY_FUND"], "bonus_trait": {"code": "GUARDIAN_OF_PEACE", "modifiers": {"global_stability_aura": 0.20}}},
    },
}


def find_required_tier(role_type: str, feature_code: str) -> int | None:
    """특정 기능 코드가 어느 티어에서 해금되는지 역조회 (403 오류 안내 및 UI 잠금 힌트용)."""
    ladder = TIER_LADDER.get(role_type, {})
    for tier_num, spec in sorted(ladder.items()):
        if feature_code in spec["unlocks"]:
            return tier_num
    return None


# =============================================================================
# 2. Pydantic 응답 스키마
# =============================================================================

class LockedFeaturePreview(BaseModel):
    feature_code: str
    required_tier: int
    required_title_ko: str
    min_xp: float
    min_renown: float
    min_milestones: int


class ProgressionStatusResponse(BaseModel):
    world_id: str
    player_id: str
    role_type: str
    tier: int
    tier_title_ko: str
    xp: float
    renown: float
    unlocked_features: list[str]
    locked_features_preview: list[LockedFeaturePreview]
    active_milestones: list[dict[str, Any]]
    next_tier_requirements: dict[str, Any] | None = None


class ProgressionEvalResult(BaseModel):
    world_id: str
    player_id: str
    role_type: str
    old_tier: int
    new_tier: int
    new_tier_title_ko: str
    ascended: bool
    xp: float
    renown: float
    newly_unlocked_features: list[str]
    all_unlocked_features: list[str]
    newly_completed_milestones: list[dict[str, Any]]
    traits_granted: list[str]
    active_milestones: list[dict[str, Any]]
    game_date: str


# =============================================================================
# 3. 진행도 평가 · 목표 자동 판정 · 승급 트랜잭션 엔진
# =============================================================================

class ProgressionEngine:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def _resolve_progression_key(
        self, conn: Connection, world_id: str, player_id: str
    ) -> tuple[str, str, str, str]:
        """(role_type, controlled_id, subject_type, subject_id) 반환."""
        row = conn.execute(
            text("SELECT role_type, controlled_id FROM sim_players WHERE world_id = :wid AND player_id = :pid"),
            {"wid": world_id, "pid": player_id},
        ).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail=f"플레이어를 찾을 수 없습니다: {player_id}")

        role = row["role_type"]
        ctrl = row["controlled_id"]
        sub_type = "NATION" if role == "NATION" else ("CORPORATION" if role == "CORPORATION" else "PLAYER")
        sub_id = ctrl if sub_type != "PLAYER" else player_id
        return role, ctrl, sub_type, sub_id

    def get_status(self, world_id: str, player_id: str) -> ProgressionStatusResponse:
        with self.engine.connect() as conn:
            role, _, sub_type, sub_id = self._resolve_progression_key(conn, world_id, player_id)
            row = conn.execute(
                text("""
                    SELECT tier, xp, renown, unlocked_features_json, active_milestones_json
                    FROM sim_progression
                    WHERE world_id = :wid AND subject_type = :st AND subject_id = :sid
                """),
                {"wid": world_id, "st": sub_type, "sid": sub_id},
            ).mappings().first()
            if not row:
                raise HTTPException(status_code=404, detail="진행도(sim_progression) 레코드를 찾을 수 없습니다.")

            tier = int(row["tier"])
            unlocked = json.loads(row["unlocked_features_json"])
            milestones = json.loads(row["active_milestones_json"])
            ladder = TIER_LADDER[role]

            locked_preview: list[LockedFeaturePreview] = []
            for t_num in range(tier + 1, 6):
                spec = ladder[t_num]
                for fcode in spec["unlocks"]:
                    if fcode not in unlocked:
                        locked_preview.append(LockedFeaturePreview(
                            feature_code=fcode,
                            required_tier=t_num,
                            required_title_ko=spec["title_ko"],
                            min_xp=spec["min_xp"],
                            min_renown=spec["min_renown"],
                            min_milestones=spec["min_milestones"],
                        ))

            next_req = None
            if tier < 5:
                nxt = ladder[tier + 1]
                next_req = {
                    "target_tier": tier + 1,
                    "title_ko": nxt["title_ko"],
                    "min_xp": nxt["min_xp"],
                    "min_renown": nxt["min_renown"],
                    "min_milestones": nxt["min_milestones"],
                    "preview_unlocks": nxt["unlocks"],
                }

            return ProgressionStatusResponse(
                world_id=world_id,
                player_id=player_id,
                role_type=role,
                tier=tier,
                tier_title_ko=ladder[tier]["title_ko"],
                xp=float(row["xp"]),
                renown=float(row["renown"]),
                unlocked_features=unlocked,
                locked_features_preview=locked_preview,
                active_milestones=milestones,
                next_tier_requirements=next_req,
            )

    def check_feature_unlocked(
        self, world_id: str, player_id: str, feature_code: str
    ) -> tuple[bool, dict[str, Any]]:
        """서버 측 권한 검증(Anti-Cheat): 미해금 시 상세 차단 정보 반환."""
        with self.engine.connect() as conn:
            role, _, sub_type, sub_id = self._resolve_progression_key(conn, world_id, player_id)
            row = conn.execute(
                text("""
                    SELECT tier, xp, renown, unlocked_features_json
                    FROM sim_progression
                    WHERE world_id = :wid AND subject_type = :st AND subject_id = :sid
                """),
                {"wid": world_id, "st": sub_type, "sid": sub_id},
            ).mappings().first()
            if not row:
                return False, {"error": "PROGRESSION_NOT_FOUND", "feature_code": feature_code}

            unlocked = set(json.loads(row["unlocked_features_json"]))
            if feature_code in unlocked:
                return True, {"tier": int(row["tier"]), "role_type": role}

            req_tier = find_required_tier(role, feature_code)
            req_spec = TIER_LADDER.get(role, {}).get(req_tier, {}) if req_tier else {}
            return False, {
                "error": "FEATURE_LOCKED",
                "feature_code": feature_code,
                "role_type": role,
                "current_tier": int(row["tier"]),
                "required_tier": req_tier,
                "required_title_ko": req_spec.get("title_ko"),
                "required_xp": req_spec.get("min_xp"),
                "required_renown": req_spec.get("min_renown"),
                "message": (
                    f"기능 [{feature_code}]은(는) Tier {req_tier}({req_spec.get('title_ko', '')}) 승급 후 해금됩니다."
                    if req_tier else f"현재 역할({role})에서는 사용할 수 없는 기능입니다: {feature_code}"
                ),
            }

    def evaluate_player_progression(
        self, world_id: str, player_id: str, bonus_xp: float = 0.0, bonus_renown: float = 0.0
    ) -> ProgressionEvalResult:
        """
        1) 등록된 active_milestones의 현재 실측 수치를 DB에서 재계산해 완료 판정
        2) 완료된 목표의 보상 XP·명성·영구 트레잇 자동 지급
        3) 누적 XP·명성·완료 목표 수 기준으로 Tier 1~5 다단계 승급 및 신규 권한 해금
        4) 연대기(sim_chronicle_events) 기록 및 결과 반환
        """
        with self.engine.begin() as conn:
            game_date = conn.execute(
                text("SELECT current_date FROM sim_worlds WHERE world_id = :wid"),
                {"wid": world_id},
            ).scalar()
            if not game_date:
                raise HTTPException(status_code=404, detail=f"월드를 찾을 수 없습니다: {world_id}")

            role, ctrl, sub_type, sub_id = self._resolve_progression_key(conn, world_id, player_id)
            row = conn.execute(
                text("""
                    SELECT tier, xp, renown, unlocked_features_json, active_milestones_json
                    FROM sim_progression
                    WHERE world_id = :wid AND subject_type = :st AND subject_id = :sid
                """),
                {"wid": world_id, "st": sub_type, "sid": sub_id},
            ).mappings().first()
            if not row:
                raise HTTPException(status_code=404, detail="진행도 레코드를 찾을 수 없습니다.")

            old_tier = int(row["tier"])
            tier = old_tier
            xp = float(row["xp"]) + bonus_xp
            renown = float(row["renown"]) + bonus_renown
            unlocked: list[str] = list(json.loads(row["unlocked_features_json"]))
            milestones: list[dict[str, Any]] = list(json.loads(row["active_milestones_json"]))

            # 1) 현재 게임 세계 실측 지표 수집 후 마일스톤 진행률/완료 판정
            live_metrics = self._collect_live_metrics(conn, world_id, role, ctrl, player_id)
            newly_completed: list[dict[str, Any]] = []
            traits_granted: list[str] = []

            for ms in milestones:
                metric = ms.get("metric")
                target = float(ms.get("target_value", 1.0))
                if metric in live_metrics:
                    cur = float(live_metrics[metric])
                    ms["current_value"] = round(cur, 4)
                    if metric == "debt_to_gdp":
                        pct = 100.0 if cur <= target else round(max(0.0, (target / max(0.01, cur)) * 100.0), 1)
                        reached = cur <= target
                    else:
                        pct = round(min(100.0, (cur / max(1e-6, target)) * 100.0), 1)
                        reached = cur >= target
                    ms["progress_pct"] = pct

                    if reached and ms.get("status") != "COMPLETED":
                        ms["status"] = "COMPLETED"
                        reward_xp = float(ms.get("reward_xp", 300))
                        xp += reward_xp
                        renown += 15.0
                        newly_completed.append(dict(ms))

                        r_trait = ms.get("reward_trait")
                        if r_trait and self._grant_trait_idempotent(
                            conn, world_id, self._trait_subject_type(role), ctrl, r_trait, {"milestone": ms["goal_code"]}, game_date
                        ):
                            traits_granted.append(r_trait)

                        conn.execute(
                            text("""
                                INSERT INTO sim_chronicle_events
                                (chronicle_id, world_id, game_date, event_type, headline, actor_ids_json, impact_summary_json)
                                VALUES (:id, :wid, :gdate, 'MILESTONE', :hl, :actors, :imp)
                            """),
                            {
                                "id": new_id("chr"), "wid": world_id, "gdate": game_date,
                                "hl": f"[{role}] 장기 목표 달성: {ms['title']} (+{int(reward_xp)} XP)",
                                "actors": json.dumps([player_id, ctrl]),
                                "imp": json.dumps({"goal_code": ms["goal_code"], "reward_trait": r_trait}),
                            },
                        )

            completed_count = sum(1 for m in milestones if m.get("status") == "COMPLETED")

            # 2) Tier 1 -> 5 다단계 승급 판정
            ladder = TIER_LADDER[role]
            newly_unlocked: list[str] = []

            while tier < 5:
                nxt = ladder[tier + 1]
                if (
                    xp >= float(nxt["min_xp"])
                    and renown >= float(nxt["min_renown"])
                    and completed_count >= int(nxt["min_milestones"])
                ):
                    tier += 1
                    for fcode in nxt["unlocks"]:
                        if fcode not in unlocked:
                            unlocked.append(fcode)
                            newly_unlocked.append(fcode)

                    b_trait = nxt.get("bonus_trait")
                    if b_trait and self._grant_trait_idempotent(
                        conn, world_id, self._trait_subject_type(role), ctrl,
                        b_trait["code"], b_trait.get("modifiers", {}), game_date
                    ):
                        traits_granted.append(b_trait["code"])

                    conn.execute(
                        text("""
                            INSERT INTO sim_chronicle_events
                            (chronicle_id, world_id, game_date, event_type, headline, actor_ids_json, impact_summary_json)
                            VALUES (:id, :wid, :gdate, 'TIER_ASCENSION', :hl, :actors, :imp)
                        """),
                        {
                            "id": new_id("chr"), "wid": world_id, "gdate": game_date,
                            "hl": f"위상 승급! [{role}] Tier {tier} '{nxt['title_ko']}' 도달 — 신규 권한 {len(nxt['unlocks'])}종 해금",
                            "actors": json.dumps([player_id, ctrl]),
                            "imp": json.dumps({"tier": tier, "unlocked": nxt["unlocks"]}, ensure_ascii=False),
                        },
                    )
                else:
                    break

            # 3) sim_progression 최종 커밋
            conn.execute(
                text("""
                    UPDATE sim_progression
                    SET tier = :tier,
                        xp = :xp,
                        renown = :renown,
                        unlocked_features_json = :unlocks,
                        active_milestones_json = :ms
                    WHERE world_id = :wid AND subject_type = :st AND subject_id = :sid
                """),
                {
                    "tier": tier, "xp": round(xp, 1), "renown": round(renown, 1),
                    "unlocks": json.dumps(unlocked, ensure_ascii=False),
                    "ms": json.dumps(milestones, ensure_ascii=False),
                    "wid": world_id, "st": sub_type, "sid": sub_id,
                },
            )

            return ProgressionEvalResult(
                world_id=world_id,
                player_id=player_id,
                role_type=role,
                old_tier=old_tier,
                new_tier=tier,
                new_tier_title_ko=ladder[tier]["title_ko"],
                ascended=(tier > old_tier),
                xp=round(xp, 1),
                renown=round(renown, 1),
                newly_unlocked_features=newly_unlocked,
                all_unlocked_features=unlocked,
                newly_completed_milestones=newly_completed,
                traits_granted=traits_granted,
                active_milestones=milestones,
                game_date=game_date,
            )

    def _trait_subject_type(self, role_type: str) -> str:
        if role_type == "NATION":
            return "NATION"
        if role_type == "CORPORATION":
            return "CORPORATION"
        return "CHARACTER"

    def _grant_trait_idempotent(
        self, conn: Connection, world_id: str, subject_type: str, subject_id: str,
        trait_code: str, modifiers: dict[str, Any], game_date: str
    ) -> bool:
        exists = conn.execute(
            text("""
                SELECT 1 FROM sim_traits
                WHERE world_id = :wid AND subject_type = :st AND subject_id = :sid AND trait_code = :tc
            """),
            {"wid": world_id, "st": subject_type, "sid": subject_id, "tc": trait_code},
        ).scalar()
        if exists:
            return False
        conn.execute(
            text("""
                INSERT INTO sim_traits
                (trait_instance_id, world_id, subject_type, subject_id, trait_code, modifiers_json, acquired_at_date)
                VALUES (:tid, :wid, :st, :sid, :tc, :mods, :adate)
            """),
            {
                "tid": new_id("trt"), "wid": world_id, "st": subject_type, "sid": subject_id,
                "tc": trait_code, "mods": json.dumps(modifiers), "adate": game_date,
            },
        )
        return True

    def _collect_live_metrics(
        self, conn: Connection, world_id: str, role_type: str, controlled_id: str, player_id: str
    ) -> dict[str, float]:
        """목표(active_milestones) 평가용 현재 실측 수치를 관련 sim_* 테이블에서 통합 조회."""
        metrics: dict[str, float] = {}
        country_id: str | None = controlled_id if role_type == "NATION" else None
        corp_id: str | None = controlled_id if role_type == "CORPORATION" else None
        char_id: str | None = controlled_id if role_type not in ("NATION", "CORPORATION") else None
        dynasty_id: str | None = None

        if corp_id:
            crow = conn.execute(
                text("SELECT * FROM sim_corporations WHERE corp_id = :cid"),
                {"cid": corp_id},
            ).mappings().first()
            if crow:
                country_id = crow["hq_country_id"]
                metrics["market_cap"] = float(crow["market_cap"])
                metrics["owned_corp_revenue"] = float(crow["quarterly_revenue"])
                metrics["is_systemically_important"] = float(crow["is_systemically_important"])
                sub_cnt = conn.execute(
                    text("SELECT COUNT(*) FROM sim_corporations WHERE parent_corp_id = :cid"),
                    {"cid": corp_id},
                ).scalar() or 0
                metrics["vertical_subsidiaries"] = float(sub_cnt)

                ai_adopt = conn.execute(
                    text("SELECT MAX(global_adoption_pct) FROM sim_foundation_models WHERE world_id = :wid AND owner_corp_id = :cid"),
                    {"wid": world_id, "cid": corp_id},
                ).scalar()
                if ai_adopt is not None:
                    metrics["ai_adoption_pct"] = float(ai_adopt)

            dynasty_id = conn.execute(
                text("SELECT holder_id FROM sim_equity_holdings WHERE world_id = :wid AND holder_type = 'DYNASTY' AND target_corp_id = :tcid LIMIT 1"),
                {"wid": world_id, "tcid": corp_id},
            ).scalar()

        if char_id:
            ch = conn.execute(
                text("SELECT * FROM sim_characters WHERE character_id = :cid"),
                {"cid": char_id},
            ).mappings().first()
            if ch:
                country_id = ch["residence_country_id"]
                metrics["personal_cash"] = float(ch["personal_cash"])
                skills = json.loads(ch["skills_json"] or "{}")
                metrics["intel_skill"] = float(skills.get("intel", 0.0))
            dynasty_id = conn.execute(
                text("SELECT dynasty_id FROM sim_dynasties WHERE world_id = :wid AND head_character_id = :hid"),
                {"wid": world_id, "hid": char_id},
            ).scalar()

        if dynasty_id:
            drow = conn.execute(
                text("SELECT family_office_aum FROM sim_dynasties WHERE dynasty_id = :did"),
                {"did": dynasty_id},
            ).mappings().first()
            if drow:
                metrics["dynasty_founded"] = 1.0
                metrics["family_office_aum"] = float(drow["family_office_aum"])
            min_vote = conn.execute(
                text("SELECT MIN(voting_pct) FROM sim_equity_holdings WHERE world_id = :wid AND holder_type = 'DYNASTY' AND holder_id = :did"),
                {"wid": world_id, "did": dynasty_id},
            ).scalar()
            if min_vote is not None:
                metrics["min_voting_pct"] = float(min_vote)
            succ_cnt = conn.execute(
                text("SELECT COUNT(*) FROM sim_chronicle_events WHERE world_id = :wid AND event_type = 'SUCCESSION'"),
                {"wid": world_id},
            ).scalar() or 0
            metrics["succession_completed"] = float(succ_cnt)

        if country_id:
            sc = conn.execute(
                text("""
                    SELECT food_reserve_days, debt_to_gdp, automation_growth,
                           energy_self_sufficiency, reserve_currency_share
                    FROM sim_countries
                    WHERE world_id = :wid AND country_id = :cid
                """),
                {"wid": world_id, "cid": country_id},
            ).mappings().first()
            if sc:
                for k, v in sc.items():
                    metrics[k] = float(v)

        return metrics


# =============================================================================
# 4. 서버 측 미해금 기능 차단 데코레이터 & FastAPI Dependency (Anti-Cheat)
# =============================================================================

def get_progression_engine() -> ProgressionEngine:
    return ProgressionEngine(tick_orchestrator.db_engine)


def require_feature_dep(feature_code: str) -> Callable[..., Any]:
    """
    FastAPI Depends() 전용 권한 차단 의존성.
    사용 예: dependencies=[Depends(require_feature_dep("COVERT_GREY_ZONE_OPS"))]
    """
    async def _guard(
        world_id: str,
        player_id: str = Query(..., description="권한 검증 대상 player_id"),
        prog: ProgressionEngine = Depends(get_progression_engine),
    ) -> dict[str, Any]:
        allowed, info = await run_in_threadpool(
            prog.check_feature_unlocked, world_id, player_id, feature_code
        )
        if not allowed:
            raise HTTPException(status_code=403, detail=info)
        return info

    return _guard


def require_unlocked_feature(
    feature_code: str,
    engine_provider: Callable[[], Engine] | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """
    동기/비동기 라우트 핸들러 및 서비스 메서드 범용 데코레이터.
    인자에서 world_id와 player_id(또는 req.player_id)를 추출해 미해금 기능 호출 시 403으로 차단한다.
    """
    def _extract_ids(bound_args: dict[str, Any]) -> tuple[str, str]:
        wid = bound_args.get("world_id")
        pid = bound_args.get("player_id")
        if not pid:
            for val in bound_args.values():
                if hasattr(val, "player_id") and val.player_id:
                    pid = val.player_id
                    break
        if not wid or not pid:
            raise HTTPException(
                status_code=400,
                detail="권한 검증을 위해 world_id와 player_id가 필요합니다.",
            )
        return str(wid), str(pid)

    def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        sig = inspect.signature(fn)

        def _get_engine() -> Engine:
            return engine_provider() if engine_provider else tick_orchestrator.db_engine

        if inspect.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def _async_wrapper(*args: Any, **kwargs: Any) -> Any:
                bound = sig.bind_partial(*args, **kwargs)
                bound.apply_defaults()
                wid, pid = _extract_ids(bound.arguments)
                prog = ProgressionEngine(_get_engine())
                allowed, info = await run_in_threadpool(
                    prog.check_feature_unlocked, wid, pid, feature_code
                )
                if not allowed:
                    raise HTTPException(status_code=403, detail=info)
                return await fn(*args, **kwargs)
            return _async_wrapper
        else:
            @functools.wraps(fn)
            def _sync_wrapper(*args: Any, **kwargs: Any) -> Any:
                bound = sig.bind_partial(*args, **kwargs)
                bound.apply_defaults()
                wid, pid = _extract_ids(bound.arguments)
                prog = ProgressionEngine(_get_engine())
                allowed, info = prog.check_feature_unlocked(wid, pid, feature_code)
                if not allowed:
                    raise HTTPException(status_code=403, detail=info)
                return fn(*args, **kwargs)
            return _sync_wrapper

    return _decorator


# =============================================================================
# 5. FastAPI 라우터 & WebSocket 승급 세리머니 패킷 연동
# =============================================================================

progression_router = APIRouter(prefix="/api/worlds/{world_id}", tags=["Tier Progression & Feature Gates"])


class EvaluateProgressionRequest(BaseModel):
    bonus_xp: float = Field(default=0.0, ge=0.0, le=5000.0)
    bonus_renown: float = Field(default=0.0, ge=0.0, le=200.0)


@progression_router.get(
    "/players/{player_id}/progression",
    response_model=ProgressionStatusResponse,
)
async def get_player_progression(
    world_id: str,
    player_id: str,
    prog: ProgressionEngine = Depends(get_progression_engine),
) -> ProgressionStatusResponse:
    """현재 티어, XP, 명성, 해금 기능, 잠긴 상위 기능 미리보기(해금 조건 포함) 조회."""
    return await run_in_threadpool(prog.get_status, world_id, player_id)


@progression_router.post(
    "/players/{player_id}/progression/evaluate",
    response_model=ProgressionEvalResult,
)
async def evaluate_progression_and_notify(
    world_id: str,
    player_id: str,
    req: EvaluateProgressionRequest | None = None,
    prog: ProgressionEngine = Depends(get_progression_engine),
    manager: WorldConnectionManager = Depends(get_ws_manager),
) -> ProgressionEvalResult:
    """
    목표 달성 및 Tier 1~5 승급을 자동 평가하고 WebSocket으로 실시간 세리머니 패킷 전송:
    - MILESTONE_COMPLETED: 목표 달성 플레이어 단독 전송
    - TIER_ASCENDED: 승급 플레이어 단독 전송 (세리머니 모달 + 해금 권한 목록)
    - WORLD_UPDATE: Tier 4 이상 대국/메가코프/킹메이커 등극 시 월드 전체 공표
    """
    req = req or EvaluateProgressionRequest()
    if req.bonus_xp or req.bonus_renown:
        raise HTTPException(403,"서버만 추가 보상을 지급할 수 있습니다.")
    res = await run_in_threadpool(
        prog.evaluate_player_progression,
        world_id,
        player_id,
        req.bonus_xp,
        req.bonus_renown,
    )

    for ms in res.newly_completed_milestones:
        await manager.send_to_player(
            world_id,
            player_id,
            "MILESTONE_COMPLETED",
            {
                "game_date": res.game_date,
                "goal_code": ms["goal_code"],
                "title": ms["title"],
                "reward_xp": ms.get("reward_xp"),
                "reward_trait": ms.get("reward_trait"),
            },
        )

    if res.ascended:
        await manager.send_to_player(
            world_id,
            player_id,
            "TIER_ASCENDED",
            {
                "game_date": res.game_date,
                "role_type": res.role_type,
                "old_tier": res.old_tier,
                "new_tier": res.new_tier,
                "new_tier_title_ko": res.new_tier_title_ko,
                "newly_unlocked_features": res.newly_unlocked_features,
                "traits_granted": res.traits_granted,
                "xp": res.xp,
                "renown": res.renown,
            },
        )

        # Tier 4(대륙 주도국·지주사·씽크탱크) 이상 등극은 국제질서 뉴스로 전체 브로드캐스트
        if res.new_tier >= 4:
            await manager.broadcast_world(
                world_id,
                "WORLD_UPDATE",
                {
                    "source": "TIER_ASCENSION",
                    "game_date": res.game_date,
                    "headline": f"국제 위상 변동: [{res.role_type}] 세력이 Tier {res.new_tier} '{res.new_tier_title_ko}' 등급으로 도약했습니다.",
                    "tier": res.new_tier,
                },
            )

    return res


# =============================================================================
# 6. 데코레이터 실사용 예시: 미해금 기능 차단 엔드포인트
# =============================================================================

class CovertOpRequest(BaseModel):
    player_id: str
    target_country_id: str
    operation_type: str = Field(default="ZERO_DAY_BACKDOOR")


@progression_router.post("/actions/covert-op")
@require_unlocked_feature("COVERT_GREY_ZONE_OPS")
async def execute_covert_operation(
    world_id: str,
    req: CovertOpRequest,
) -> dict[str, Any]:
    """
    NATION Tier 4에서 해금되는 회색지대 비인가 작전 엔드포인트 예시.
    Tier 1~3 플레이어가 클라이언트 UI를 우회해 직접 POST 호출해도 서버가 403 FEATURE_LOCKED로 차단한다.
    """
    return {
        "status": "AUTHORIZED",
        "world_id": world_id,
        "player_id": req.player_id,
        "target_country_id": req.target_country_id,
        "operation_type": req.operation_type,
    }
