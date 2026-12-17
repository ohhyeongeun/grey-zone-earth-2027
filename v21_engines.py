import math
from dataclasses import dataclass


@dataclass(frozen=True)
class LafferResult:
    optimal_tax_rate: float
    compliance_ratio: float
    tax_revenue: float
    effective_tax_rate: float
    shadow_economy_ratio: float
    capital_flight_rate: float
    is_prohibitive_zone: bool  # 최적 세율 초과 여부

def compute_laffer_revenue(
    gdp: float,
    nominal_tax_rate: float,      # 0.0 ~ 0.90
    rule_of_law: float,           # 0.0 ~ 1.0
    capital_openness: float,      # 0.0 ~ 1.0
    global_avg_tax_rate: float = 0.28,
    curvature_p: float = 4.0,
) -> LafferResult:
    tau = max(0.0, min(0.90, nominal_tax_rate))
    tau_star = max(0.30, min(0.58, 0.42 + 0.16 * rule_of_law - 0.10 * capital_openness))

    compliance = math.exp(-((tau / tau_star) ** curvature_p) / curvature_p)
    effective_rate = tau * compliance
    revenue = gdp * effective_rate

    excess_tax = max(0.0, tau - global_avg_tax_rate)
    # 분기당 자본 이탈률 상한 8%
    capital_flight = min(0.08, 0.35 * capital_openness * (excess_tax ** 2))

    return LafferResult(
        optimal_tax_rate=round(tau_star, 4),
        compliance_ratio=round(compliance, 4),
        tax_revenue=round(revenue, 4),
        effective_tax_rate=round(effective_rate, 4),
        shadow_economy_ratio=round(1.0 - compliance, 4),
        capital_flight_rate=round(capital_flight, 4),
        is_prohibitive_zone=(tau > tau_star),
    )

from dataclasses import dataclass

RATING_SCALE = [
    (0.010, "AAA"), (0.016, "AA"), (0.024, "A"), (0.036, "BBB"),
    (0.055, "BB"),  (0.080, "B"),  (0.115, "CCC"), (0.160, "CC"),
    (0.220, "C"),   (1.000, "D"),
]

@dataclass(frozen=True)
class FiscalFinanceResult:
    bond_yield: float
    sovereign_spread: float
    credit_rating: str
    crowding_out_gdp_ratio: float   # 민간투자 위축분 / GDP
    cb_conflict_triggered: bool     # 중앙은행-정부 정책 갈등 발생 여부
    contagion_emission: float       # 타국 전염 강도 (0.0 ~ 1.0)

def evaluate_sovereign_finance(
    debt_to_gdp: float,
    fiscal_deficit_ratio: float,     # 적자면 양수 (예: 0.05 = GDP 대비 5% 적자)
    policy_rate: float,
    inflation: float,
    political_stability: float,      # 0.0 ~ 1.0
    cb_independence: float,          # 0.0 ~ 1.0
    reserve_currency_share: float,   # 0.0 ~ 0.60 (USD ~0.58)
    capacity_utilization: float,     # 0.50 ~ 1.00 (경기 과열도 u)
    neutral_real_rate: float = 0.015,
) -> FiscalFinanceResult:
    d_crit = 0.75 + 0.85 * reserve_currency_share
    deficit_pos = max(0.0, fiscal_deficit_ratio)

    spread = (
        0.005
        + 0.025 * max(0.0, debt_to_gdp - 0.50)
        + 0.140 * (max(0.0, debt_to_gdp - d_crit) ** 2)
        + 0.180 * deficit_pos
        + 0.040 * (1.0 - political_stability)
        + 0.020 * (1.0 - cb_independence)
    )
    bond_yield = max(0.0, policy_rate + inflation + spread)
    real_bond_rate = bond_yield - inflation

    # 구축효과: 설비 가동률(u)이 높을수록 국채 발행이 민간 신용을 직접 구축
    rate_drag = 0.45 * capacity_utilization * max(0.0, real_bond_rate - neutral_real_rate)
    credit_drag = 0.35 * (capacity_utilization ** 2) * deficit_pos
    crowding_out_ratio = min(0.15, rate_drag + credit_drag)

    rating = "D"
    for threshold, label in RATING_SCALE:
        if spread <= threshold:
            rating = label
            break

    # 고물가 + 대규모 재정적자 + 높은 중앙은행 독립성 -> 정책 충돌 이벤트
    cb_conflict = (inflation > 0.045 and deficit_pos > 0.04 and cb_independence > 0.65)
    contagion = max(0.0, min(1.0, (spread - 0.08) * 5.0)) if rating in {"CCC", "CC", "C", "D"} else 0.0

    return FiscalFinanceResult(
        bond_yield=round(bond_yield, 4),
        sovereign_spread=round(spread, 4),
        credit_rating=rating,
        crowding_out_gdp_ratio=round(crowding_out_ratio, 4),
        cb_conflict_triggered=cb_conflict,
        contagion_emission=round(contagion, 4),
    )

