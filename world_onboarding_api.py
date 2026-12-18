from __future__ import annotations

import json
import os
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from sessions import issue
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import Connection, Engine, create_engine, text

from snapshot_initializer import (
    SnapshotInitializer,
    WorldInitConfig,
    new_id,
)

# =============================================================================
# 1. 역할별 초기 프리셋 · 해금 기능 · 장기 목표 카탈로그
# =============================================================================

# 개인 초기 배경 유형별 기본 능력치 & 자산 배수 (가상 게임 수치)
INDIVIDUAL_BACKGROUNDS: dict[str, dict[str, Any]] = {
    "STUDENT":      {"title": "대학생",     "cash_mult": 0.4,  "skills": {"intel": 42, "econ": 40, "finance": 35, "coding": 48, "negotiation": 35, "mgmt": 25}},
    "WORKER":       {"title": "일반 직장인", "cash_mult": 1.2,  "skills": {"intel": 38, "econ": 45, "finance": 45, "coding": 35, "negotiation": 48, "mgmt": 42}},
    "RESEARCHER":   {"title": "연구원",     "cash_mult": 1.4,  "skills": {"intel": 58, "econ": 48, "finance": 38, "coding": 65, "negotiation": 36, "mgmt": 34}},
    "PROGRAMMER":   {"title": "프로그래머", "cash_mult": 1.8,  "skills": {"intel": 52, "econ": 38, "finance": 42, "coding": 78, "negotiation": 35, "mgmt": 36}},
    "FARMER":       {"title": "농업인",     "cash_mult": 1.1,  "skills": {"intel": 32, "econ": 46, "finance": 36, "coding": 24, "negotiation": 45, "mgmt": 48}},
    "JOURNALIST":   {"title": "기자",       "cash_mult": 1.0,  "skills": {"intel": 72, "econ": 44, "finance": 38, "coding": 32, "negotiation": 64, "mgmt": 38}},
    "FIN_ANALYST":  {"title": "금융 분석가", "cash_mult": 2.4,  "skills": {"intel": 60, "econ": 68, "finance": 76, "coding": 45, "negotiation": 52, "mgmt": 44}},
    "ENTREPRENEUR": {"title": "기업가",     "cash_mult": 3.5,  "skills": {"intel": 48, "econ": 55, "finance": 60, "coding": 42, "negotiation": 68, "mgmt": 66}},
    "CIVIL_SERVANT":{"title": "공무원",     "cash_mult": 1.3,  "skills": {"intel": 50, "econ": 54, "finance": 46, "coding": 30, "negotiation": 60, "mgmt": 58}},
    "UNEMPLOYED":   {"title": "무직",       "cash_mult": 0.15, "skills": {"intel": 35, "econ": 32, "finance": 30, "coding": 35, "negotiation": 32, "mgmt": 25}},
}

TIER1_UNLOCKS: dict[str, list[str]] = {
    "NATION":       ["BASIC_BUDGET", "TAX_POLICY", "TRADE_AGREEMENT", "OSINT_FEED"],
    "INDIVIDUAL":   ["CAREER_ACTION", "PERSONAL_INVEST", "OSINT_REPORT", "OPPORTUNITY_RADAR"],
    "CORPORATION":  ["CORP_OPERATIONS", "R_AND_D_BASIC", "DEBT_FINANCING", "SUPPLY_CONTRACT"],
    "ORGANIZATION": ["ORG_RESEARCH", "INTEL_VERIFICATION", "PUBLIC_REPORTING"],
    "INT_ORG":      ["MEDIATION_CHANNEL", "HUMANITARIAN_AID", "MULTILATERAL_GRANT"],
}

