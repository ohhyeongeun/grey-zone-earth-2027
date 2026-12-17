from dataclasses import dataclass

# 산업별 기본 원가율, EBITDA 멀티플, 성장주 매출 멀티플, 에너지·물류 민감도
INDUSTRY_PARAMS = {
    "AI_LAB":        {"cogs": 0.38, "ebitda_m": 18.0, "rev_m": 4.5, "w_e": 0.45, "w_f": 0.05},
    "SEMICONDUCTOR": {"cogs": 0.52, "ebitda_m": 14.0, "rev_m": 2.2, "w_e": 0.30, "w_f": 0.20},
    "ENERGY_SMR":    {"cogs": 0.58, "ebitda_m": 11.0, "rev_m": 1.2, "w_e": 0.15, "w_f": 0.15},
    "DEFENSE":       {"cogs": 0.64, "ebitda_m": 12.0, "rev_m": 1.5, "w_e": 0.15, "w_f": 0.25},
    "SHIPPING":      {"cogs": 0.68, "ebitda_m":  7.5, "rev_m": 0.8, "w_e": 0.40, "w_f": 0.50},
    "FINANCE":       {"cogs": 0.30, "ebitda_m": 10.0, "rev_m": 1.8, "w_e": 0.05, "w_f": 0.05},
}

LIFECYCLE_ORDER = ["BOOTSTRAP", "SERIES_A_D", "GROWTH", "PUBLIC_IPO", "HOLDING_CO", "MEGACORP"]

@dataclass
class CorporationState:
    corp_id: str
    industry: str
    lifecycle_stage: str
    base_quarterly_revenue: float   # $B
    rd_capex_budget: float          # $B (파운데이션 모델 학습비 포함)
    cash_balance: float             # $B
    total_debt: float               # $B
    backlog_value: float            # $B (방산·조선·장기계약 수주잔고)
    is_public: bool
    antitrust_pressure: float       # 0.0 ~ 100.0
    vertical_subsidiaries: int = 0  # 수직계열화 자회사 수
    owns_deployed_ai: bool = False  # 배포된 파운데이션 모델 보유 여부

@dataclass(frozen=True)
class CorpQuarterReport:
    next_state: CorporationState
    quarterly_revenue: float
    quarterly_cogs: float
    quarterly_interest_exp: float
    quarterly_tax_exp: float
    quarterly_net_income: float
    market_cap: float
    debt_to_ebitda: float
    is_systemically_important: bool
    liquidity_distress: bool
    suggested_stage: str

