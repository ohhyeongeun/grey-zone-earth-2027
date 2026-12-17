from __future__ import annotations

import calendar
import json
import os
import random
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Engine, create_engine, text

from corporate_engine import CorporationState, step_corporation_quarter
from dynasty_engine import EquityHolding, HeirCandidate, execute_dynasty_succession
from foundation_ai_engine import FoundationModelState, step_foundation_model_quarter

# 앞서 설계한 v2.1 / v2.3 도메인 엔진 임포트
from v21_engines import (
    BilateralCrisisState,
    DemographicState,
    EscalationStage,
    IntelReport,
    compute_laffer_revenue,
    evaluate_sovereign_finance,
    fuse_nato_intelligence,
    propagate_financial_contagion,
    step_demographics_annual,
    step_escalation_ladder,
)

# =============================================================================
# 1. 공통 유틸리티 (결정론적 RNG 직렬화 · 날짜 연산 · ID 생성)
# =============================================================================

def serialize_rng(rng: random.Random) -> str:
    """random.Random 내부 상태를 JSON 문자열로 직렬화 (저장/불러오기 100% 재현)."""
    version, internal_state, gauss_next = rng.getstate()
    return json.dumps({"v": version, "s": list(internal_state), "g": gauss_next})


def deserialize_rng(raw_json: str) -> random.Random:
    rng = random.Random()
    data = json.loads(raw_json)
    rng.setstate((data["v"], tuple(data["s"]), data["g"]))
    return rng


def add_months(iso_date: str, months: int) -> str:
    dt = date.fromisoformat(iso_date)
    total_m = dt.month - 1 + months
    year = dt.year + total_m // 12
    month = total_m % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return date(year, month, day).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


# =============================================================================
# 2. 응답 스키마 (Pydantic v2)
# =============================================================================

class TickRequest(BaseModel):
    quarters: int = Field(default=1, ge=1, le=20, description="연속 진행할 분기 수 (최대 5년)")


class TickHeadline(BaseModel):
    event_type: str
    headline: str
    impact: dict[str, Any]


class QuarterTickSummary(BaseModel):
    world_id: str
    previous_date: str
    current_date: str
    tick_count: int
    annual_tick_executed: bool
    countries_updated: int
    corporations_updated: int
    models_updated: int
    contagion_alerts: dict[str, float]
    successions_executed: list[str]
    dilemmas_created: int
    headlines: list[TickHeadline]


class IntelFusionResponse(BaseModel):
    case_id: str
    posterior_probability: float
    fused_source_grade: str
    fused_info_grade: int
    unique_origins_used: int
    duplicates_filtered: int
    modalities_corroborated: list[str]
    contradiction_index: float
    red_team_alert: bool


# =============================================================================
# 3. 분기 틱 오케스트레이터 핵심 클래스
# =============================================================================

@dataclass
class TickBuffers:
    """단일 분기 내 모듈 간 역연동 값을 임시 보관하는 인메모리 버퍼."""
    country_auto_boost: dict[str, float] = field(default_factory=dict)
    country_grid_stress: dict[str, float] = field(default_factory=dict)
    country_labor_delta: dict[str, float] = field(default_factory=dict)
    country_unrest_delta: dict[str, float] = field(default_factory=dict)
    corp_ai_capex: dict[str, float] = field(default_factory=dict)
    corp_ai_revenue: dict[str, float] = field(default_factory=dict)
    corp_ai_antitrust: dict[str, float] = field(default_factory=dict)
    corp_owns_deployed_ai: dict[str, bool] = field(default_factory=dict)
    headlines: list[TickHeadline] = field(default_factory=list)
    dilemmas_created: int = 0
    successions_executed: list[str] = field(default_factory=list)