# 역할·가문별 선택 가능 장기 목표 카탈로그 (브리핑 시 최소 4~5종 제시)
GOAL_CATALOG: dict[str, list[dict[str, Any]]] = {
    "NATION": [
        {
            "code": "NAT_FOOD_SECURITY_90",
            "title": "식량 안보 방파제 구축",
            "description": "식량 비축 일수 90일 이상을 확보하여 글로벌 곡물 충격을 방어합니다.",
            "metric": "food_reserve_days", "target": 90.0, "unit": "일",
            "reward_xp": 450, "reward_trait": "FOOD_RESILIENCE_PIONEER",
        },
        {
            "code": "NAT_CREDIT_AAA",
            "title": "초우량 재정·금융 신뢰국",
            "description": "국가신용등급 AA 이상과 GDP 대비 국가부채 65% 이하를 동시에 달성합니다.",
            "metric": "debt_to_gdp", "target": 0.65, "unit": "비율(이하)",
            "reward_xp": 600, "reward_trait": "BASTION_OF_TRUST",
        },
        {
            "code": "NAT_AI_AUTOMATION",
            "title": "고령화 돌파 — 자동화 생산성 도약",
            "description": "연간 자동화 성장률 4.0% 이상을 달성해 인구 절벽의 재정 충격을 상쇄합니다.",
            "metric": "automation_growth", "target": 0.04, "unit": "연율",
            "reward_xp": 650, "reward_trait": "AUTOMATED_RENAISSANCE",
        },
        {
            "code": "NAT_ENERGY_AUTONOMY",
            "title": "에너지 자립 및 기저전력 강국",
            "description": "에너지 자급률 75% 이상과 여유 전력망 25GW 이상을 확보합니다.",
            "metric": "energy_self_sufficiency", "target": 0.75, "unit": "비율",
            "reward_xp": 550, "reward_trait": "ENERGY_SOVEREIGN",
        },
        {
            "code": "NAT_RESERVE_CURRENCY",
            "title": "국제통화·금융 허브 도약",
            "description": "자국 통화의 글로벌 외환보유액 비중을 3% 이상으로 확대합니다.",
            "metric": "reserve_currency_share", "target": 0.03, "unit": "비율",
            "reward_xp": 800, "reward_trait": "MONETARY_ANCHOR",
        },
    ],
    "INDIVIDUAL": [
        {
            "code": "IND_FIRST_MILLION_USD",
            "title": "독립 자본가 — 초기 종잣돈 돌파",
            "description": "개인 유동 순자산 $1,000,000 이상을 축적해 자체 법인 또는 패밀리오피스 기반을 마련합니다.",
            "metric": "personal_cash", "target": 1_000_000.0, "unit": "USD",
            "reward_xp": 350, "reward_trait": "SELF_MADE_CAPITALIST",
        },
        {
            "code": "IND_FOUND_DYNASTY",
            "title": "가문(Dynasty) 및 패밀리오피스 설립",
            "description": "Tier 2 이상에 도달하고 공식 가문과 지배구조 비히클을 출범시킵니다.",
            "metric": "dynasty_founded", "target": 1.0, "unit": "완료",
            "reward_xp": 500, "reward_trait": "DYNASTY_FOUNDER",
        },
        {
            "code": "IND_ELITE_OSINT",
            "title": "일급 정보 분석가 — NATO A1 확증",
            "description": "이종 첩보 교차 검증으로 A1 등급 분석 보고서를 생산하고 정보 분석력 85 이상을 달성합니다.",
            "metric": "intel_skill", "target": 85.0, "unit": "점",
            "reward_xp": 450, "reward_trait": "SHADOW_ANALYST",
        },
        {
            "code": "IND_LAUNCH_STARTUP",
            "title": "전략 산업 창업 및 시리즈 투자 유치",
            "description": "거시 병목 시그널을 포착해 자체 기업을 설립하고 분기 매출 $0.5B 이상으로 성장시킵니다.",
            "metric": "owned_corp_revenue", "target": 0.5, "unit": "USD_BN",
            "reward_xp": 550, "reward_trait": "VENTURE_ARCHITECT",
        },
    ],
    "CORPORATION": [
        {
            "code": "CORP_IPO_LISTING",
            "title": "자본시장 상장 (IPO) 및 시총 $50B 달성",
            "description": "기업을 공개 상장시키고 시가총액 $50B 이상의 글로벌 핵심 기업으로 도약합니다.",
            "metric": "market_cap", "target": 50.0, "unit": "USD_BN",
            "reward_xp": 500, "reward_trait": "BLUE_CHIP_TITAN",
        },
        {
            "code": "CORP_VERTICAL_EMPIRE",
            "title": "공급망 수직계열화 (자회사 3곳 확보)",
            "description": "에너지·소재·물류 자회사 3곳 이상을 인수해 원가 충격 내성을 확보합니다.",
            "metric": "vertical_subsidiaries", "target": 3.0, "unit": "개사",
            "reward_xp": 600, "reward_trait": "SUPPLY_CHAIN_SOVEREIGN",
        },
        {
            "code": "CORP_GEN2_FOUNDATION_AI",
            "title": "자체 Gen-2 파운데이션 모델 상용 배포",
            "description": "전력·연산 병목을 돌파해 Gen-2 이상 파운데이션 모델을 학습 완료하고 글로벌 보급률 25%를 달성합니다.",
            "metric": "ai_adoption_pct", "target": 25.0, "unit": "%",
            "reward_xp": 750, "reward_trait": "FOUNDATION_AI_PIONEER",
        },
        {
            "code": "CORP_SYSTEMIC_STATUS",
            "title": "체제 핵심 기업 (Too Big to Fail) 등극",
            "description": "국가 전략 산업의 중추 지위를 확보해 정부 정책·전력망 우선 배정 협상 권한을 해금합니다.",
            "metric": "is_systemically_important", "target": 1.0, "unit": "달성",
            "reward_xp": 700, "reward_trait": "STATE_STRATEGIC_PARTNER",
        },
    ],
    "DYNASTY": [
        {
            "code": "DYN_HOLDING_SHIELD",
            "title": "다세대 지배구조 방패 구축",
            "description": "지주사·공익재단·차등의결권 중 하나를 구축하고 핵심 계열사 의결권 33.4% 이상을 안정 확보합니다.",
            "metric": "min_voting_pct", "target": 33.4, "unit": "%",
            "reward_xp": 550, "reward_trait": "DYNASTIC_GOVERNANCE",
        },
        {
            "code": "DYN_AUM_10B",
            "title": "초국가적 패밀리오피스 ($10B AUM)",
            "description": "패밀리오피스 운용자산을 $10B 이상으로 확대해 상속세 유동성 충격을 완전 방어합니다.",
            "metric": "family_office_aum", "target": 10.0, "unit": "USD_BN",
            "reward_xp": 650, "reward_trait": "SOVEREIGN_FAMILY_OFFICE",
        },
        {
            "code": "DYN_SUCCESSION_TRIUMPH",
            "title": "무혈 세대 승계 완수",
            "description": "지명 후계자의 역량을 80 이상으로 육성하고 경영권 상실 없이 2세대 승계를 완수합니다.",
            "metric": "succession_completed", "target": 1.0, "unit": "세대",
            "reward_xp": 800, "reward_trait": "GENERATIONAL_LEGACY",
        },
    ],
    "ORGANIZATION": [
        {
            "code": "ORG_A1_THINKTANK",
            "title": "글로벌 일급 정보·연구기관 도약",
            "description": "독립 교차 검증 보고서 10건을 발행하고 기관 평판 85 이상을 달성합니다.",
            "metric": "org_reputation", "target": 85.0, "unit": "점",
            "reward_xp": 500, "reward_trait": "TRUSTED_ORACLE",
        },
        {
            "code": "ORG_POLICY_INFLUENCE",
            "title": "다국적 정책·안보 자문 네트워크 구축",
            "description": "3개국 이상 정부 또는 메가코프와 공식 분석 용역 계약을 체결합니다.",
            "metric": "active_contracts", "target": 3.0, "unit": "건",
            "reward_xp": 550, "reward_trait": "GRAND_ADVISOR",
        },
        {
            "code": "ORG_COUNTER_DISINFO",
            "title": "허위정보 방어망 구축",
            "description": "국제 인지전 위기에서 레드팀 검증을 통해 여론 안정도 붕괴를 저지합니다.",
            "metric": "disinfo_neutralized", "target": 5.0, "unit": "건",
            "reward_xp": 500, "reward_trait": "SHIELD_OF_TRUTH",
        },
    ],
    "INT_ORG": [
        {
            "code": "IO_CEASEFIRE_BROKER",
            "title": "국제 분쟁 평화 중재자",
            "description": "4단계 이상으로 고조된 양국 위기를 외교 중재로 2단계 이하로 완화합니다.",
            "metric": "crises_deescalated", "target": 2.0, "unit": "건",
            "reward_xp": 650, "reward_trait": "PEACE_ARCHITECT",
        },
        {
            "code": "IO_GLOBAL_FOOD_RELIEF",
            "title": "국제 식량 위기 안전망 가동",
            "description": "식량 비축 30일 미만 취약국 3곳 이상에 긴급 식량 원조를 완수합니다.",
            "metric": "countries_aided", "target": 3.0, "unit": "개국",
            "reward_xp": 550, "reward_trait": "GLOBAL_HUMANITARIAN",
        },
        {
            "code": "IO_MULTILATERAL_PACT",
            "title": "다자간 기후·AI 안전 협정 체결",
            "description": "주요국 합의를 이끌어 국제 AI 안전 및 기후 협력 규범을 채택합니다.",
            "metric": "pacts_ratified", "target": 1.0, "unit": "협정",
            "reward_xp": 750, "reward_trait": "ORDER_BUILDER",
        },
    ],
}