def propagate_financial_contagion(
    emissions: dict[str, float],                     # {country_id: contagion_emission}
    exposure_matrix: dict[str, dict[str, float]],    # {target_id: {source_id: weight}}
    fx_reserve_adequacy: dict[str, float],           # {country_id: 0.0~1.0}
) -> dict[str, float]:
    spread_shocks: dict[str, float] = {}
    for target, sources in exposure_matrix.items():
        raw_shock = sum(w * emissions.get(src, 0.0) for src, w in sources.items() if src != target)
        buffer = 1.0 - 0.5 * fx_reserve_adequacy.get(target, 0.5)
        spread_shocks[target] = round(min(0.12, raw_shock * 0.08 * buffer), 4)
    return spread_shocks

from dataclasses import dataclass


@dataclass
class DemographicState:
    youth: float             # 0~14세 (단위: 백만 명)
    working: float           # 15~64세 (단위: 백만 명)
    elderly: float           # 65세 이상 (단위: 백만 명)
    tfr: float               # 합계출산율 (예: 한국 0.75)
    life_expectancy: float   # 기대수명 (예: 83.5)
    pension_replacement: float = 0.40  # 소득대체율
    pension_coverage: float = 0.75     # 수급률

@dataclass(frozen=True)
class DemographicStepReport:
    next_state: DemographicState
    oadr: float                    # 노년부양비
    pension_gdp_ratio: float       # GDP 대비 연금 지출
    healthcare_gdp_ratio: float    # GDP 대비 의료 지출
    fiscal_cliff_drag: float       # 합산 의무지출 (GDP 대비)
    brain_drain_tfp_delta: float   # 두뇌 유출입에 따른 연간 TFP 증감
    potential_gdp_growth: float    # 연간 잠재성장률

def step_demographics_annual(
    state: DemographicState,
    gdp_per_capita: float,
    rd_index: float,               # 0.0 ~ 1.0
    rule_of_law: float,            # 0.0 ~ 1.0
    peer_avg_utility: float,       # 글로벌/권역 평균 인재 매력도 지수
    retirement_age_delta: float = 0.0,   # 정년 연장 (0~5년)
    net_immigration_rate: float = 0.0,   # 생산가능인구 대비 순이민율
    automation_growth: float = 0.015,    # 자동화·AI 자본 심화율
    base_tfp_growth: float = 0.008,
) -> DemographicStepReport:
    # 1. 코호트 전이
    births = state.working * 0.25 * (state.tfr / 30.0)
    youth_to_work = state.youth / 15.0
    retire_rate = 1.0 / (50.0 + max(0.0, min(5.0, retirement_age_delta)))
    work_to_elder = state.working * retire_rate
    elder_mortality = state.elderly / max(5.0, state.life_expectancy - (65.0 + retirement_age_delta))

    # 순이민은 주로 생산가능인구에 유입
    net_migrants = state.working * net_immigration_rate

    next_youth = max(0.001, state.youth + births - youth_to_work)
    next_working = max(0.001, state.working + youth_to_work - work_to_elder + net_migrants)
    next_elderly = max(0.001, state.elderly + work_to_elder - elder_mortality)
    total_pop = next_youth + next_working + next_elderly

    # 2. 노년부양비 및 재정 절벽 의무지출
    oadr = next_elderly / next_working
    elder_share = next_elderly / total_pop
    pension_gdp = min(0.28, oadr * state.pension_replacement * state.pension_coverage)
    healthcare_gdp = min(0.22, 0.03 + 0.45 * (elder_share ** 1.5))

    # 3. 두뇌 유출/유입 및 잠재성장률
    utility = 0.45 * math.log(max(500.0, gdp_per_capita) / 10000.0 + 1.0) + 0.30 * rd_index + 0.25 * rule_of_law
    brain_tfp_delta = 0.008 * math.tanh((utility - peer_avg_utility) / 0.60)

    labor_growth = (next_working - state.working) / state.working
    potential_growth = base_tfp_growth + brain_tfp_delta + 0.55 * labor_growth + 0.30 * automation_growth

    next_state = DemographicState(
        youth=round(next_youth, 5),
        working=round(next_working, 5),
        elderly=round(next_elderly, 5),
        tfr=state.tfr,
        life_expectancy=state.life_expectancy,
        pension_replacement=state.pension_replacement,
        pension_coverage=state.pension_coverage,
    )
    return DemographicStepReport(
        next_state=next_state,
        oadr=round(oadr, 4),
        pension_gdp_ratio=round(pension_gdp, 4),
        healthcare_gdp_ratio=round(healthcare_gdp, 4),
        fiscal_cliff_drag=round(pension_gdp + healthcare_gdp, 4),
        brain_drain_tfp_delta=round(brain_tfp_delta, 5),
        potential_gdp_growth=round(potential_growth, 4),
    )

