import random
from dataclasses import dataclass

# Gen 1~4 세대별 물리·재무 요구사항 및 최대 자동화 기여치
GEN_SPECS = {
    1: {"req_pflops":   50.0, "req_gw":  0.2, "capex_q":  0.5, "base_vel": 25.0, "max_auto": 0.008, "theft_base": 0.03},
    2: {"req_pflops":  300.0, "req_gw":  1.0, "capex_q":  2.5, "base_vel": 18.0, "max_auto": 0.018, "theft_base": 0.06},
    3: {"req_pflops": 1500.0, "req_gw":  4.0, "capex_q": 10.0, "base_vel": 13.0, "max_auto": 0.032, "theft_base": 0.10},
    4: {"req_pflops": 6000.0, "req_gw": 12.0, "capex_q": 35.0, "base_vel":  9.0, "max_auto": 0.055, "theft_base": 0.15},
}

STRATEGY_PROFILES = {
    "CLOSED_API":        {"rev_mult": 1.45, "adopt_speed": 6.0,  "anti_delta": +4.0, "cyber_bonus":  0.0, "sanction_risk": 0.05},
    "OPEN_WEIGHT":       {"rev_mult": 0.55, "adopt_speed": 11.5, "anti_delta": -1.5, "cyber_bonus":  0.0, "sanction_risk": 0.02},
    "SOVEREIGN_DEFENSE": {"rev_mult": 1.15, "adopt_speed": 7.5,  "anti_delta": -2.0, "cyber_bonus": 22.0, "sanction_risk": 0.25},
}

@dataclass
class FoundationModelState:
    model_id: str
    generation: int                 # 1 ~ 4
    status: str                     # PLANNING, TRAINING, DEPLOYED, COMPROMISED, RESTRICTED
    compute_pflops: float
    power_gw_secured: float         # 자체 SMR/발전 자회사 확보분
    data_quality_index: float       # 0 ~ 100
    alignment_safety_score: float   # 0 ~ 100
    research_talent_index: float    # 0 ~ 100
    training_progress_pct: float    # 0 ~ 100
    deployment_strategy: str        # CLOSED_API, OPEN_WEIGHT, SOVEREIGN_DEFENSE
    cyber_weight_security: float    # 0 ~ 100
    global_adoption_pct: float      # 0 ~ 100

@dataclass(frozen=True)
class FoundationStepReport:
    next_state: FoundationModelState
    quarterly_capex_required: float
    quarterly_ai_revenue: float
    grid_power_drawn_gw: float      # 국가 전력망에서 끌어쓴 GW
    grid_stress_price_delta: float  # 전력망 압박에 따른 국가 에너지 가격 상승분
    macro_automation_boost: float   # sim_countries.automation_growth 가산치
    labor_approval_delta: float     # sim_politics 노동계 지지율 증감
    unrest_delta: float             # sim_politics 사회 불안 증감
    antitrust_delta: float          # 소유 기업 독과점 압박 증감
    weight_theft_occurred: bool     # Zero-Day 모델 가중치 탈취 발생 여부