class WorldTickOrchestrator:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.is_postgres = engine.dialect.name.startswith("postgresql")

    def advance_quarter(self, world_id: str) -> QuarterTickSummary:
        """단일 분기(+3개월)를 원자적 트랜잭션으로 실행."""
        with self.engine.begin() as conn:
            # 1) 월드 로드 및 행 잠금 (PostgreSQL 멀티플레이 동시성 보호)
            lock_clause = " FOR UPDATE" if self.is_postgres else ""
            world = conn.execute(
                text(f"SELECT * FROM sim_worlds WHERE world_id = :wid{lock_clause}"),
                {"wid": world_id},
            ).mappings().first()

            if not world:
                raise HTTPException(status_code=404, detail=f"World not found: {world_id}")

            prev_date = world["current_date"]
            next_date = add_months(prev_date, 3)
            next_tick = int(world["tick_count"]) + 1
            is_annual = (next_tick % 4 == 0)
            rng = deserialize_rng(world["rng_state_json"])
            buf = TickBuffers()

            # 2) 정책 시차 대기열(Policy Lag Queue) 발효 처리
            self._apply_policy_lag_queue(conn, world_id, next_date, buf)

            # 3) 양국 관계 위기 고조 사다리 & 해상 관문 운임 충격
            global_freight_delta = self._step_diplomacy_and_chokepoints(
                conn, world_id, next_date, rng, buf
            )

            # 4) 파운데이션 AI 모델 학습·배포 및 거시/전력/노동계 역연동 누적
            models_updated = self._step_foundation_models(
                conn, world_id, next_date, rng, buf
            )

            # 5) 기업 분기 재무제표·밸류에이션·체제 핵심 기업 판정
            corps_updated = self._step_corporations(
                conn, world_id, global_freight_delta, buf
            )

            # 6) 국가 래퍼 곡선·구축효과·신용등급 및 국제금융 위기 전염
            countries_updated, contagion_alerts = self._step_countries_macro_and_contagion(
                conn, world_id, next_date, buf
            )

            # 7) 연간 틱: 인구·연금 재정 절벽, 북극항로 기후 변화, 가문 노화 및 세대 승계
            if is_annual:
                self._step_annual_demographics_and_climate(conn, world_id, next_date, buf)
                self._step_annual_dynasties_and_succession(conn, world_id, next_date, rng, buf)

            # 8) 세계 비교 대시보드용 시계열 스냅샷(sim_metric_history) 적재
            self._record_metric_history(conn, world_id, next_date)

            # 9) 월드 메타 및 결정론적 RNG 상태 커밋
            conn.execute(
                text("""
                    UPDATE sim_worlds
                    SET current_date = :cdate,
                        tick_count = :tcount,
                        rng_state_json = :rng_state,
                        updated_at = :now
                    WHERE world_id = :wid
                """),
                {
                    "cdate": next_date,
                    "tcount": next_tick,
                    "rng_state": serialize_rng(rng),
                    "now": utc_now_iso(),
                    "wid": world_id,
                },
            )

            return QuarterTickSummary(
                world_id=world_id,
                previous_date=prev_date,
                current_date=next_date,
                tick_count=next_tick,
                annual_tick_executed=is_annual,
                countries_updated=countries_updated,
                corporations_updated=corps_updated,
                models_updated=models_updated,
                contagion_alerts=contagion_alerts,
                successions_executed=buf.successions_executed,
                dilemmas_created=buf.dilemmas_created,
                headlines=buf.headlines,
            )

    # -------------------------------------------------------------------------
    # Step 2: 정책 시차 대기열 발효
    # -------------------------------------------------------------------------
    def _apply_policy_lag_queue(
        self, conn: Connection, world_id: str, current_date: str, buf: TickBuffers
    ) -> None:
        rows = conn.execute(
            text("""
                SELECT queue_id, country_id, policy_code, effects_json
                FROM sim_policy_lag_queue
                WHERE world_id = :wid AND status = 'IN_LAG' AND effective_at <= :cdate
            """),
            {"wid": world_id, "cdate": current_date},
        ).mappings().all()

        for r in rows:
            eff = json.loads(r["effects_json"])
            if "nominal_tax_delta" in eff:
                conn.execute(
                    text("""
                        UPDATE sim_countries
                        SET nominal_tax_rate = MAX(0.05, MIN(0.85, nominal_tax_rate + :d))
                        WHERE world_id = :wid AND country_id = :cid
                    """),
                    {"d": float(eff["nominal_tax_delta"]), "wid": world_id, "cid": r["country_id"]},
                )
            if "retirement_age_delta" in eff:
                conn.execute(
                    text("""
                        UPDATE sim_demographics
                        SET retirement_age_delta = MAX(0.0, MIN(5.0, retirement_age_delta + :d))
                        WHERE world_id = :wid AND country_id = :cid
                    """),
                    {"d": float(eff["retirement_age_delta"]), "wid": world_id, "cid": r["country_id"]},
                )

            conn.execute(
                text("UPDATE sim_policy_lag_queue SET status = 'ACTIVE' WHERE queue_id = :qid"),
                {"qid": r["queue_id"]},
            )
            self._log_chronicle(
                conn, world_id, current_date, "POLICY",
                f"[{r['country_id']}] 정책 시차 완료 — {r['policy_code']} 정식 발효",
                [r["country_id"]], eff, buf,
            )

    # -------------------------------------------------------------------------
    # Step 3: 위기 고조 사다리 & 해상 관문 충격
    # -------------------------------------------------------------------------
    def _step_diplomacy_and_chokepoints(
        self, conn: Connection, world_id: str, current_date: str, rng: random.Random, buf: TickBuffers
    ) -> float:
        rels = conn.execute(
            text("""
                SELECT r.*, ca.ai_doctrine AS doc_a, cb.ai_doctrine AS doc_b
                FROM sim_bilateral_relations r
                JOIN sim_countries ca ON ca.world_id = r.world_id AND ca.country_id = r.country_a
                JOIN sim_countries cb ON cb.world_id = r.world_id AND cb.country_id = r.country_b
                WHERE r.world_id = :wid
            """),
            {"wid": world_id},
        ).mappings().all()

        doctrine_hawk = {
            "REVISIONIST": 1.55,
            "REALIST": 1.15,
            "MERCANTILIST": 1.00,
            "NON_ALIGNED": 0.80,
            "LIBERAL_INSTITUTIONALIST": 0.65,
        }
        high_crisis_count = 0

        for rel in rels:
            state = BilateralCrisisState(
                stage=EscalationStage(int(rel["escalation_stage"])),
                tension=float(rel["tension"]),
                hotline_integrity=float(rel["hotline_integrity"]),
                intel_fog=float(rel["intel_fog"]),
                backchannel_active=bool(rel["backchannel_active"]),
            )
            hawk = 0.5 * (
                doctrine_hawk.get(rel["doc_a"], 1.0) + doctrine_hawk.get(rel["doc_b"], 1.0)
            )
            # 자연 완화/마찰 드리프트
            drift = 0.8 if state.stage >= EscalationStage.GREY_ZONE_FRICTION else -0.5
            ev = step_escalation_ladder(state, tension_delta=drift, hawkish_factor=hawk, opsec_level=0.72, rng=rng)

            conn.execute(
                text("""
                    UPDATE sim_bilateral_relations
                    SET tension = :ten, escalation_stage = :stg, backchannel_active = :bc
                    WHERE world_id = :wid AND country_a = :ca AND country_b = :cb
                """),
                {
                    "ten": ev.next_state.tension,
                    "stg": int(ev.next_state.stage),
                    "bc": 1 if ev.next_state.backchannel_active else 0,
                    "wid": world_id,
                    "ca": rel["country_a"],
                    "cb": rel["country_b"],
                },
            )

            if ev.next_state.stage >= EscalationStage.LIMITED_CONFLICT:
                high_crisis_count += 1

            if ev.miscalculation_occurred or ev.next_state.stage != state.stage:
                self._log_chronicle(
                    conn, world_id, current_date, "CRISIS",
                    f"{rel['country_a']}-{rel['country_b']} 위기 단계 전이: {ev.next_state.stage.name}"
                    + (" (전략적 오판 발생)" if ev.miscalculation_occurred else ""),
                    [rel["country_a"], rel["country_b"]],
                    {"tension": ev.next_state.tension, "miscalculation": ev.miscalculation_occurred},
                    buf,
                )

        # 해상 관문 평균 운임 변동률 산출 (분쟁 건수 반영)
        choke_avg = conn.execute(
            text("SELECT AVG(freight_cost_mult) FROM sim_maritime_chokepoints WHERE world_id = :wid"),
            {"wid": world_id},
        ).scalar()
        base_mult = float(choke_avg) if choke_avg is not None else 1.0
        return round((base_mult - 1.0) + high_crisis_count * 0.08, 4)

    # -------------------------------------------------------------------------
    # Step 4: 파운데이션 AI 모델 스케일링 & 거시 역연동
    # -------------------------------------------------------------------------
    def _step_foundation_models(
        self, conn: Connection, world_id: str, current_date: str, rng: random.Random, buf: TickBuffers
    ) -> int:
        rows = conn.execute(
            text("""
                SELECT fm.*, c.hq_country_id, sc.power_grid_spare_gw
                FROM sim_foundation_models fm
                JOIN sim_corporations c ON c.corp_id = fm.owner_corp_id
                JOIN sim_countries sc ON sc.world_id = fm.world_id AND sc.country_id = c.hq_country_id
                WHERE fm.world_id = :wid AND fm.status IN ('TRAINING', 'DEPLOYED', 'COMPROMISED')
            """),
            {"wid": world_id},
        ).mappings().all()

        # 국가별 잔여 전력망 추적 (같은 국가 내 여러 AI 랩이 전력망 경합)
        spare_grid_map: dict[str, float] = {}
        for r in rows:
            cid = r["hq_country_id"]
            if cid not in spare_grid_map:
                spare_grid_map[cid] = float(r["power_grid_spare_gw"])

            m_state = FoundationModelState(
                model_id=r["model_id"],
                generation=int(r["generation"]),
                status=r["status"],
                compute_pflops=float(r["compute_pflops"]),
                power_gw_secured=float(r["power_gw_secured"]),
                data_quality_index=float(r["data_quality_index"]),
                alignment_safety_score=float(r["alignment_safety_score"]),
                research_talent_index=float(r["research_talent_index"]),
                training_progress_pct=float(r["training_progress_pct"]),
                deployment_strategy=r["deployment_strategy"],
                cyber_weight_security=float(r["cyber_weight_security"]),
                global_adoption_pct=float(r["global_adoption_pct"]),
            )
            rep = step_foundation_model_quarter(
                model=m_state,
                country_spare_grid_gw=spare_grid_map[cid],
                chip_export_sanction=0.0,
                adversary_cyber_intensity=0.85,
                retraining_policy_level=0.35,
                rng=rng,
            )
            spare_grid_map[cid] = max(0.0, spare_grid_map[cid] - rep.grid_power_drawn_gw)

            conn.execute(
                text("""
                    UPDATE sim_foundation_models
                    SET status = :st,
                        training_progress_pct = :prog,
                        global_adoption_pct = :adopt,
                        macro_automation_boost = :auto_b
                    WHERE model_id = :mid
                """),
                {
                    "st": rep.next_state.status,
                    "prog": rep.next_state.training_progress_pct,
                    "adopt": rep.next_state.global_adoption_pct,
                    "auto_b": rep.macro_automation_boost,
                    "mid": r["model_id"],
                },
            )

            # 거시·기업 역연동 버퍼 적재
            corp_id = r["owner_corp_id"]
            buf.country_auto_boost[cid] = buf.country_auto_boost.get(cid, 0.0) + rep.macro_automation_boost
            buf.country_grid_stress[cid] = buf.country_grid_stress.get(cid, 0.0) + rep.grid_stress_price_delta
            buf.country_labor_delta[cid] = buf.country_labor_delta.get(cid, 0.0) + rep.labor_approval_delta
            buf.country_unrest_delta[cid] = buf.country_unrest_delta.get(cid, 0.0) + rep.unrest_delta
            buf.corp_ai_capex[corp_id] = buf.corp_ai_capex.get(corp_id, 0.0) + rep.quarterly_capex_required
            buf.corp_ai_revenue[corp_id] = buf.corp_ai_revenue.get(corp_id, 0.0) + rep.quarterly_ai_revenue
            buf.corp_ai_antitrust[corp_id] = buf.corp_ai_antitrust.get(corp_id, 0.0) + rep.antitrust_delta
            if rep.next_state.status == "DEPLOYED":
                buf.corp_owns_deployed_ai[corp_id] = True

            if m_state.status == "TRAINING" and rep.next_state.status == "DEPLOYED":
                self._log_chronicle(
                    conn, world_id, current_date, "AI_BREAKTHROUGH",
                    f"파운데이션 모델 [{r['model_name']}] Gen-{r['generation']} 학습 완료 및 상용 배포",
                    [corp_id, cid], {"strategy": r["deployment_strategy"]}, buf,
                )

            if rep.weight_theft_occurred:
                self._create_dilemma(
                    conn, world_id, current_date, "AI_SAFETY", "WEIGHT_THEFT_CRISIS",
                    {
                        "model_id": r["model_id"],
                        "options": [
                            {"key": "OPEN_WEIGHT_PIVOT", "label": "오픈웨이트 전면 공개로 탈취 무력화"},
                            {"key": "COVERT_TRACE", "label": "은밀한 워터마크 역추적 및 외교 항의"},
                        ],
                    },
                    buf,
                )
                self._log_chronicle(
                    conn, world_id, current_date, "CRISIS",
                    f"경보: [{r['model_name']}] Zero-Day 가중치 탈취 탐지 — 모델 보안 훼손",
                    [corp_id, cid], {"model_id": r["model_id"]}, buf,
                )

        return len(rows)

    # -------------------------------------------------------------------------
    # Step 5: 기업 분기 재무제표 및 체제 핵심 기업 판정
    # -------------------------------------------------------------------------
    def _step_corporations(
        self, conn: Connection, world_id: str, freight_delta: float, buf: TickBuffers
    ) -> int:
        corps = conn.execute(
            text("""
                SELECT c.*,
                       sc.gdp_nominal, sc.gdp_growth_rate, sc.bond_yield_10y,
                       sc.nominal_tax_rate, sc.cbam_tariff_active, sc.carbon_intensity,
                       (SELECT COUNT(*) FROM sim_corporations sub WHERE sub.parent_corp_id = c.corp_id) AS sub_cnt
                FROM sim_corporations c
                JOIN sim_countries sc ON sc.world_id = c.world_id AND sc.country_id = c.hq_country_id
                WHERE c.world_id = :wid
            """),
            {"wid": world_id},
        ).mappings().all()

        for c in corps:
            cid = c["hq_country_id"]
            corp_id = c["corp_id"]
            ai_rev = buf.corp_ai_revenue.get(corp_id, 0.0)
            ai_capex = buf.corp_ai_capex.get(corp_id, 0.0)
            ai_anti = buf.corp_ai_antitrust.get(corp_id, 0.0)

            state = CorporationState(
                corp_id=corp_id,
                industry=c["industry"],
                lifecycle_stage=c["lifecycle_stage"],
                base_quarterly_revenue=float(c["quarterly_revenue"]) + ai_rev,
                rd_capex_budget=float(c["quarterly_rd_capex"]) + ai_capex,
                cash_balance=float(c["cash_balance"]),
                total_debt=float(c["total_debt"]),
                backlog_value=float(c["backlog_value"]),
                is_public=bool(c["is_public"]),
                antitrust_pressure=min(100.0, max(0.0, float(c["antitrust_pressure"]) + ai_anti)),
                vertical_subsidiaries=int(c["sub_cnt"]),
                owns_deployed_ai=buf.corp_owns_deployed_ai.get(corp_id, False),
            )
            cbam = (0.04 * float(c["carbon_intensity"])) if int(c["cbam_tariff_active"]) == 1 else 0.0
            rep = step_corporation_quarter(
                corp=state,
                country_gdp_nominal=float(c["gdp_nominal"]),
                country_gdp_growth=float(c["gdp_growth_rate"]),
                country_bond_yield_10y=float(c["bond_yield_10y"]),
                country_tax_rate=float(c["nominal_tax_rate"]),
                energy_price_delta=buf.country_grid_stress.get(cid, 0.0),
                freight_cost_delta=freight_delta,
                cbam_tariff_rate=cbam,
            )

            conn.execute(
                text("""
                    UPDATE sim_corporations
                    SET lifecycle_stage = :stg,
                        is_systemically_important = :sys,
                        quarterly_revenue = :rev,
                        quarterly_cogs = :cogs,
                        quarterly_interest_exp = :iexp,
                        quarterly_net_income = :ni,
                        cash_balance = :cash,
                        market_cap = :mcap,
                        backlog_value = :blog,
                        antitrust_pressure = :anti
                    WHERE corp_id = :cid
                """),
                {
                    "stg": rep.next_state.lifecycle_stage,
                    "sys": 1 if rep.is_systemically_important else 0,
                    "rev": rep.quarterly_revenue,
                    "cogs": rep.quarterly_cogs,
                    "iexp": rep.quarterly_interest_exp,
                    "ni": rep.quarterly_net_income,
                    "cash": rep.next_state.cash_balance,
                    "mcap": rep.market_cap,
                    "blog": rep.next_state.backlog_value,
                    "anti": rep.next_state.antitrust_pressure,
                    "cid": corp_id,
                },
            )
        return len(corps)

    # -------------------------------------------------------------------------
    # Step 6: 국가 래퍼 곡선 · 구축효과 · 신용등급 · 국제금융 위기 전염
    # -------------------------------------------------------------------------
    def _step_countries_macro_and_contagion(
        self, conn: Connection, world_id: str, current_date: str, buf: TickBuffers
    ) -> tuple[int, dict[str, float]]:
        rows = conn.execute(
            text("""
                SELECT sc.*, sp.rule_of_law, sp.unrest_level, sp.interest_groups_json,
                       sd.pension_gdp_ratio, sd.healthcare_gdp_ratio
                FROM sim_countries sc
                JOIN sim_politics sp ON sp.world_id = sc.world_id AND sp.country_id = sc.country_id
                JOIN sim_demographics sd ON sd.world_id = sc.world_id AND sd.country_id = sc.country_id
                WHERE sc.world_id = :wid
            """),
            {"wid": world_id},
        ).mappings().all()

        emissions: dict[str, float] = {}
        fx_adequacy: dict[str, float] = {}
        pending_updates: dict[str, dict[str, Any]] = {}

        for r in rows:
            cid = r["country_id"]
            gdp = float(r["gdp_nominal"])
            auto_growth = min(0.09, float(r["automation_growth"]) + buf.country_auto_boost.get(cid, 0.0))

            # 6-1) 래퍼 곡선 세수 계산
            laffer = compute_laffer_revenue(
                gdp=gdp,
                nominal_tax_rate=float(r["nominal_tax_rate"]),
                rule_of_law=float(r["rule_of_law"]),
                capital_openness=float(r["capital_openness"]),
            )

            # 재정수지 = 실효세수율 - (의무지출[연금+의료] + 기본 재량지출 14%)
            mandatory_ratio = float(r["pension_gdp_ratio"]) + float(r["healthcare_gdp_ratio"])
            fiscal_balance = laffer.effective_tax_rate - (mandatory_ratio + 0.14)
            debt_to_gdp = max(0.0, float(r["debt_to_gdp"]) - fiscal_balance / 4.0)

            # AI 도입에 따른 정치·노동계 반발 반영
            unrest = min(100.0, max(0.0, float(r["unrest_level"]) + buf.country_unrest_delta.get(cid, 0.0)))
            pol_stability = max(0.05, 1.0 - unrest / 120.0)
            groups = json.loads(r["interest_groups_json"])
            groups["labor"] = round(
                min(100.0, max(0.0, float(groups.get("labor", 50.0)) + buf.country_labor_delta.get(cid, 0.0))),
                2,
            )

            # 6-2) 구축효과 · 국채금리 · 신용등급 산출
            inflation = max(-0.02, float(r["inflation_rate"]) + buf.country_grid_stress.get(cid, 0.0) * 0.15)
            fin = evaluate_sovereign_finance(
                debt_to_gdp=debt_to_gdp,
                fiscal_deficit_ratio=max(0.0, -fiscal_balance),
                policy_rate=float(r["policy_interest_rate"]),
                inflation=inflation,
                political_stability=pol_stability,
                cb_independence=float(r["cb_independence"]),
                reserve_currency_share=float(r["reserve_currency_share"]),
                capacity_utilization=float(r["capacity_utilization"]),
            )

            # 분기 실질 GDP 성장 반영 (잠재성장률 - 구축효과 - 자본이탈)
            ann_growth = float(r["potential_gdp_growth"]) - fin.crowding_out_gdp_ratio * 0.45 - laffer.capital_flight_rate * 0.5
            next_gdp = max(0.1, gdp * (1.0 + ann_growth / 4.0))

            emissions[cid] = fin.contagion_emission
            fx_adequacy[cid] = min(1.0, float(r["fx_reserves_usd_bn"]) / max(10.0, gdp * 0.25))
            pending_updates[cid] = {
                "gdp": round(next_gdp, 3),
                "g_rate": round(ann_growth, 4),
                "inf": round(inflation, 4),
                "yield10": fin.bond_yield,
                "spread": fin.sovereign_spread,
                "rating": fin.credit_rating,
                "debt": round(debt_to_gdp, 4),
                "fbal": round(fiscal_balance, 4),
                "shadow": laffer.shadow_economy_ratio,
                "auto_g": round(auto_growth, 5),
                "unrest": round(unrest, 2),
                "groups": json.dumps(groups, ensure_ascii=False),
                "prev_rating": r["credit_rating"],
            }

        # 6-3) 국제금융 위기 전염 행렬 적용
        exposure_rows = conn.execute(
            text("SELECT country_a, country_b, trade_finance_exposure FROM sim_bilateral_relations WHERE world_id = :wid"),
            {"wid": world_id},
        ).mappings().all()

        exposure_matrix: dict[str, dict[str, float]] = {cid: {} for cid in pending_updates}
        for er in exposure_rows:
            a, b, w = er["country_a"], er["country_b"], float(er["trade_finance_exposure"])
            if a in exposure_matrix:
                exposure_matrix[a][b] = w
            if b in exposure_matrix:
                exposure_matrix[b][a] = w

        contagion_shocks = propagate_financial_contagion(emissions, exposure_matrix, fx_adequacy)
        active_alerts = {k: v for k, v in contagion_shocks.items() if v > 0.005}

        for cid, u in pending_updates.items():
            shock = contagion_shocks.get(cid, 0.0)
            conn.execute(
                text("""
                    UPDATE sim_countries
                    SET gdp_nominal = :gdp,
                        gdp_growth_rate = :g_rate,
                        inflation_rate = :inf,
                        bond_yield_10y = :yield10,
                        sovereign_spread = :spread,
                        credit_rating = :rating,
                        debt_to_gdp = :debt,
                        fiscal_balance_ratio = :fbal,
                        shadow_economy_ratio = :shadow,
                        automation_growth = :auto_g
                    WHERE world_id = :wid AND country_id = :cid
                """),
                {
                    "gdp": u["gdp"],
                    "g_rate": u["g_rate"],
                    "inf": u["inf"],
                    "yield10": round(u["yield10"] + shock, 4),
                    "spread": round(u["spread"] + shock, 4),
                    "rating": u["rating"],
                    "debt": u["debt"],
                    "fbal": u["fbal"],
                    "shadow": u["shadow"],
                    "auto_g": u["auto_g"],
                    "wid": world_id,
                    "cid": cid,
                },
            )
            conn.execute(
                text("""
                    UPDATE sim_politics
                    SET unrest_level = :unrest, interest_groups_json = :groups
                    WHERE world_id = :wid AND country_id = :cid
                """),
                {"unrest": u["unrest"], "groups": u["groups"], "wid": world_id, "cid": cid},
            )

            if u["rating"] != u["prev_rating"]:
                self._log_chronicle(
                    conn, world_id, current_date, "MACRO",
                    f"[{cid}] 국가신용등급 변동: {u['prev_rating']} -> {u['rating']}",
                    [cid], {"bond_yield_10y": round(u["yield10"] + shock, 4)}, buf,
                )

        return len(pending_updates), active_alerts

    # -------------------------------------------------------------------------
    # Step 7A: 연간 인구·연금 재정 절벽 & 북극항로 기후 업데이트
    # -------------------------------------------------------------------------
    def _step_annual_demographics_and_climate(
        self, conn: Connection, world_id: str, current_date: str, buf: TickBuffers
    ) -> None:
        rows = conn.execute(
            text("""
                SELECT sd.*, sc.gdp_nominal, sc.automation_growth, sp.rule_of_law
                FROM sim_demographics sd
                JOIN sim_countries sc ON sc.world_id = sd.world_id AND sc.country_id = sd.country_id
                JOIN sim_politics sp ON sp.world_id = sd.world_id AND sp.country_id = sd.country_id
                WHERE sd.world_id = :wid
            """),
            {"wid": world_id},
        ).mappings().all()

        for r in rows:
            total_pop_m = max(0.01, float(r["pop_youth_m"]) + float(r["pop_working_m"]) + float(r["pop_elderly_m"]))
            gdp_pc = (float(r["gdp_nominal"]) * 1000.0) / total_pop_m

            d_state = DemographicState(
                youth=float(r["pop_youth_m"]),
                working=float(r["pop_working_m"]),
                elderly=float(r["pop_elderly_m"]),
                tfr=float(r["tfr"]),
                life_expectancy=float(r["life_expectancy"]),
                pension_replacement=float(r["pension_replacement"]),
            )
            rep = step_demographics_annual(
                state=d_state,
                gdp_per_capita=gdp_pc,
                rd_index=0.65,
                rule_of_law=float(r["rule_of_law"]),
                peer_avg_utility=1.15,
                retirement_age_delta=float(r["retirement_age_delta"]),
                net_immigration_rate=float(r["net_immigration_rate"]),
                automation_growth=float(r["automation_growth"]),
            )

            conn.execute(
                text("""
                    UPDATE sim_demographics
                    SET pop_youth_m = :y, pop_working_m = :w, pop_elderly_m = :e,
                        oadr = :oadr, pension_gdp_ratio = :pen, healthcare_gdp_ratio = :hc,
                        brain_drain_tfp_delta = :bd
                    WHERE world_id = :wid AND country_id = :cid
                """),
                {
                    "y": rep.next_state.youth,
                    "w": rep.next_state.working,
                    "e": rep.next_state.elderly,
                    "oadr": rep.oadr,
                    "pen": rep.pension_gdp_ratio,
                    "hc": rep.healthcare_gdp_ratio,
                    "bd": rep.brain_drain_tfp_delta,
                    "wid": world_id,
                    "cid": r["country_id"],
                },
            )
            conn.execute(
                text("""
                    UPDATE sim_countries SET potential_gdp_growth = :pg
                    WHERE world_id = :wid AND country_id = :cid
                """),
                {"pg": rep.potential_gdp_growth, "wid": world_id, "cid": r["country_id"]},
            )

        # 기후 변화에 따른 북극항로(NSR) 연간 항행 가능 개월 점진 확대 (최대 9.5개월)
        conn.execute(
            text("UPDATE sim_worlds SET arctic_nsr_months = MIN(9.5, arctic_nsr_months + 0.12) WHERE world_id = :wid"),
            {"wid": world_id},
        )

    # -------------------------------------------------------------------------
    # Step 7B: 연간 가문 노화 · 상속세 · 세대 승계
    # -------------------------------------------------------------------------
    def _step_annual_dynasties_and_succession(
        self, conn: Connection, world_id: str, current_date: str, rng: random.Random, buf: TickBuffers
    ) -> None:
        cur_year = date.fromisoformat(current_date).year
        dynasties = conn.execute(
            text("""
                SELECT d.*, ch.birth_year, ch.health, sc.inheritance_tax_rate, sp.rule_of_law
                FROM sim_dynasties d
                JOIN sim_characters ch ON ch.character_id = d.head_character_id
                JOIN sim_countries sc ON sc.world_id = d.world_id AND sc.country_id = d.hq_country_id
                JOIN sim_politics sp ON sp.world_id = d.world_id AND sp.country_id = d.hq_country_id
                WHERE d.world_id = :wid
            """),
            {"wid": world_id},
        ).mappings().all()

        for d in dynasties:
            age = cur_year - int(d["birth_year"])
            new_health = max(0.0, float(d["health"]) - (4.5 if age >= 70 else 1.5))
            conn.execute(
                text("UPDATE sim_characters SET health = :h WHERE character_id = :cid"),
                {"h": round(new_health, 1), "cid": d["head_character_id"]},
            )

            # 은퇴·승계 임계 조건 (건강 20 이하 또는 78세 이상)
            if new_health > 20.0 and age < 78:
                continue

            member_rows = conn.execute(
                text("""
                    SELECT dm.*, ch.skills_json
                    FROM sim_dynasty_members dm
                    JOIN sim_characters ch ON ch.character_id = dm.character_id
                    WHERE dm.dynasty_id = :did AND ch.is_alive = 1 AND dm.character_id <> :head
                """),
                {"did": d["dynasty_id"], "head": d["head_character_id"]},
            ).mappings().all()

            if not member_rows:
                continue

            candidates: list[HeirCandidate] = []
            for m in member_rows:
                skills = json.loads(m["skills_json"])
                avg_skill = sum(float(v) for v in skills.values()) / max(1, len(skills))
                candidates.append(HeirCandidate(
                    character_id=m["character_id"],
                    is_designated_heir=bool(m["is_designated_heir"]),
                    competence_score=avg_skill,
                    loyalty=float(m["loyalty"]),
                    rivalry_score=float(m["rivalry_score"]),
                ))

            holding_rows = conn.execute(
                text("""
                    SELECT eh.target_corp_id, eh.equity_pct, eh.voting_pct, c.market_cap
                    FROM sim_equity_holdings eh
                    JOIN sim_corporations c ON c.corp_id = eh.target_corp_id
                    WHERE eh.world_id = :wid AND eh.holder_type = 'DYNASTY' AND eh.holder_id = :did
                """),
                {"wid": world_id, "did": d["dynasty_id"]},
            ).mappings().all()

            holdings = [
                EquityHolding(
                    target_corp_id=h["target_corp_id"],
                    corp_market_cap=float(h["market_cap"]),
                    equity_pct=float(h["equity_pct"]),
                    voting_pct=float(h["voting_pct"]),
                )
                for h in holding_rows
            ]

            outcome = execute_dynasty_succession(
                family_office_aum=float(d["family_office_aum"]),
                governance_vehicle=d["governance_vehicle"],
                holdings=holdings,
                members=candidates,
                country_inheritance_tax=float(d["inheritance_tax_rate"]),
                country_rule_of_law=float(d["rule_of_law"]),
                rng=rng,
            )

            # 가문 당주 이양 및 지분율·시총 충격 반영
            conn.execute(
                text("""
                    UPDATE sim_dynasties
                    SET head_character_id = :new_head, family_office_aum = :aum
                    WHERE dynasty_id = :did
                """),
                {
                    "new_head": outcome.new_head_character_id,
                    "aum": outcome.remaining_family_office_aum,
                    "did": d["dynasty_id"],
                },
            )
            conn.execute(
                text("UPDATE sim_characters SET is_alive = 0 WHERE character_id = :old_head"),
                {"old_head": d["head_character_id"]},
            )
            # 개인 플레이어가 선대 당주를 조종 중이었다면 후계자로 제어권 연속 이양
            conn.execute(
                text("""
                    UPDATE sim_players
                    SET controlled_id = :new_head
                    WHERE world_id = :wid AND role_type = 'INDIVIDUAL' AND controlled_id = :old_head
                """),
                {"new_head": outcome.new_head_character_id, "wid": world_id, "old_head": d["head_character_id"]},
            )

            for uh in outcome.updated_holdings:
                conn.execute(
                    text("""
                        UPDATE sim_equity_holdings
                        SET equity_pct = :eq, voting_pct = :vt
                        WHERE world_id = :wid AND holder_type = 'DYNASTY'
                          AND holder_id = :did AND target_corp_id = :tcid
                    """),
                    {
                        "eq": uh.equity_pct, "vt": uh.voting_pct,
                        "wid": world_id, "did": d["dynasty_id"], "tcid": uh.target_corp_id,
                    },
                )
                if outcome.market_cap_shock_pct != 0.0:
                    conn.execute(
                        text("UPDATE sim_corporations SET market_cap = market_cap * :mult WHERE corp_id = :tcid"),
                        {"mult": 1.0 + outcome.market_cap_shock_pct, "tcid": uh.target_corp_id},
                    )

            buf.successions_executed.append(d["dynasty_id"])
            self._log_chronicle(
                conn, world_id, current_date, "SUCCESSION",
                f"[{d['dynasty_name']}] 세대 승계 완료 — 상속세 ${outcome.total_tax_due:.2f}B 부과",
                [d["dynasty_id"], outcome.new_head_character_id],
                {
                    "sibling_war": outcome.sibling_war_triggered,
                    "activist_raid": outcome.activist_raid_triggered,
                    "tax_scandal": outcome.tax_scandal_triggered,
                },
                buf,
            )

            if outcome.sibling_war_triggered or outcome.activist_raid_triggered:
                self._create_dilemma(
                    conn, world_id, current_date, "DYNASTY", "SUCCESSION_CONTROL_CRISIS",
                    {
                        "dynasty_id": d["dynasty_id"],
                        "sibling_war": outcome.sibling_war_triggered,
                        "activist_raid": outcome.activist_raid_triggered,
                        "options": [
                            {"key": "WHITE_KNIGHT", "label": "우호 재계 가문과 백기사 지분 동맹 체결"},
                            {"key": "BUYOUT_RIVAL", "label": "패밀리오피스 자산으로 경쟁 지분 전량 매입"},
                        ],
                    },
                    buf,
                )

    # -------------------------------------------------------------------------
    # Step 8: 시계열 비교 적재 · 연대기 · 딜레마 헬퍼
    # -------------------------------------------------------------------------
    def _record_metric_history(self, conn: Connection, world_id: str, game_date: str) -> None:
        rows = conn.execute(
            text("""
                SELECT sc.country_id, sc.gdp_nominal, sc.debt_to_gdp,
                       sc.inflation_rate, sc.bond_yield_10y, sd.oadr
                FROM sim_countries sc
                JOIN sim_demographics sd ON sd.world_id = sc.world_id AND sd.country_id = sc.country_id
                WHERE sc.world_id = :wid
            """),
            {"wid": world_id},
        ).mappings().all()

        insert_stmt = text("""
            INSERT INTO sim_metric_history (world_id, entity_id, metric_code, game_date, sim_value)
            VALUES (:wid, :eid, :mcode, :gdate, :val)
            ON CONFLICT (world_id, entity_id, metric_code, game_date)
            DO UPDATE SET sim_value = EXCLUDED.sim_value
        """)
        payload = []
        for r in rows:
            for mcode, col in [
                ("GDP_NOMINAL", "gdp_nominal"),
                ("DEBT_TO_GDP", "debt_to_gdp"),
                ("INFLATION_RATE", "inflation_rate"),
                ("BOND_YIELD_10Y", "bond_yield_10y"),
                ("OADR", "oadr"),
            ]:
                payload.append({
                    "wid": world_id, "eid": r["country_id"], "mcode": mcode,
                    "gdate": game_date, "val": float(r[col]),
                })
        if payload:
            conn.execute(insert_stmt, payload)

    def _log_chronicle(
        self, conn: Connection, world_id: str, game_date: str, event_type: str,
        headline: str, actors: list[str], impact: dict[str, Any], buf: TickBuffers
    ) -> None:
        conn.execute(
            text("""
                INSERT INTO sim_chronicle_events
                (chronicle_id, world_id, game_date, event_type, headline, actor_ids_json, impact_summary_json)
                VALUES (:id, :wid, :gdate, :etype, :hl, :actors, :imp)
            """),
            {
                "id": new_id("chr"), "wid": world_id, "gdate": game_date,
                "etype": event_type, "hl": headline,
                "actors": json.dumps(actors, ensure_ascii=False),
                "imp": json.dumps(impact, ensure_ascii=False),
            },
        )
        buf.headlines.append(TickHeadline(event_type=event_type, headline=headline, impact=impact))

    def _create_dilemma(
        self, conn: Connection, world_id: str, game_date: str, category: str,
        event_code: str, options: dict[str, Any], buf: TickBuffers
    ) -> None:
        player = conn.execute(
            text("SELECT player_id FROM sim_players WHERE world_id = :wid LIMIT 1"),
            {"wid": world_id},
        ).scalar()
        if not player:
            return
        conn.execute(
            text("""
                INSERT INTO sim_dilemma_instances
                (instance_id, world_id, target_player_id, event_code, category, status, options_json, triggered_at_date)
                VALUES (:id, :wid, :pid, :ecode, :cat, 'PENDING', :opts, :gdate)
            """),
            {
                "id": new_id("dil"), "wid": world_id, "pid": player,
                "ecode": event_code, "cat": category,
                "opts": json.dumps(options, ensure_ascii=False), "gdate": game_date,
            },
        )
        buf.dilemmas_created += 1

    # -------------------------------------------------------------------------
    # 실시간/온디맨드: NATO 첩보 교차 검증 (A~F / 1~6)
    # -------------------------------------------------------------------------
    def fuse_case_intelligence(self, world_id: str, case_id: str) -> IntelFusionResponse:
        with self.engine.begin() as conn:
            rows = conn.execute(
                text("""
                    SELECT report_id, origin_hash, modality, source_grade, info_grade, polarity
                    FROM sim_intel_reports
                    WHERE world_id = :wid AND case_id = :cid
                """),
                {"wid": world_id, "cid": case_id},
            ).mappings().all()

            if not rows:
                raise HTTPException(status_code=404, detail=f"Intel case not found: {case_id}")

            reports = [
                IntelReport(
                    report_id=r["report_id"],
                    origin_hash=r["origin_hash"],
                    modality=r["modality"],
                    source_grade=r["source_grade"],
                    info_grade=int(r["info_grade"]),
                    polarity=int(r["polarity"]),
                )
                for r in rows
            ]
            fused = fuse_nato_intelligence(reports)

            conn.execute(
                text("""
                    UPDATE sim_intel_reports
                    SET posterior_prob = :pp,
                        contradiction_index = :ci,
                        red_team_alert = :rta
                    WHERE world_id = :wid AND case_id = :cid
                """),
                {
                    "pp": fused.posterior_probability,
                    "ci": fused.contradiction_index,
                    "rta": 1 if fused.red_team_alert else 0,
                    "wid": world_id,
                    "cid": case_id,
                },
            )
            return IntelFusionResponse(
                case_id=case_id,
                posterior_probability=fused.posterior_probability,
                fused_source_grade=fused.fused_source_grade,
                fused_info_grade=fused.fused_info_grade,
                unique_origins_used=fused.unique_origins_used,
                duplicates_filtered=fused.duplicates_filtered,
                modalities_corroborated=fused.modalities_corroborated,
                contradiction_index=fused.contradiction_index,
                red_team_alert=fused.red_team_alert,
            )