# =============================================================================
# 2. 요청 / 응답 스키마 (Pydantic v2)
# =============================================================================

class CharacterSetup(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=60)
    birth_year: int = Field(default=2000, ge=1950, le=2012)
    background: Literal[
        "STUDENT", "WORKER", "RESEARCHER", "PROGRAMMER", "FARMER",
        "JOURNALIST", "FIN_ANALYST", "ENTREPRENEUR", "CIVIL_SERVANT", "UNEMPLOYED"
    ] = "FIN_ANALYST"
    education_major: str = Field(default="FINANCE", max_length=40)


class CorporationSetup(BaseModel):
    corp_name: str = Field(..., min_length=1, max_length=80)
    industry: Literal[
        "AI_LAB", "SEMICONDUCTOR", "ENERGY_SMR", "DEFENSE",
        "SHIPPING", "FINANCE", "AGRI_TECH", "BIOTECH", "CYBERSECURITY"
    ] = "AI_LAB"
    initial_stage: Literal["BOOTSTRAP", "SERIES_A_D", "GROWTH"] = "BOOTSTRAP"
    initial_capital_bn: float = Field(default=0.05, ge=0.001, le=5.0, description="초기 자본금($B, 가상 수치)")


class DynastySetup(BaseModel):
    dynasty_name: str = Field(..., min_length=1, max_length=60)
    governance_vehicle: Literal[
        "DIRECT", "HOLDING_CO", "PUBLIC_FOUNDATION", "DUAL_CLASS", "OFFSHORE_TRUST"
    ] = "DIRECT"
    initial_aum_bn: float = Field(default=0.10, ge=0.001, le=10.0)
    heir_name: str | None = Field(default=None, max_length=60, description="지정 시 초기 후계자 캐릭터 자동 생성")
    heir_birth_year: int = Field(default=2024, ge=1990, le=2027)


class WorldInitializeRequest(BaseModel):
    # 세계 설정
    world_name: str = Field(..., min_length=2, max_length=80)
    world_type: Literal["REAL_WORLD", "HISTORICAL", "ALTERNATE", "CUSTOM_SANDBOX", "LIVE_OBSERVATION"] = "REAL_WORLD"
    start_date: str = Field(default="2027-01-01", pattern=r"^\d{4}-\d{2}-\d{2}$")
    real_data_cutoff: str = Field(default="2026-12-31", pattern=r"^\d{4}-\d{2}-\d{2}$")
    difficulty: Literal["INTRO", "NORMAL", "EXPERT", "REALISM"] = "NORMAL"
    real_event_mode: Literal["INDEPENDENT", "REFERENCE_NEWS", "EXOGENOUS_SHOCK"] = "INDEPENDENT"
    rng_seed: int = Field(default=20270101, ge=1)
    is_multiplayer: bool = False
    custom_overrides: dict[str, dict[str, float]] = Field(default_factory=dict)

    # 플레이어 & 역할 설정
    account_handle: str = Field(..., min_length=2, max_length=40)
    role_type: Literal["NATION", "INDIVIDUAL", "CORPORATION", "ORGANIZATION", "INT_ORG"] = "NATION"
    country_id: str = Field(..., min_length=2, max_length=20, description="주 활동 국가 ISO3 (예: KOR, USA)")

    # 역할별 선택 설정
    character_setup: CharacterSetup | None = None
    corporation_setup: CorporationSetup | None = None
    dynasty_setup: DynastySetup | None = Field(
        default=None,
        description="INDIVIDUAL 또는 CORPORATION 시작 시 가문(Dynasty)·패밀리오피스 동시 설립 옵션",
    )

    @model_validator(mode="after")
    def validate_temporal_cutoff(self) -> WorldInitializeRequest:
        # 역사 모드에서 시작일 이후 미래 데이터 유입 차단
        if self.world_type == "HISTORICAL" and date.fromisoformat(self.real_data_cutoff) > date.fromisoformat(self.start_date):
            raise ValueError("HISTORICAL 모드에서 real_data_cutoff는 start_date보다 미래일 수 없습니다.")
        return self


class GoalOption(BaseModel):
    code: str
    category: str
    title: str
    description: str
    metric: str
    target: float
    unit: str
    current_value: float
    reward_xp: int
    reward_trait: str


class StartBriefing(BaseModel):
    world_id: str
    snapshot_id: str
    player_id: str
    role_type: str
    country_id: str
    country_name_ko: str
    start_date: str
    real_data_cutoff: str
    difficulty: str
    data_transparency_notice: str
    provenance_summary: dict[str, Any]
    # 역할별 상세 현황 블록 (해당 역할 + 가문 동시 설립 시 함께 제공)
    nation_briefing: dict[str, Any]
    individual_briefing: dict[str, Any] | None = None
    corporation_briefing: dict[str, Any] | None = None
    dynasty_briefing: dict[str, Any] | None = None
    # 초기 구조적 과제 & 선택 가능 목표 (최소 3개 이상)
    key_challenges: list[str]
    selectable_goals: list[GoalOption]


class RegisterGoalsRequest(BaseModel):
    goal_codes: list[str] = Field(
        ..., min_length=1, max_length=3,
        description="브리핑에서 선택한 장기 목표 코드 (1~3개, 좌상단 마일스톤 트래커에 등록)",
    )