def step_foundation_model_quarter(
    model: FoundationModelState,
    country_spare_grid_gw: float,       # sim_countries.power_grid_spare_gw
    chip_export_sanction: float,        # 0.0(없음) ~ 0.80(강력한 첨단칩 통제)
    adversary_cyber_intensity: float,   # 0.2(평시) ~ 2.0(회색지대 사이버전)
    retraining_policy_level: float,     # 0.0 ~ 1.0 (국가의 노동 재교육·안전망 수준)
    rng: random.Random,
) -> FoundationStepReport:
    spec = GEN_SPECS[model.generation]
    strat = STRATEGY_PROFILES[model.deployment_strategy]

    req_gw = spec["req_gw"]
    grid_needed = max(0.0, req_gw - model.power_gw_secured)
    grid_drawn = min(max(0.0, country_spare_grid_gw), grid_needed)
    total_power = model.power_gw_secured + grid_drawn
    power_ratio = min(1.0, total_power / max(0.05, req_gw))

    # 전력망 여유분을 초과해 압박하면 국가 에너지 가격 상승 유발
    grid_shortfall = max(0.0, grid_needed - grid_drawn)
    grid_stress_delta = round(min(0.35, (grid_drawn / max(5.0, country_spare_grid_gw + 5.0)) * 0.12 + grid_shortfall * 0.05), 4)

    status = model.status
    progress = model.training_progress_pct
    adoption = model.global_adoption_pct
    capex_req = 0.0
    ai_revenue = 0.0
    theft_occurred = False

    # 1. Zero-Day 모델 가중치 탈취 판정 (학습 중이거나 배포된 비공개 모델)
    if status in {"TRAINING", "DEPLOYED"} and model.deployment_strategy != "OPEN_WEIGHT":
        eff_sec = min(100.0, model.cyber_weight_security + strat["cyber_bonus"])
        p_theft = spec["theft_base"] * (1.0 - eff_sec / 115.0) * adversary_cyber_intensity
        if rng.random() < min(0.45, p_theft):
            theft_occurred = True
            status = "COMPROMISED"
            adoption = max(0.0, adoption * 0.72)

    # 2. 학습 진행 (TRAINING)
    if status == "TRAINING":
        capex_req = spec["capex_q"]
        eff_compute = model.compute_pflops * (power_ratio ** 1.25) * (1.0 - chip_export_sanction)
        compute_factor = min(1.5, eff_compute / spec["req_pflops"]) ** 0.45
        data_factor = (max(1.0, model.data_quality_index) / 100.0) ** 0.30
        talent_factor = (max(1.0, model.research_talent_index) / 100.0) ** 0.25

        progress = min(100.0, progress + spec["base_vel"] * compute_factor * data_factor * talent_factor)
        if progress >= 100.0:
            status = "DEPLOYED"
            adoption = max(adoption, 5.0)

    # 3. 배포 운영 및 거시 역연동 (DEPLOYED / COMPROMISED)
    macro_auto_boost = 0.0
    labor_delta = 0.0
    unrest_delta = 0.0
    anti_delta = 0.0

    if status in {"DEPLOYED", "COMPROMISED"}:
        capex_req = spec["capex_q"] * 0.30  # 추론 서버 운영·정렬 유지비
        adoption_cap = 65.0 if status == "COMPROMISED" else 95.0
        adoption = min(adoption_cap, adoption + strat["adopt_speed"] * power_ratio)

        # 분기 AI 매출 ($B)
        base_monetization = spec["capex_q"] * 0.95 * (adoption / 40.0)
        ai_revenue = base_monetization * strat["rev_mult"] * (0.65 if status == "COMPROMISED" else 1.0)

        # 국가 자동화 생산성 기여 -> v2.1 step_demographics_annual()의 automation_growth로 직결
        align_factor = 0.60 + 0.40 * (model.alignment_safety_score / 100.0)
        macro_auto_boost = spec["max_auto"] * (adoption / 100.0) * align_factor

        # 반작용: 노동계 지지율 하락 & 사회 불안 (정렬 수준이 낮고 재교육 정책이 부실할수록 심화)
        safety_penalty = 1.0 + 0.8 * max(0.0, (60.0 - model.alignment_safety_score) / 60.0)
        unrest_delta = 180.0 * macro_auto_boost * (1.0 - 0.60 * retraining_policy_level) * safety_penalty
        labor_delta = -unrest_delta * 1.4
        anti_delta = strat["anti_delta"] * (adoption / 50.0)

    next_state = FoundationModelState(
        model_id=model.model_id,
        generation=model.generation,
        status=status,
        compute_pflops=model.compute_pflops,
        power_gw_secured=model.power_gw_secured,
        data_quality_index=model.data_quality_index,
        alignment_safety_score=model.alignment_safety_score,
        research_talent_index=model.research_talent_index,
        training_progress_pct=round(progress, 2),
        deployment_strategy=model.deployment_strategy,
        cyber_weight_security=model.cyber_weight_security,
        global_adoption_pct=round(adoption, 2),
    )
    return FoundationStepReport(
        next_state=next_state,
        quarterly_capex_required=round(capex_req, 4),
        quarterly_ai_revenue=round(ai_revenue, 4),
        grid_power_drawn_gw=round(grid_drawn, 3),
        grid_stress_price_delta=grid_stress_delta,
        macro_automation_boost=round(macro_auto_boost, 5),
        labor_approval_delta=round(labor_delta, 2),
        unrest_delta=round(unrest_delta, 2),
        antitrust_delta=round(anti_delta, 2),
        weight_theft_occurred=theft_occurred,
    )
