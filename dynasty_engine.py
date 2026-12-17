import random
from dataclasses import dataclass

GOVERNANCE_PROFILES = {
    "DIRECT":            {"tax_mult": 1.00, "vote_lev": 1.00, "base_scandal": 0.05},
    "HOLDING_CO":        {"tax_mult": 0.85, "vote_lev": 1.45, "base_scandal": 0.12},
    "PUBLIC_FOUNDATION": {"tax_mult": 0.40, "vote_lev": 1.35, "base_scandal": 0.18},
    "DUAL_CLASS":        {"tax_mult": 0.90, "vote_lev": 2.20, "base_scandal": 0.15},
    "OFFSHORE_TRUST":    {"tax_mult": 0.25, "vote_lev": 1.15, "base_scandal": 0.45},
}

@dataclass
class EquityHolding:
    target_corp_id: str
    corp_market_cap: float      # $B
    equity_pct: float           # 0 ~ 100 (경제적 지분율)
    voting_pct: float           # 0 ~ 100 (의결권 비율)

@dataclass
class HeirCandidate:
    character_id: str
    is_designated_heir: bool
    competence_score: float     # 경영·금융·외교·공학 능력치 평균 (0 ~ 100)
    loyalty: float              # 0 ~ 100
    rivalry_score: float        # 형제간 갈등 지수 (0 ~ 100)

@dataclass(frozen=True)
class SuccessionOutcome:
    new_head_character_id: str
    total_tax_due: float                # $B
    remaining_family_office_aum: float  # $B
    updated_holdings: list[EquityHolding]
    control_retained_map: dict[str, bool]  # 의결권 33.4% 이상 특별결의 방어 여부
    sibling_war_triggered: bool         # 형제의 난 딜레마 발생 여부
    activist_raid_triggered: bool       # 행동주의 펀드 공격 발생 여부
    tax_scandal_triggered: bool         # 역외신탁/재단 세무조사 스캔들 발생 여부
    market_cap_shock_pct: float         # 승계 불확실성에 따른 계열사 시총 단기 충격

def execute_dynasty_succession(
    family_office_aum: float,           # $B
    governance_vehicle: str,            # sim_dynasties.governance_vehicle
    holdings: list[EquityHolding],
    members: list[HeirCandidate],
    country_inheritance_tax: float,     # sim_countries.inheritance_tax_rate (예: 한국 0.50, 미국 0.40)
    country_rule_of_law: float,         # sim_politics.rule_of_law (0.0 ~ 1.0)
    rng: random.Random,
) -> SuccessionOutcome:
    gov = GOVERNANCE_PROFILES.get(governance_vehicle, GOVERNANCE_PROFILES["DIRECT"])

    # 1. 지명 후계자 선정 (없으면 역량 최상위 구성원)
    designated = [m for m in members if m.is_designated_heir]
    heir = designated[0] if designated else max(members, key=lambda m: m.competence_score)
    rivals = [m for m in members if m.character_id != heir.character_id]

    # 2. 총 과세표준 및 상속세 산출
    total_equity_val = sum(h.corp_market_cap * (h.equity_pct / 100.0) for h in holdings)
    gross_estate = family_office_aum + total_equity_val
    tax_due = gross_estate * country_inheritance_tax * gov["tax_mult"]

    # 패밀리오피스 유동성(최대 70%)으로 우선 납부 후 부족분 지분 강제 매각
    liquid_cash = family_office_aum * 0.70
    cash_paid = min(liquid_cash, tax_due)
    remaining_aum = family_office_aum - cash_paid
    tax_shortfall = max(0.0, tax_due - cash_paid)

    liquidation_ratio = min(1.0, tax_shortfall / max(1e-6, total_equity_val)) if tax_shortfall > 0 else 0.0

    updated_holdings: list[EquityHolding] = []
    control_map: dict[str, bool] = {}
    max_wedge = 0.0
    min_equity = 100.0

    for h in holdings:
        new_eq = max(0.0, h.equity_pct * (1.0 - liquidation_ratio))
        new_vote = min(100.0, new_eq * gov["vote_lev"])
        updated_holdings.append(EquityHolding(
            target_corp_id=h.target_corp_id,
            corp_market_cap=h.corp_market_cap,
            equity_pct=round(new_eq, 2),
            voting_pct=round(new_vote, 2),
        ))
        # 의결권 33.4% 이상 확보 시 핵심 주총 특별결의 방어 가능
        control_map[h.target_corp_id] = (new_vote >= 33.4)
        max_wedge = max(max_wedge, new_vote - new_eq)
        min_equity = min(min_equity, new_eq)

    # 3. 세대 승계 위기 이벤트 판정 (형제의 난 / 행동주의 펀드 / 세무 스캔들)
    max_rivalry = max((r.rivalry_score for r in rivals), default=0.0)
    p_sibling = max(0.02, min(0.85, 0.05 + 0.55 * (max_rivalry / 100.0) + 0.30 * (1.0 - heir.competence_score / 100.0)))
    sibling_war = (len(rivals) > 0) and (rng.random() < p_sibling)

    # 경제적 지분이 25% 미만이고 소유-지배 괴리가 클수록 행동주의 펀드 공격 위험 급등
    p_activist = 0.05 + (0.35 if min_equity < 25.0 else 0.0) + (max_wedge / 100.0) * 0.40
    activist_raid = (len(holdings) > 0) and (rng.random() < min(0.80, p_activist))

    scandal_prob = gov["base_scandal"] * (country_rule_of_law if governance_vehicle == "OFFSHORE_TRUST" else 1.0)
    tax_scandal = rng.random() < min(0.75, scandal_prob)

    # 단기 시장 충격 (위기 발생 수에 비례해 계열사 시총 하락)
    shock = 0.0
    if sibling_war:
        shock -= 0.12
    if activist_raid:
        shock -= 0.06
    if tax_scandal:
        shock -= 0.09

    return SuccessionOutcome(
        new_head_character_id=heir.character_id,
        total_tax_due=round(tax_due, 4),
        remaining_family_office_aum=round(remaining_aum, 4),
        updated_holdings=updated_holdings,
        control_retained_map=control_map,
        sibling_war_triggered=sibling_war,
        activist_raid_triggered=activist_raid,
        tax_scandal_triggered=tax_scandal,
        market_cap_shock_pct=round(shock, 4),
    )