class RegisterGoalsResponse(BaseModel):
    world_id: str
    player_id: str
    registered_goals: list[dict[str, Any]]
    active_milestones_tracker: list[dict[str, Any]]
    ready_to_start: bool = True


# =============================================================================
# 3. 온보딩 및 브리핑 서비스 계층
# =============================================================================

class WorldOnboardingService:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.initializer = SnapshotInitializer(engine)

    def initialize_world_and_player(self, req: WorldInitializeRequest) -> StartBriefing:
        # 1) rw_entities에 선택 국가가 존재하는지 사전 검증 (고아 스냅샷 방지)
        with self.engine.connect() as conn:
            exists = conn.execute(
                text("""
                    SELECT 1 FROM rw_entities
                    WHERE entity_id = :cid
                      AND entity_type IN ('UN_MEMBER', 'UN_OBSERVER', 'AUTONOMOUS_TERRITORY', 'DISPUTED_REGION')
                """),
                {"cid": req.country_id},
            ).scalar()
            if not exists:
                raise HTTPException(status_code=404, detail=f"선택한 국가/지역을 찾을 수 없습니다: {req.country_id}")

        # 2) SnapshotInitializer 실행 (REAL_WORLD -> INITIAL_SNAPSHOT -> SIMULATION_WORLD)
        init_cfg = WorldInitConfig(
            world_name=req.world_name,
            world_type=req.world_type,
            start_date=req.start_date,
            real_data_cutoff=req.real_data_cutoff,
            difficulty=req.difficulty,
            real_event_mode=req.real_event_mode,
            rng_seed=req.rng_seed,
            is_multiplayer=req.is_multiplayer,
            custom_overrides=req.custom_overrides,
        )
        init_res = self.initializer.create_world_from_real_data(init_cfg)

        return self.add_player(req,init_res.world_id,{
            "unknown_metrics_count":init_res.unknown_metrics_count,
            "breakdown":init_res.provenance_summary,
        })

    def add_player(self,req,world_id,summary=None):
        # 3) 플레이어 역할별 엔티티(국가/개인/기업/가문/기관) 및 진행도(Tier 1) 등록
        with self.engine.begin() as conn:
            if summary is None:
                world=conn.execute(text("SELECT is_multiplayer,current_date FROM sim_worlds WHERE world_id=:w"),{"w":world_id}).mappings().first()
                if not world or not world["is_multiplayer"] or req.role_type!="INDIVIDUAL":
                    raise HTTPException(403,"멀티플레이 월드에 개인 역할로 참여하세요.")
                req=req.model_copy(update={"start_date":world["current_date"],"corporation_setup":None,"dynasty_setup":None})
            player_id = new_id("plr")
            controlled_id = req.country_id
            subject_type = "PLAYER"
            created_char_id: str | None = None
            created_corp_id: str | None = None
            created_dynasty_id: str | None = None

            country_row = conn.execute(
                text("""
                    SELECT sc.*, sd.pop_youth_m, sd.pop_working_m, sd.pop_elderly_m
                    FROM sim_countries sc
                    JOIN sim_demographics sd ON sd.world_id = sc.world_id AND sd.country_id = sc.country_id
                    WHERE sc.world_id = :wid AND sc.country_id = :cid
                """),
                {"wid": world_id, "cid": req.country_id},
            ).mappings().first()
            if not country_row:
                raise HTTPException(404,"국가가 없습니다.")

            total_pop_m = max(0.01, float(country_row["pop_youth_m"]) + float(country_row["pop_working_m"]) + float(country_row["pop_elderly_m"]))
            gdp_per_capita = (float(country_row["gdp_nominal"]) * 1000.0) / total_pop_m

            if req.role_type == "NATION":
                conn.execute(
                    text("UPDATE sim_countries SET is_player_controlled = 1 WHERE world_id = :wid AND country_id = :cid"),
                    {"wid": world_id, "cid": req.country_id},
                )
                controlled_id = req.country_id
                subject_type = "NATION"

            elif req.role_type in ("INDIVIDUAL", "CORPORATION", "ORGANIZATION", "INT_ORG"):
                # 개인·기업·기관 대표 캐릭터 생성 (초기 자산은 해당 국가 1인당 GDP 참고 가상 수치)
                c_setup = req.character_setup or CharacterSetup(full_name=req.account_handle)
                bg = INDIVIDUAL_BACKGROUNDS[c_setup.background]
                initial_cash = round(max(2500.0, gdp_per_capita * 0.65 * bg["cash_mult"]), 2)
                created_char_id = new_id("chr")

                conn.execute(
                    text("""
                        INSERT INTO sim_characters
                        (character_id, world_id, nationality_id, residence_country_id, full_name,
                         birth_year, health, fatigue, is_alive, education_major, career_title,
                         personal_cash, personal_debt, opsec_score, skills_json)
                        VALUES (:cid, :wid, :nat, :res, :fname, :byear, 100.0, 0.0, 1,
                                :major, :ctitle, :cash, 0.0, 55.0, :skills)
                    """),
                    {
                        "cid": created_char_id, "wid": world_id,
                        "nat": req.country_id, "res": req.country_id,
                        "fname": c_setup.full_name, "byear": c_setup.birth_year,
                        "major": c_setup.education_major, "ctitle": bg["title"],
                        "cash": initial_cash, "skills": json.dumps(bg["skills"], ensure_ascii=False),
                    },
                )
                controlled_id = created_char_id

                # 기업 모드이거나 개인이 초기 기업 설정을 함께 전달한 경우 기업 생성
                if req.role_type == "CORPORATION" or req.corporation_setup is not None:
                    corp_cfg = req.corporation_setup or CorporationSetup(corp_name=f"{req.account_handle} Holdings")
                    created_corp_id = new_id("corp")
                    cap = corp_cfg.initial_capital_bn
                    conn.execute(
                        text("""
                            INSERT INTO sim_corporations
                            (corp_id, world_id, corp_name, industry, hq_country_id, lifecycle_stage,
                             is_public, is_systemically_important, quarterly_revenue, quarterly_cogs,
                             quarterly_rd_capex, quarterly_interest_exp, quarterly_net_income,
                             cash_balance, total_debt, market_cap, backlog_value, antitrust_pressure)
                            VALUES (:cid, :wid, :cname, :ind, :hq, :stage,
                                    0, 0, :rev, :cogs, :rd, 0.0, 0.0,
                                    :cash, :debt, :mcap, :blog, 0.0)
                        """),
                        {
                            "cid": created_corp_id, "wid": world_id,
                            "cname": corp_cfg.corp_name, "ind": corp_cfg.industry,
                            "hq": req.country_id, "stage": corp_cfg.initial_stage,
                            "rev": round(cap * 0.35, 4), "cogs": round(cap * 0.18, 4),
                            "rd": round(cap * 0.12, 4), "cash": cap,
                            "debt": round(cap * 0.25, 4), "mcap": round(cap * 3.2, 4),
                            "blog": round(cap * 0.80, 4),
                        },
                    )
                    if req.role_type == "CORPORATION":
                        controlled_id = created_corp_id
                        subject_type = "CORPORATION"

                # 가문(Dynasty) 및 패밀리오피스 동시 설립 옵션 처리
                if req.dynasty_setup is not None:
                    d_cfg = req.dynasty_setup
                    created_dynasty_id = new_id("dyn")
                    conn.execute(
                        text("""
                            INSERT INTO sim_dynasties
                            (dynasty_id, world_id, dynasty_name, hq_country_id, head_character_id,
                             family_office_aum, governance_vehicle, patronage_network_json,
                             succession_crisis_risk, founded_at_date)
                            VALUES (:did, :wid, :dname, :hq, :head, :aum, :veh, :pat, 5.0, :fdate)
                        """),
                        {
                            "did": created_dynasty_id, "wid": world_id,
                            "dname": d_cfg.dynasty_name, "hq": req.country_id,
                            "head": created_char_id, "aum": d_cfg.initial_aum_bn,
                            "veh": d_cfg.governance_vehicle,
                            "pat": json.dumps({"business": 25, "politics": 15, "academia": 20}),
                            "fdate": req.start_date,
                        },
                    )
                    conn.execute(
                        text("""
                            INSERT INTO sim_dynasty_members
                            (dynasty_id, character_id, relation_type, is_designated_heir, loyalty, rivalry_score)
                            VALUES (:did, :cid, 'FOUNDER', 0, 100.0, 0.0)
                        """),
                        {"did": created_dynasty_id, "cid": created_char_id},
                    )
                    # 지명 후계자 동시 생성
                    if d_cfg.heir_name:
                        heir_id = new_id("chr")
                        heir_skills = {"intel": 40, "econ": 42, "finance": 44, "coding": 45, "negotiation": 40, "mgmt": 42}
                        conn.execute(
                            text("""
                                INSERT INTO sim_characters
                                (character_id, world_id, nationality_id, residence_country_id, full_name,
                                 birth_year, health, fatigue, is_alive, education_major, career_title,
                                 personal_cash, personal_debt, opsec_score, skills_json)
                                VALUES (:cid, :wid, :nat, :res, :fname, :byear, 100.0, 0.0, 1,
                                        'FINANCE', '가문 후계자', 50000.0, 0.0, 60.0, :skills)
                            """),
                            {
                                "cid": heir_id, "wid": world_id,
                                "nat": req.country_id, "res": req.country_id,
                                "fname": d_cfg.heir_name, "byear": d_cfg.heir_birth_year,
                                "skills": json.dumps(heir_skills),
                            },
                        )
                        conn.execute(
                            text("""
                                INSERT INTO sim_dynasty_members
                                (dynasty_id, character_id, relation_type, is_designated_heir, loyalty, rivalry_score)
                                VALUES (:did, :cid, 'HEIR', 1, 88.0, 8.0)
                            """),
                            {"did": created_dynasty_id, "cid": heir_id},
                        )

                # 지분 구조 연결 (가문이 있으면 가문 보유, 없으면 창업자 개인 보유)
                if created_corp_id is not None:
                    holder_type = "DYNASTY" if created_dynasty_id else "CHARACTER"
                    holder_id = created_dynasty_id or created_char_id
                    conn.execute(
                        text("""
                            INSERT INTO sim_equity_holdings
                            (world_id, holder_type, holder_id, target_corp_id, equity_pct, voting_pct)
                            VALUES (:wid, :htype, :hid, :tcid, 80.0, 80.0)
                        """),
                        {"wid": world_id, "htype": holder_type, "hid": holder_id, "tcid": created_corp_id},
                    )

            # 4) sim_players 및 Tier 1 sim_progression 생성
            tutorial_init = {"completed_chapters": [], "current_chapter": 1, "skipped": False}
            conn.execute(
                text("""
                    INSERT INTO sim_players
                    (player_id, world_id, account_handle, role_type, controlled_id,
                     selected_goals_json, tutorial_state_json, joined_at_tick)
                    VALUES (:pid, :wid, :handle, :rtype, :ctrl, '[]', :tut, (SELECT tick_count FROM sim_worlds WHERE world_id=:wid))
                """),
                {
                    "pid": player_id, "wid": world_id,
                    "handle": req.account_handle, "rtype": req.role_type,
                    "ctrl": controlled_id, "tut": json.dumps(tutorial_init),
                },
            )
            conn.execute(
                text("""
                    INSERT INTO sim_progression
                    (progression_id, world_id, subject_type, subject_id, tier, xp, renown,
                     unlocked_features_json, active_milestones_json)
                    VALUES (:prid, :wid, :stype, :sid, 1, 0.0, 10.0, :unlocks, '[]')
                """),
                {
                    "prid": new_id("prg"), "wid": world_id,
                    "stype": subject_type, "sid": controlled_id if subject_type != "PLAYER" else player_id,
                    "unlocks": json.dumps(TIER1_UNLOCKS[req.role_type]),
                },
            )

            return self._build_start_briefing(
                conn=conn,
                world_id=world_id,
                player_id=player_id,
                provenance_override=summary,
            )

    def get_start_briefing(self, world_id: str, player_id: str) -> StartBriefing:
        with self.engine.connect() as conn:
            return self._build_start_briefing(conn, world_id, player_id)

    def register_initial_goals(
        self, world_id: str, player_id: str, req: RegisterGoalsRequest
    ) -> RegisterGoalsResponse:
        with self.engine.begin() as conn:
            briefing = self._build_start_briefing(conn, world_id, player_id)
            valid_map = {g.code: g for g in briefing.selectable_goals}

            # 중복 제거 및 유효성 검증
            unique_codes = list(dict.fromkeys(req.goal_codes))
            invalid = [c for c in unique_codes if c not in valid_map]
            if invalid:
                raise HTTPException(
                    status_code=400,
                    detail=f"현재 역할에서 선택할 수 없는 목표 코드입니다: {invalid}",
                )

            selected_payload: list[dict[str, Any]] = []
            milestones: list[dict[str, Any]] = []

            for code in unique_codes:
                g = valid_map[code]
                selected_payload.append(g.model_dump())
                # 부채비율처럼 낮을수록 좋은 지표 처리
                if g.metric == "debt_to_gdp":
                    pct = 100.0 if g.current_value <= g.target else round(max(0.0, (g.target / max(0.01, g.current_value)) * 100.0), 1)
                else:
                    pct = round(min(100.0, (g.current_value / max(1e-6, g.target)) * 100.0), 1)

                milestones.append({
                    "goal_code": g.code,
                    "title": g.title,
                    "category": g.category,
                    "metric": g.metric,
                    "current_value": g.current_value,
                    "target_value": g.target,
                    "unit": g.unit,
                    "progress_pct": pct,
                    "status": "COMPLETED" if pct >= 100.0 else "IN_PROGRESS",
                    "reward_xp": g.reward_xp,
                    "reward_trait": g.reward_trait,
                })

            # sim_players 및 sim_progression 마일스톤 트래커 업데이트
            conn.execute(
                text("""
                    UPDATE sim_players
                    SET selected_goals_json = :goals
                    WHERE world_id = :wid AND player_id = :pid
                """),
                {"goals": json.dumps(selected_payload, ensure_ascii=False), "wid": world_id, "pid": player_id},
            )

            player_row = conn.execute(
                text("SELECT role_type, controlled_id FROM sim_players WHERE world_id = :wid AND player_id = :pid"),
                {"wid": world_id, "pid": player_id},
            ).mappings().one()
            sub_type = "NATION" if player_row["role_type"] == "NATION" else (
                "CORPORATION" if player_row["role_type"] == "CORPORATION" else "PLAYER"
            )
            sub_id = player_row["controlled_id"] if sub_type != "PLAYER" else player_id

            conn.execute(
                text("""
                    UPDATE sim_progression
                    SET active_milestones_json = :ms
                    WHERE world_id = :wid AND subject_type = :stype AND subject_id = :sid
                """),
                {"ms": json.dumps(milestones, ensure_ascii=False), "wid": world_id, "stype": sub_type, "sid": sub_id},
            )

            # 연대기 기록
            conn.execute(
                text("""
                    INSERT INTO sim_chronicle_events
                    (chronicle_id, world_id, game_date, event_type, headline, actor_ids_json, impact_summary_json)
                    VALUES (:id, :wid, :gdate, 'GOAL_SET', :hl, :actors, :imp)
                """),
                {
                    "id": new_id("chr"), "wid": world_id, "gdate": briefing.start_date,
                    "hl": f"[{briefing.role_type}] 장기 전략 목표 {len(milestones)}건 확정 — 독립 역사 개시",
                    "actors": json.dumps([player_id, briefing.country_id]),
                    "imp": json.dumps({"goal_codes": unique_codes}),
                },
            )

            return RegisterGoalsResponse(
                world_id=world_id,
                player_id=player_id,
                registered_goals=selected_payload,
                active_milestones_tracker=milestones,
            )

    # -------------------------------------------------------------------------
    # 내부 헬퍼: 역할별 브리핑 조립 및 구조적 과제 자동 진단
    # -------------------------------------------------------------------------
    def _build_start_briefing(
        self,
        conn: Connection,
        world_id: str,
        player_id: str,
        provenance_override: dict[str, Any] | None = None,
    ) -> StartBriefing:
        meta = conn.execute(
            text("""
                SELECT w.world_id, w.snapshot_id, w.difficulty, w.current_date,
                       s.start_date, s.real_data_cutoff,
                       p.role_type, p.controlled_id, p.account_handle
                FROM sim_worlds w
                JOIN snap_worlds s ON s.snapshot_id = w.snapshot_id
                JOIN sim_players p ON p.world_id = w.world_id
                WHERE w.world_id = :wid AND p.player_id = :pid
            """),
            {"wid": world_id, "pid": player_id},
        ).mappings().first()

        if not meta:
            raise HTTPException(status_code=404, detail="월드 또는 플레이어 정보를 찾을 수 없습니다.")

        role_type = meta["role_type"]
        ctrl_id = meta["controlled_id"]

        # 역할별 소속 국가 및 부속 엔티티(캐릭터/기업/가문) 역추적
        char_row = None
        corp_row = None
        dyn_row = None
        country_id = ctrl_id

        if role_type == "NATION":
            country_id = ctrl_id
        elif role_type == "CORPORATION":
            corp_row = conn.execute(
                text("SELECT * FROM sim_corporations WHERE world_id = :wid AND corp_id = :cid"),
                {"wid": world_id, "cid": ctrl_id},
            ).mappings().first()
            if corp_row:
                country_id = corp_row["hq_country_id"]
            # 지분 소유자(가문 또는 창업자) 조회
            hold = conn.execute(
                text("SELECT holder_type, holder_id FROM sim_equity_holdings WHERE world_id = :wid AND target_corp_id = :tcid LIMIT 1"),
                {"wid": world_id, "tcid": ctrl_id},
            ).mappings().first()
            if hold and hold["holder_type"] == "DYNASTY":
                dyn_row = conn.execute(
                    text("SELECT * FROM sim_dynasties WHERE dynasty_id = :did"),
                    {"did": hold["holder_id"]},
                ).mappings().first()
                if dyn_row:
                    char_row = conn.execute(
                        text("SELECT * FROM sim_characters WHERE character_id = :cid"),
                        {"cid": dyn_row["head_character_id"]},
                    ).mappings().first()
            elif hold and hold["holder_type"] == "CHARACTER":
                char_row = conn.execute(
                    text("SELECT * FROM sim_characters WHERE character_id = :cid"),
                    {"cid": hold["holder_id"]},
                ).mappings().first()
        else:
            char_row = conn.execute(
                text("SELECT * FROM sim_characters WHERE world_id = :wid AND character_id = :cid"),
                {"wid": world_id, "cid": ctrl_id},
            ).mappings().first()
            if char_row:
                country_id = char_row["residence_country_id"]
                dyn_row = conn.execute(
                    text("SELECT * FROM sim_dynasties WHERE world_id = :wid AND head_character_id = :hid"),
                    {"wid": world_id, "hid": char_row["character_id"]},
                ).mappings().first()
                # 개인 또는 가문이 보유한 첫 번째 기업 조회
                holder_ids = [char_row["character_id"]] + ([dyn_row["dynasty_id"]] if dyn_row else [])
                corp_row = conn.execute(
                    text("""
                        SELECT c.* FROM sim_corporations c
                        JOIN sim_equity_holdings eh ON eh.target_corp_id = c.corp_id
                        WHERE c.world_id = :wid AND eh.holder_id IN (:h1, :h2)
                        LIMIT 1
                    """),
                    {"wid": world_id, "h1": holder_ids[0], "h2": holder_ids[-1]},
                ).mappings().first()

        # 국가·인구·정치·스냅샷 출처 로드
        country = conn.execute(
            text("""
                SELECT sc.*, sd.pop_youth_m, sd.pop_working_m, sd.pop_elderly_m, sd.tfr,
                       sd.oadr, sd.pension_gdp_ratio, sd.healthcare_gdp_ratio,
                       sp.regime_type, sp.rule_of_law, sp.ruling_seat_share,
                       e.name_ko, e.name_en, sb.provenance_json
                FROM sim_countries sc
                JOIN sim_demographics sd ON sd.world_id = sc.world_id AND sd.country_id = sc.country_id
                JOIN sim_politics sp ON sp.world_id = sc.world_id AND sp.country_id = sc.country_id
                JOIN rw_entities e ON e.entity_id = sc.country_id
                JOIN snap_country_baselines sb ON sb.snapshot_id = :sid AND sb.country_id = sc.country_id
                WHERE sc.world_id = :wid AND sc.country_id = :cid
            """),
            {"sid": meta["snapshot_id"], "wid": world_id, "cid": country_id},
        ).mappings().one()

        total_pop = round(float(country["pop_youth_m"]) + float(country["pop_working_m"]) + float(country["pop_elderly_m"]), 2)
        gdp_pc = round((float(country["gdp_nominal"]) * 1000.0) / max(0.01, total_pop), 1)
        country_prov = json.loads(country["provenance_json"])

        nation_brief = {
            "country_id": country_id,
            "name_ko": country["name_ko"],
            "gdp_nominal_usd_bn": country["gdp_nominal"],
            "gdp_per_capita_usd": gdp_pc,
            "gdp_growth_rate": country["gdp_growth_rate"],
            "inflation_rate": country["inflation_rate"],
            "debt_to_gdp": country["debt_to_gdp"],
            "credit_rating": country["credit_rating"],
            "bond_yield_10y": country["bond_yield_10y"],
            "inheritance_tax_rate": country["inheritance_tax_rate"],
            "population_m": total_pop,
            "tfr": country["tfr"],
            "oadr": country["oadr"],
            "mandatory_fiscal_ratio": round(float(country["pension_gdp_ratio"]) + float(country["healthcare_gdp_ratio"]), 4),
            "food_reserve_days": country["food_reserve_days"],
            "energy_self_sufficiency": country["energy_self_sufficiency"],
            "power_grid_spare_gw": country["power_grid_spare_gw"],
            "regime_type": country["regime_type"],
            "rule_of_law": country["rule_of_law"],
        }

        # 개인·기업·가문 브리핑 조립
        ind_brief = None
        if char_row:
            est_monthly_living = round(max(600.0, (gdp_pc / 12.0) * 0.42), 1)
            ind_brief = {
                "character_id": char_row["character_id"],
                "full_name": char_row["full_name"],
                "career_title": char_row["career_title"],
                "education_major": char_row["education_major"],
                "personal_cash_usd": char_row["personal_cash"],
                "estimated_monthly_living_cost_usd": est_monthly_living,
                "opsec_score": char_row["opsec_score"],
                "skills": json.loads(char_row["skills_json"]),
                "data_type": "SIMULATED",
            }

        corp_brief = None
        if corp_row:
            corp_brief = {
                "corp_id": corp_row["corp_id"],
                "corp_name": corp_row["corp_name"],
                "industry": corp_row["industry"],
                "lifecycle_stage": corp_row["lifecycle_stage"],
                "cash_balance_usd_bn": corp_row["cash_balance"],
                "total_debt_usd_bn": corp_row["total_debt"],
                "market_cap_usd_bn": corp_row["market_cap"],
                "quarterly_revenue_usd_bn": corp_row["quarterly_revenue"],
                "backlog_value_usd_bn": corp_row["backlog_value"],
                "hq_spare_power_gw": country["power_grid_spare_gw"],
                "data_type": "SIMULATED",
            }

        dyn_brief = None
        if dyn_row:
            heirs = conn.execute(
                text("""
                    SELECT ch.character_id, ch.full_name, ch.birth_year, dm.is_designated_heir, dm.loyalty
                    FROM sim_dynasty_members dm
                    JOIN sim_characters ch ON ch.character_id = dm.character_id
                    WHERE dm.dynasty_id = :did AND dm.relation_type = 'HEIR'
                """),
                {"did": dyn_row["dynasty_id"]},
            ).mappings().all()
            dyn_brief = {
                "dynasty_id": dyn_row["dynasty_id"],
                "dynasty_name": dyn_row["dynasty_name"],
                "governance_vehicle": dyn_row["governance_vehicle"],
                "family_office_aum_usd_bn": dyn_row["family_office_aum"],
                "hq_inheritance_tax_rate": country["inheritance_tax_rate"],
                "succession_crisis_risk": dyn_row["succession_crisis_risk"],
                "heirs": [dict(h) for h in heirs],
                "data_type": "SIMULATED",
            }

        # 구조적 과제 자동 진단 (실제 초기값 기반)
        challenges: list[str] = []
        if float(country["tfr"]) < 1.2:
            challenges.append(f"심각한 저출산(TFR {country['tfr']}): 장기 연금·의료 재정 절벽 및 생산가능인구 감소 대응 필요")
        if float(country["debt_to_gdp"]) > 0.90:
            challenges.append(f"높은 국가부채비율({country['debt_to_gdp']*100:.1f}%): 국채금리 상승 및 민간투자 구축효과 경계")
        if float(country["energy_self_sufficiency"]) < 0.35:
            challenges.append(f"에너지 수입 의존 심화(자급률 {country['energy_self_sufficiency']*100:.1f}%): 해협 운임 및 국제유가 충격에 취약")
        if float(country["food_reserve_days"]) < 45.0:
            challenges.append(f"식량 비축 부족({country['food_reserve_days']:.0f}일): 국제 곡물 공급망 교란 시 물가 급등 위험")
        if dyn_brief and float(country["inheritance_tax_rate"]) >= 0.35:
            challenges.append(f"고율 상속세 환경({country['inheritance_tax_rate']*100:.0f}%): 세대 승계 전 지주사·공익재단 지배구조 및 유동성 확보 필수")
        if not challenges:
            challenges.append("복합 패권 경쟁 환경: 무역·금융·기술·에너지 균형 성장 및 외생 위기 대비 필요")

        # 역할 + 가문 목표 풀 조립 및 현재값 바인딩
        goal_pool: list[tuple[str, dict[str, Any]]] = [(role_type, g) for g in GOAL_CATALOG.get(role_type, [])]
        if dyn_brief:
            goal_pool.extend(("DYNASTY", g) for g in GOAL_CATALOG["DYNASTY"])

        selectable: list[GoalOption] = []
        for cat, g in goal_pool:
            cur_val = self._resolve_goal_current_value(g["metric"], country, char_row, corp_row, dyn_row)
            selectable.append(GoalOption(
                code=g["code"], category=cat, title=g["title"], description=g["description"],
                metric=g["metric"], target=float(g["target"]), unit=g["unit"],
                current_value=round(cur_val, 4), reward_xp=int(g["reward_xp"]), reward_trait=g["reward_trait"],
            ))

        return StartBriefing(
            world_id=world_id,
            snapshot_id=meta["snapshot_id"],
            player_id=player_id,
            role_type=role_type,
            country_id=country_id,
            country_name_ko=country["name_ko"],
            start_date=meta["start_date"],
            real_data_cutoff=meta["real_data_cutoff"],
            difficulty=meta["difficulty"],
            data_transparency_notice=(
                "국가 초기 지표는 기준일 이하 공개 통계(OBSERVED/ESTIMATED/FORECAST)로 초기화되었으며, "
                "누락 항목은 UNKNOWN으로 보존됩니다. 개인·기업·가문 자산 및 능력치는 게임용 가상 수치(SIMULATED)입니다."
            ),
            provenance_summary=provenance_override or {"country_metrics_provenance_keys": len(country_prov)},
            nation_briefing=nation_brief,
            individual_briefing=ind_brief,
            corporation_briefing=corp_brief,
            dynasty_briefing=dyn_brief,
            key_challenges=challenges,
            selectable_goals=selectable,
        )

    def _resolve_goal_current_value(
        self, metric: str, country: Any, char_row: Any, corp_row: Any, dyn_row: Any
    ) -> float:
        if metric in country:
            return float(country[metric])
        if char_row:
            if metric == "personal_cash":
                return float(char_row["personal_cash"])
            if metric == "intel_skill":
                return float(json.loads(char_row["skills_json"]).get("intel", 0.0))
        if corp_row:
            if metric == "market_cap":
                return float(corp_row["market_cap"])
            if metric == "owned_corp_revenue":
                return float(corp_row["quarterly_revenue"])
            if metric == "is_systemically_important":
                return float(corp_row["is_systemically_important"])
        if dyn_row:
            if metric == "dynasty_founded":
                return 1.0
            if metric == "family_office_aum":
                return float(dyn_row["family_office_aum"])
            if metric == "min_voting_pct":
                return 80.0 if corp_row else 0.0
        return 0.0


