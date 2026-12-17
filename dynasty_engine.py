from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List
import random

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
    corp_market_cap: float
    equity_pct: float
    voting_pct: float


@dataclass
class HeirCandidate:
    character_id: str
    is_designated_heir: bool
    competence_score: float
    loyalty: float
    rivalry_score: float


@dataclass(frozen=True)
class SuccessionOutcome:
    new_head_character_id: str
    total_tax_due: float
    remaining_family_office_aum: float
    updated_holdings: List[EquityHolding]
    control_retained_map: Dict[str, bool]
    sibling_war_triggered: bool
    activist_raid_triggered: bool
    tax_scandal_triggered: bool
    market_cap_shock_pct: float


def execute_dynasty_succession(
    family_office_aum: float,
    governance_vehicle: str,
    holdings: List[EquityHolding],
    members: List[HeirCandidate],
    country_inheritance_tax: float,
    country_rule_of_law: float,
    rng: random.Random,
) -> SuccessionOutcome:
    gov = GOVERNANCE_PROFILES.get(governance_vehicle, GOVERNANCE_PROFILES["DIRECT"])

    designated = [m for m in members if m.is_designated_heir]
    heir = designated[0] if designated else max(members, key=lambda m: m.competence_score)
    rivals = [m for m in members if m.character_id != heir.character_id]

    total_equity_val = sum(h.corp_market_cap * (h.equity_pct / 100.0) for h in holdings)
    gross_estate = family_office_aum + total_equity_val
    tax_due = gross_estate * country_inheritance_tax * gov["tax_mult"]

    liquid_cash = family_office_aum * 0.70
    cash_paid = min(liquid_cash, tax_due)
    remaining_aum = family_office_aum - cash_paid
    tax_shortfall = max(0.0, tax_due - cash_paid)

    liquidation_ratio = min(1.0, tax_shortfall / max(1e-6, total_equity_val)) if tax_shortfall > 0 else 0.0

    updated_holdings: List[EquityHolding] = []
    control_map: Dict[str, bool] = {}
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
        control_map[h.target_corp_id] = (new_vote >= 33.4)
        max_wedge = max(max_wedge, new_vote - new_eq)
        min_equity = min(min_equity, new_eq)

    max_rivalry = max((r.rivalry_score for r in rivals), default=0.0)
    p_sibling = max(0.02, min(0.85, 0.05 + 0.55 * (max_rivalry / 100.0) + 0.30 * (1.0 - heir.competence_score / 100.0)))
    sibling_war = (len(rivals) > 0) and (rng.random() < p_sibling)

    p_activist = 0.05 + (0.35 if min_equity < 25.0 else 0.0) + (max_wedge / 100.0) * 0.40
    activist_raid = (len(holdings) > 0) and (rng.random() < min(0.80, p_activist))

    scandal_prob = gov["base_scandal"] * (country_rule_of_law if governance_vehicle == "OFFSHORE_TRUST" else 1.0)
    tax_scandal = rng.random() < min(0.75, scandal_prob)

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