import random
from dataclasses import dataclass
from enum import IntEnum


class EscalationStage(IntEnum):
    NORMAL = 0
    DIPLOMATIC_PROTEST = 1
    ECONOMIC_SANCTIONS = 2
    GREY_ZONE_FRICTION = 3
    LIMITED_CONFLICT = 4
    STRATEGIC_CRISIS = 5

UP_THRESHOLDS = {1: 20.0, 2: 40.0, 3: 60.0, 4: 80.0, 5: 92.0}
DOWN_THRESHOLDS = {1: 12.0, 2: 30.0, 3: 48.0, 4: 68.0, 5: 82.0}
BASE_MISCALC_PROB = {0: 0.0, 1: 0.0, 2: 0.005, 3: 0.020, 4: 0.045, 5: 0.0}

@dataclass
class BilateralCrisisState:
    stage: EscalationStage
    tension: float                 # 0.0 ~ 100.0
    hotline_integrity: float       # 0.0 ~ 1.0 (위기 소통 채널)
    intel_fog: float               # 0.0 ~ 1.0 (정보 안개 수준)
    backchannel_active: bool = False

@dataclass(frozen=True)
class CrisisTransitionEvent:
    next_state: BilateralCrisisState
    miscalculation_occurred: bool
    backchannel_leaked: bool
    audience_cost_penalty: float   # 국내 지지율 페널티

def step_escalation_ladder(
    state: BilateralCrisisState,
    tension_delta: float,
    hawkish_factor: float,         # 0.5(온건) ~ 1.8(강경 독트린)
    opsec_level: float,            # 0.0 ~ 1.0 (막후 협상 보안성)
    rng: random.Random,
) -> CrisisTransitionEvent:
    new_tension = max(0.0, min(100.0, state.tension + tension_delta))
    leaked = False
    audience_penalty = 0.0

    # 막후 협상 작동 시 조용한 긴장 완화 (단, 누설 리스크 존재)
    if state.backchannel_active and state.stage >= EscalationStage.DIPLOMATIC_PROTEST:
        leak_prob = 0.25 * (1.0 - opsec_level)
        if rng.random() < leak_prob:
            leaked = True
            new_tension = min(100.0, new_tension + 10.0)
            audience_penalty = 0.08
        else:
            new_tension = max(0.0, new_tension - 6.5)

    stage = state.stage
    # 이력 현상(Hysteresis) 적용 단계 전이
    while stage < EscalationStage.STRATEGIC_CRISIS and new_tension >= UP_THRESHOLDS[stage + 1]:
        stage = EscalationStage(stage + 1)
    while stage > EscalationStage.NORMAL and new_tension <= DOWN_THRESHOLDS[stage]:
        stage = EscalationStage(stage - 1)

    # 비자발적 전략적 오판 체크
    miscalc = False
    if stage < EscalationStage.STRATEGIC_CRISIS:
        p_miscalc = (
            BASE_MISCALC_PROB[stage]
            * (1.0 - 0.75 * state.hotline_integrity)
            * (1.0 + 0.80 * state.intel_fog)
            * hawkish_factor
        )
        if rng.random() < min(0.35, p_miscalc):
            miscalc = True
            stage = EscalationStage(stage + 1)
            new_tension = max(new_tension, UP_THRESHOLDS[stage] + 2.0)

    next_state = BilateralCrisisState(
        stage=stage,
        tension=round(new_tension, 2),
        hotline_integrity=state.hotline_integrity,
        intel_fog=state.intel_fog,
        backchannel_active=(False if leaked else state.backchannel_active),
    )
    return CrisisTransitionEvent(
        next_state=next_state,
        miscalculation_occurred=miscalc,
        backchannel_leaked=leaked,
        audience_cost_penalty=audience_penalty,
    )