# =============================================================================
# 4. FastAPI 라우터 정의
# =============================================================================

DATABASE_URL = os.environ.get("GREY_ZONE_DATABASE", "sqlite:///./grey_zone_earth2027.db")
_engine = create_engine(DATABASE_URL, future=True)


def get_onboarding_service() -> WorldOnboardingService:
    return WorldOnboardingService(_engine)


onboarding_router = APIRouter(prefix="/api/worlds", tags=["World Onboarding & Briefing"])


@onboarding_router.post("/initialize", response_model=StartBriefing, status_code=201)
def initialize_world(
    response: Response,
    req: WorldInitializeRequest,
    svc: WorldOnboardingService = Depends(get_onboarding_service),
) -> StartBriefing:
    """
    새 게임 초기화:
    1) real_data_cutoff 기반 불변 INITIAL_SNAPSHOT 및 독립 SIMULATION_WORLD 생성
    2) 국가/개인/기업/가문 초기 엔티티 및 Tier 1 해금 상태 등록
    3) 역할별 시작 브리핑 및 선택 가능 장기 목표(최소 3~7종) 반환
    """
    return issue(response,svc.initialize_world_and_player(req))


@onboarding_router.get("/{world_id}/players/{player_id}/briefing", response_model=StartBriefing)
def fetch_start_briefing(
    world_id: str,
    player_id: str,
    svc: WorldOnboardingService = Depends(get_onboarding_service),
) -> StartBriefing:
    """시작 브리핑 및 선택 가능 장기 목표 재조회."""
    return svc.get_start_briefing(world_id, player_id)


@onboarding_router.post("/{world_id}/players/{player_id}/goals", response_model=RegisterGoalsResponse)
def register_selected_goals(
    world_id: str,
    player_id: str,
    req: RegisterGoalsRequest,
    svc: WorldOnboardingService = Depends(get_onboarding_service),
) -> RegisterGoalsResponse:
    """선택한 장기 목표(1~3개)를 확정하고 상시 마일스톤 트래커(sim_progression)에 등록."""
    return svc.register_initial_goals(world_id, player_id, req)


@onboarding_router.post("/{world_id}/join",response_model=StartBriefing,status_code=201)
def join_world(response:Response,world_id:str,req:WorldInitializeRequest,svc:WorldOnboardingService=Depends(get_onboarding_service)):
    return issue(response,svc.add_player(req,world_id))