# =============================================================================
# 4. FastAPI 라우터 & 앱 바인딩
# =============================================================================

DATABASE_URL = os.environ.get("GREY_ZONE_DATABASE", "sqlite:///./grey_zone_earth2027.db")
# PostgreSQL 전환 시: "postgresql+psycopg://user:pass@localhost:5432/grey_zone"
db_engine = create_engine(DATABASE_URL, future=True)


def get_orchestrator() -> WorldTickOrchestrator:
    return WorldTickOrchestrator(db_engine)


router = APIRouter(prefix="/api/worlds/{world_id}", tags=["Simulation Orchestrator"])


@router.post("/tick/quarter", response_model=list[QuarterTickSummary])
def run_quarterly_tick(
    world_id: str,
    req: TickRequest,
    orch: WorldTickOrchestrator = Depends(get_orchestrator),
) -> list[QuarterTickSummary]:
    """지정한 분기 수만큼 시뮬레이션을 순차 실행하고 각 분기 요약 반환."""
    return [orch.advance_quarter(world_id) for _ in range(req.quarters)]


@router.post("/intel/{case_id}/fuse", response_model=IntelFusionResponse)
def fuse_intel_case(
    world_id: str,
    case_id: str,
    orch: WorldTickOrchestrator = Depends(get_orchestrator),
) -> IntelFusionResponse:
    """동일 사건의 첩보 보고서를 원천 중복 제거 후 NATO A~F / 1~6 등급으로 융합."""
    return orch.fuse_case_intelligence(world_id, case_id)


@router.get("/comparison")
def get_world_comparison(
    world_id: str,
    entity_id: str = Query(..., description="국가 코드 (예: KOR, USA)"),
    metric_code: str = Query("GDP_NOMINAL", description="비교 지표 코드"),
) -> dict[str, Any]:
    """REAL_WORLD / INITIAL_SNAPSHOT / SIMULATION_WORLD 3개 시계열 비교 대시보드 조회."""
    with db_engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT game_date, initial_real_value, latest_real_observed_value, sim_value
                FROM v_world_comparison
                WHERE world_id = :wid AND entity_id = :eid AND metric_code = :mcode
                ORDER BY game_date ASC
            """),
            {"wid": world_id, "eid": entity_id, "mcode": metric_code},
        ).mappings().all()

    return {
        "world_id": world_id,
        "entity_id": entity_id,
        "metric_code": metric_code,
        "disclaimer": "시뮬레이션 결과는 가상 모델 계산값이며 실제 정책 효과를 증명하지 않습니다.",
        "series": [dict(r) for r in rows],
    }


app = FastAPI(title="GREY ZONE: EARTH 2027 — Tick Orchestrator", version="2.3.0")
app.include_router(router)