from dataclasses import dataclass

SOURCE_WEIGHT = {"A": 1.00, "B": 0.82, "C": 0.62, "D": 0.38, "E": 0.15, "F": 0.25}
INFO_LLR = {1: 1.80, 2: 1.25, 3: 0.70, 4: 0.25, 5: -0.90, 6: 0.00}

@dataclass(frozen=True)
class IntelReport:
    report_id: str
    origin_hash: str         # 원본 출처 해시 (순환보도 중복 차단용)
    modality: str            # "OSINT" | "SIGINT" | "IMINT" | "HUMINT"
    source_grade: str        # "A" ~ "F"
    info_grade: int          # 1 ~ 6
    polarity: int            # +1 (가설 지지), -1 (가설 반박)

@dataclass(frozen=True)
class FusedAssessment:
    posterior_probability: float
    fused_source_grade: str
    fused_info_grade: int
    unique_origins_used: int
    duplicates_filtered: int
    modalities_corroborated: list[str]
    contradiction_index: float
    red_team_alert: bool

def _logit(p: float) -> float:
    p_c = max(1e-4, min(1.0 - 1e-4, p))
    return math.log(p_c / (1.0 - p_c))

def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, x))))

def fuse_nato_intelligence(
    reports: list[IntelReport],
    prior_prob: float = 0.50,
) -> FusedAssessment:
    # 1. origin_hash 기준 최고 신뢰 출처 1건만 유지 (순환보도 차단)
    best_by_origin: dict[str, IntelReport] = {}
    for rep in reports:
        prev = best_by_origin.get(rep.origin_hash)
        if prev is None or SOURCE_WEIGHT[rep.source_grade] > SOURCE_WEIGHT[prev.source_grade]:
            best_by_origin[rep.origin_hash] = rep

    unique_reports = list(best_by_origin.values())
    duplicates = len(reports) - len(unique_reports)

    support_mass = 0.0
    refute_mass = 0.0
    pos_modalities: set[str] = set()
    total_llr = 0.0
    best_src_rank = 5  # F

    rank_map = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "F": 5}
    inv_rank = ["A", "B", "C", "D", "E", "F"]

    for rep in unique_reports:
        w = SOURCE_WEIGHT.get(rep.source_grade, 0.25)
        llr = INFO_LLR.get(rep.info_grade, 0.0)
        signed_evidence = rep.polarity * w * llr

        if signed_evidence > 0:
            support_mass += signed_evidence
            pos_modalities.add(rep.modality)
        elif signed_evidence < 0:
            refute_mass += abs(signed_evidence)

        total_llr += signed_evidence
        best_src_rank = min(best_src_rank, rank_map.get(rep.source_grade, 5))

    # 2. 이종 첩보(Multi-INT) 교차 검증 시너지 적용
    synergy = 1.0 + 0.20 * max(0, len(pos_modalities) - 1)
    posterior = _sigmoid(_logit(prior_prob) + total_llr * synergy)

    contradiction = (2.0 * min(support_mass, refute_mass)) / (support_mass + refute_mass + 1e-6)
    red_team_alert = (contradiction >= 0.45 and len(unique_reports) >= 2)

    # 3. 최종 NATO 등급 매핑
    if len(unique_reports) == 0:
        fused_info = 6
    elif red_team_alert:
        fused_info = 4  # 모순 존재 시 강제 보류(의심)
    elif posterior >= 0.88 and len(pos_modalities) >= 2:
        fused_info = 1  # 이종 독립 출처 교차 확증 (Confirmed)
    elif posterior >= 0.72:
        fused_info = 2  # 개연성 높음 (Probably True)
    elif posterior >= 0.50:
        fused_info = 3  # 가능성 있음 (Possibly True)
    elif posterior >= 0.25:
        fused_info = 4  # 의심스러움 (Doubtful)
    else:
        fused_info = 5  # 비현실적/거짓 (Improbable)

    # 독립 출처 2개 이상이 모순 없이 교차 지지하면 출처 등급 1단계 상향 (최대 A)
    if len(pos_modalities) >= 2 and not red_team_alert and best_src_rank > 0:
        best_src_rank -= 1

    return FusedAssessment(
        posterior_probability=round(posterior, 4),
        fused_source_grade=inv_rank[best_src_rank],
        fused_info_grade=fused_info,
        unique_origins_used=len(unique_reports),
        duplicates_filtered=duplicates,
        modalities_corroborated=sorted(pos_modalities),
        contradiction_index=round(contradiction, 4),
        red_team_alert=red_team_alert,
    )