def step_corporation_quarter(
    corp: CorporationState,
    country_gdp_nominal: float,        # $B (sim_countries.gdp_nominal)
    country_gdp_growth: float,         # 연간 성장률
    country_bond_yield_10y: float,     # sim_countries.bond_yield_10y
    country_tax_rate: float,           # sim_countries.nominal_tax_rate
    energy_price_delta: float = 0.0,   # 기준 대비 에너지 가격 변동률 (예: +0.25)
    freight_cost_delta: float = 0.0,   # 해상 관문 충격 변동률
    cbam_tariff_rate: float = 0.0,     # 탄소국경세 추가 부담률
    subsidy_tax_credit: float = 0.0,   # 체제 핵심 기업 협상 세액공제 (0.0~0.30)
    backlog_rec_rate: float = 0.12,    # 분기당 수주잔고 매출 인식률
) -> CorpQuarterReport:
    p = INDUSTRY_PARAMS.get(corp.industry, INDUSTRY_PARAMS["DEFENSE"])

    # 1. 매출 및 수직계열화 원가 절감 (자회사당 6%, 최대 24%)
    anti_ratio = corp.antitrust_pressure / 100.0
    recognized_backlog = corp.backlog_value * backlog_rec_rate
    revenue = (
        corp.base_quarterly_revenue * (1.0 + country_gdp_growth / 4.0) * (1.0 - 0.18 * anti_ratio)
        + recognized_backlog
    )
    vi_discount = min(0.24, 0.06 * corp.vertical_subsidiaries)
    cost_shock = 1.0 + p["w_e"] * energy_price_delta + p["w_f"] * freight_cost_delta + cbam_tariff_rate
    cogs = max(0.0, revenue * p["cogs"] * max(0.6, cost_shock) * (1.0 - vi_discount))

    # 2. 영업이익, 이자비용(구축효과 국채금리 직결), 순이익
    ebitda = revenue - cogs - (corp.rd_capex_budget * 0.65)
    ann_ebitda = max(0.05, ebitda * 4.0)
    debt_to_ebitda = corp.total_debt / ann_ebitda

    corp_spread = 0.015 + 0.035 * (max(0.0, debt_to_ebitda - 2.5) ** 2)
    interest_exp = corp.total_debt * (country_bond_yield_10y + corp_spread) / 4.0

    ebt = revenue - cogs - corp.rd_capex_budget - interest_exp
    eff_tax_rate = max(0.0, country_tax_rate * (1.0 - subsidy_tax_credit))
    tax_exp = max(0.0, ebt) * eff_tax_rate
    net_income = ebt - tax_exp

    # 3. 현금흐름·밸류에이션·체제 핵심 기업 판정
    next_cash = corp.cash_balance + net_income
    liquidity_distress = (next_cash < 0.0 and debt_to_ebitda > 5.0)

    rate_discount = 1.0 + 7.5 * max(0.0, country_bond_yield_10y - 0.03)
    ev_component = (p["ebitda_m"] / rate_discount) * max(0.0, ebitda * 4.0) + p["rev_m"] * (revenue * 4.0) * 0.35
    market_cap = max(0.01, (ev_component - corp.total_debt + max(0.0, next_cash)) * (1.0 - 0.30 * anti_ratio))

    gdp_share = (revenue * 4.0) / max(1.0, country_gdp_nominal)
    is_systemic = (gdp_share >= 0.025) or corp.owns_deployed_ai or (market_cap >= country_gdp_nominal * 0.08)

    # 체제 핵심 기업이 되면 독과점 압박 자연 누적
    next_antitrust = min(100.0, corp.antitrust_pressure + (2.5 if is_systemic else -0.5))
    next_antitrust = max(0.0, next_antitrust)

    # 4. 기업 생애주기 승급 판정
    stage = corp.lifecycle_stage
    if is_systemic and market_cap >= 150.0 and corp.vertical_subsidiaries >= 3:
        stage = "MEGACORP"
    elif corp.is_public and corp.vertical_subsidiaries >= 2:
        stage = "HOLDING_CO"
    elif corp.is_public:
        stage = "PUBLIC_IPO"
    elif revenue * 4.0 >= 1.0:
        stage = "GROWTH"

    next_state = CorporationState(
        corp_id=corp.corp_id,
        industry=corp.industry,
        lifecycle_stage=stage,
        base_quarterly_revenue=round(corp.base_quarterly_revenue * (1.0 + max(-0.05, country_gdp_growth / 4.0)), 4),
        rd_capex_budget=corp.rd_capex_budget,
        cash_balance=round(next_cash, 4),
        total_debt=round(corp.total_debt, 4),
        backlog_value=round(max(0.0, corp.backlog_value - recognized_backlog), 4),
        is_public=corp.is_public,
        antitrust_pressure=round(next_antitrust, 2),
        vertical_subsidiaries=corp.vertical_subsidiaries,
        owns_deployed_ai=corp.owns_deployed_ai,
    )
    return CorpQuarterReport(
        next_state=next_state,
        quarterly_revenue=round(revenue, 4),
        quarterly_cogs=round(cogs, 4),
        quarterly_interest_exp=round(interest_exp, 4),
        quarterly_tax_exp=round(tax_exp, 4),
        quarterly_net_income=round(net_income, 4),
        market_cap=round(market_cap, 4),
        debt_to_ebitda=round(debt_to_ebitda, 2),
        is_systemically_important=is_systemic,
        liquidity_distress=liquidity_distress,
        suggested_stage=stage,
    )
