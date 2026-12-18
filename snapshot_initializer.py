from __future__ import annotations

import json
import random
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, Engine, text

# =============================================================================
# 1. 공통 유틸리티 (RNG 직렬화 · ID 생성)
# =============================================================================

def serialize_rng(rng: random.Random) -> str:
    version, internal_state, gauss_next = rng.getstate()
    return json.dumps({"v": version, "s": list(internal_state), "g": gauss_next})


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


# =============================================================================
# 2. 초기화 요청 파라미터 & 결과 객체
# =============================================================================

@dataclass(frozen=True)
class WorldInitConfig:
    world_name: str
    world_type: str = "REAL_WORLD"        # REAL_WORLD | HISTORICAL | ALTERNATE | CUSTOM_SANDBOX | LIVE_OBSERVATION
    start_date: str = "2027-01-01"        # ISO-8601 (YYYY-MM-DD)
    real_data_cutoff: str = "2026-12-31"  # 미래 정보 차단 기준일 (이 날짜 초과 관측값은 배제)
    difficulty: str = "NORMAL"            # INTRO | NORMAL | EXPERT | REALISM
    real_event_mode: str = "INDEPENDENT"  # INDEPENDENT | REFERENCE_NEWS | EXOGENOUS_SHOCK
    rng_seed: int = 20270101
    is_multiplayer: bool = False
    dataset_version: str = "rw-2026.12"
    map_data_version: str = "natural-earth-110m-v2"
    rules_version: str = "v2.3.0"
    # ALTERNATE / CUSTOM_SANDBOX용 국가별 오버라이드 (선택)
    custom_overrides: dict[str, dict[str, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class WorldInitResult:
    snapshot_id: str
    world_id: str
    world_type: str
    start_date: str
    real_data_cutoff: str
    rng_seed: int
    countries_initialized: int
    chokepoints_initialized: int
    bilateral_pairs_initialized: int
    corporations_initialized: int
    unknown_metrics_count: int            # UNKNOWN으로 보존된(0 대체 방지) 지표 수
    provenance_summary: dict[str, int]    # OBSERVED / ESTIMATED / FORECAST / UNKNOWN 집계


# =============================================================================
# 3. 기본 매핑 규칙 (관측값 누락 시 명시적 ESTIMATED 모델 기본값)
# =============================================================================

# rw_observations metric_code -> (기본 추정치, 단위)
# 주의: 기본값은 STRICTLY 'SIMULATED/ESTIMATED' 모델 계산용이며,
# provenance_json에는 누락 사실이 'UNKNOWN' 또는 'ESTIMATED'로 명확히 기록됨.
MODEL_DEFAULTS: dict[str, float] = {
    "GDP_NOMINAL": 150.0,           # $B
    "GDP_GROWTH": 0.024,
    "INFLATION_RATE": 0.028,
    "UNEMPLOYMENT_RATE": 0.048,
    "POLICY_RATE": 0.035,
    "BOND_YIELD_10Y": 0.042,
    "DEBT_TO_GDP": 0.58,
    "FISCAL_BALANCE_RATIO": -0.025,
    "NOMINAL_TAX_RATE": 0.28,
    "INHERITANCE_TAX_RATE": 0.20,
    "CAPITAL_OPENNESS": 0.68,
    "CB_INDEPENDENCE": 0.72,
    "FX_RESERVES_USD_BN": 45.0,
    "RESERVE_CURRENCY_SHARE": 0.0,
    "FOOD_RESERVE_DAYS": 60.0,
    "ENERGY_SELF_SUFFICIENCY": 0.50,
    "POWER_GRID_SPARE_GW": 12.0,
    "WATER_STRESS_INDEX": 0.30,
    "CARBON_INTENSITY": 0.40,
    "PUBLIC_TRUST": 62.0,
    "STRATEGIC_DETERRENCE": 25.0,
    "STRATEGIC_STABILITY": 70.0,
    # 인구
    "POP_TOTAL_M": 20.0,
    "TFR": 1.45,
    "LIFE_EXPECTANCY": 76.5,
    "PENSION_REPLACEMENT": 0.40,
    "NET_IMMIGRATION_RATE": 0.001,
    # 정치
    "RULE_OF_LAW": 0.58,
    "CORRUPTION_INDEX": 0.42,
    "RULING_SEAT_SHARE": 0.48,
    "COALITION_SEAT_SHARE": 0.54,
}

DOCTRINES = [
    "REALIST",
    "LIBERAL_INSTITUTIONALIST",
    "MERCANTILIST",
    "REVISIONIST",
    "NON_ALIGNED",
]

MAJOR_CURRENCIES_DEFAULT = [
    {"code": "USD", "fx_per_usd": 1.0,    "reserve_share": 0.582, "shared_zone": False},
    {"code": "EUR", "fx_per_usd": 0.92,   "reserve_share": 0.198, "shared_zone": True},
    {"code": "JPY", "fx_per_usd": 152.0,  "reserve_share": 0.056, "shared_zone": False},
    {"code": "GBP", "fx_per_usd": 0.79,   "reserve_share": 0.049, "shared_zone": False},
    {"code": "CNY", "fx_per_usd": 7.22,   "reserve_share": 0.023, "shared_zone": False},
    {"code": "CHF", "fx_per_usd": 0.88,   "reserve_share": 0.002, "shared_zone": False},
    {"code": "KRW", "fx_per_usd": 1365.0, "reserve_share": 0.001, "shared_zone": False},
    {"code": "INR", "fx_per_usd": 84.0,   "reserve_share": 0.000, "shared_zone": False},
    {"code": "RUB", "fx_per_usd": 92.0,   "reserve_share": 0.000, "shared_zone": False},
]


# =============================================================================
# 4. 스냅샷 & 월드 초기화 엔진
# =============================================================================

class SnapshotInitializer:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def create_world_from_real_data(self, cfg: WorldInitConfig) -> WorldInitResult:
        """
        1) rw_*에서 real_data_cutoff 이하의 최신 관측값만 조회(미래 정보 차단)
        2) 불변 snap_* 생성
        3) 독립 sim_* 초기 행 및 결정론적 RNG 상태 생성
        """
        rng = random.Random(cfg.rng_seed)
        snapshot_id = new_id("snap")
        world_id = new_id("wld")
        now_iso = utc_now_iso()

        unknown_count = 0
        prov_counts: dict[str, int] = {
            "OBSERVED": 0, "ESTIMATED": 0, "FORECAST": 0, "SIMULATED": 0, "UNKNOWN": 0
        }

        with self.engine.begin() as conn:
            # 1) snap_worlds 등록
            conn.execute(
                text("""
                    INSERT INTO snap_worlds
                    (snapshot_id, world_type, start_date, real_data_cutoff,
                     dataset_version, map_data_version, rules_version, rng_seed, created_at)
                    VALUES (:sid, :wtype, :sdate, :cutoff, :dver, :mver, :rver, :seed, :now)
                """),
                {
                    "sid": snapshot_id, "wtype": cfg.world_type,
                    "sdate": cfg.start_date, "cutoff": cfg.real_data_cutoff,
                    "dver": cfg.dataset_version, "mver": cfg.map_data_version,
                    "rver": cfg.rules_version, "seed": cfg.rng_seed, "now": now_iso,
                },
            )

            # 2) sim_worlds 등록 (초기 RNG 상태 포함)
            conn.execute(
                text("""
                    INSERT INTO sim_worlds
                    (world_id, snapshot_id, world_name, is_multiplayer, difficulty,
                     real_event_mode, current_date, tick_count, global_order_type,
                     arctic_nsr_months, rng_state_json, updated_at)
                    VALUES (:wid, :sid, :wname, :mp, :diff, :rmode, :sdate, 0,
                            'MULTIPOLAR', 3.5, :rng_state, :now)
                """),
                {
                    "wid": world_id, "sid": snapshot_id, "wname": cfg.world_name,
                    "mp": 1 if cfg.is_multiplayer else 0,
                    "diff": cfg.difficulty, "rmode": cfg.real_event_mode,
                    "sdate": cfg.start_date, "rng_state": serialize_rng(rng), "now": now_iso,
                },
            )

            conn.execute(text("""
                INSERT INTO snap_province_baselines(snapshot_id,province_id,owner_country_id,core_countries_json)
                SELECT :s,province_id,country_id,json_array(country_id) FROM rw_provinces
            """),{"s":snapshot_id})
            conn.execute(text("""
                INSERT INTO sim_provinces(world_id,province_id,owner_country_id,controller_country_id,core_countries_json)
                SELECT :w,province_id,owner_country_id,owner_country_id,core_countries_json
                FROM snap_province_baselines WHERE snapshot_id=:s
            """),{"w":world_id,"s":snapshot_id})
            conn.execute(text("""
                INSERT INTO sim_admin_units(world_id,unit_id,owner_country_id,controller_country_id)
                SELECT :w,unit_id,country_id,country_id FROM rw_admin_units
            """),{"w":world_id})

            # 3) rw_entities에서 국가·자치지역, 해상 관문, 공개 기업 로드
            country_rows = conn.execute(
                text("""
                    SELECT entity_id, name_en, name_ko, metadata_json
                    FROM rw_entities
                    WHERE entity_type IN ('UN_MEMBER', 'UN_OBSERVER', 'AUTONOMOUS_TERRITORY', 'DISPUTED_REGION')
                    ORDER BY entity_id ASC
                """)
            ).mappings().all()

            chokepoint_rows = conn.execute(
                text("SELECT entity_id, name_en, name_ko, lat, lon FROM rw_entities WHERE entity_type = 'CHOKEPOINT' ORDER BY entity_id ASC")
            ).mappings().all()

            corp_rows = conn.execute(
                text("SELECT entity_id, name_en, parent_entity_id, lat, lon, metadata_json FROM rw_entities WHERE entity_type = 'PUBLIC_CORP' ORDER BY entity_id ASC")
            ).mappings().all()

            # 4) real_data_cutoff 이하의 최신 관측값 일괄 조회 (미래 정보 원천 차단)
            obs_map = self._load_cutoff_observations(conn, cfg.real_data_cutoff)

            # 5) 국가별 snap_country_baselines & sim_countries / sim_demographics / sim_politics 생성
            country_ids: list[str] = []
            for crow in country_rows:
                cid = crow["entity_id"]
                country_ids.append(cid)
                meta = json.loads(crow["metadata_json"] or "{}")
                c_obs = obs_map.get(cid, {})
                overrides = cfg.custom_overrides.get(cid, {})

                resolved, provenance, u_cnt = self._resolve_country_metrics(
                    c_obs=c_obs, overrides=overrides, prov_counts=prov_counts
                )
                unknown_count += u_cnt

                # 인구 코호트 초기 분배 (결정론적 시드 기반 추정)
                total_pop = max(0.05, resolved["POP_TOTAL_M"])
                tfr = resolved["TFR"]
                youth_share = min(0.42, max(0.10, 0.08 + 0.08 * tfr))
                elder_share = min(0.34, max(0.04, 0.30 - 0.08 * tfr))
                work_share = max(0.45, 1.0 - youth_share - elder_share)

                pop_y = round(total_pop * youth_share, 4)
                pop_w = round(total_pop * work_share, 4)
                pop_e = round(total_pop * elder_share, 4)
                oadr = round(pop_e / max(0.01, pop_w), 4)
                pension_ratio = round(min(0.28, oadr * resolved["PENSION_REPLACEMENT"] * 0.75), 4)
                hc_ratio = round(min(0.22, 0.03 + 0.45 * (elder_share ** 1.5)), 4)

                # 정치 체제 및 7대 이익집단 초기 지지율
                regime = meta.get("regime_type", "DEMOCRACY")
                doctrine = meta.get("ai_doctrine") or rng.choice(DOCTRINES)
                interest_groups = {
                    "business": round(rng.uniform(45.0, 68.0), 1),
                    "labor": round(rng.uniform(40.0, 65.0), 1),
                    "farmers": round(rng.uniform(42.0, 66.0), 1),
                    "youth": round(rng.uniform(35.0, 62.0), 1),
                    "elderly": round(rng.uniform(48.0, 72.0), 1),
                    "bureaucrats": round(rng.uniform(45.0, 70.0), 1),
                    "military": round(rng.uniform(50.0, 75.0), 1),
                }
                currency_code = meta.get("currency_code", "USD")

                # snap_country_baselines 적재 (불변)
                conn.execute(
                    text("""
                        INSERT INTO snap_country_baselines
                        (snapshot_id, country_id, macro_json, demographics_json,
                         politics_json, resources_json, defense_intel_json, provenance_json)
                        VALUES (:sid, :cid, :macro, :demo, :pol, :res, :def, :prov)
                    """),
                    {
                        "sid": snapshot_id, "cid": cid,
                        "macro": json.dumps({
                            "gdp_nominal": resolved["GDP_NOMINAL"],
                            "gdp_growth_rate": resolved["GDP_GROWTH"],
                            "inflation_rate": resolved["INFLATION_RATE"],
                            "debt_to_gdp": resolved["DEBT_TO_GDP"],
                            "policy_interest_rate": resolved["POLICY_RATE"],
                            "bond_yield_10y": resolved["BOND_YIELD_10Y"],
                            "currency_code": currency_code,
                        }, ensure_ascii=False),
                        "demo": json.dumps({
                            "pop_youth_m": pop_y, "pop_working_m": pop_w, "pop_elderly_m": pop_e,
                            "tfr": tfr, "life_expectancy": resolved["LIFE_EXPECTANCY"], "oadr": oadr,
                        }, ensure_ascii=False),
                        "pol": json.dumps({
                            "regime_type": regime,
                            "rule_of_law": resolved["RULE_OF_LAW"],
                            "corruption_index": resolved["CORRUPTION_INDEX"],
                            "interest_groups": interest_groups,
                        }, ensure_ascii=False),
                        "res": json.dumps({
                            "food_reserve_days": resolved["FOOD_RESERVE_DAYS"],
                            "energy_self_sufficiency": resolved["ENERGY_SELF_SUFFICIENCY"],
                            "power_grid_spare_gw": resolved["POWER_GRID_SPARE_GW"],
                            "water_stress_index": resolved["WATER_STRESS_INDEX"],
                        }, ensure_ascii=False),
                        "def": json.dumps({
                            "strategic_deterrence": resolved["STRATEGIC_DETERRENCE"],
                            "strategic_stability": resolved["STRATEGIC_STABILITY"],
                            "public_trust": resolved["PUBLIC_TRUST"],
                        }, ensure_ascii=False),
                        "prov": json.dumps(provenance, ensure_ascii=False),
                    },
                )

                # sim_countries 적재 (독립 가변 상태)
                conn.execute(
                    text("""
                        INSERT INTO sim_countries
                        (world_id, country_id, is_player_controlled, ai_doctrine,
                         gdp_nominal, gdp_growth_rate, potential_gdp_growth, inflation_rate,
                         unemployment_rate, policy_interest_rate, bond_yield_10y, sovereign_spread,
                         credit_rating, debt_to_gdp, fiscal_balance_ratio, nominal_tax_rate,
                         inheritance_tax_rate, shadow_economy_ratio, capital_openness,
                         capacity_utilization, cb_independence, fx_reserves_usd_bn, currency_code,
                         reserve_currency_share, food_reserve_days, energy_self_sufficiency,
                         power_grid_spare_gw, water_stress_index, automation_growth,
                         carbon_intensity, cbam_tariff_active, political_power, admin_capacity,
                         public_trust, strategic_deterrence, strategic_stability)
                        VALUES
                        (:wid, :cid, 0, :doc,
                         :gdp, :g_rate, :g_pot, :inf,
                         :unemp, :prate, :byield, 0.012,
                         'A', :debt, :fbal, :tax,
                         :itax, 0.12, :cap_open,
                         0.80, :cb_indep, :fx, :ccode,
                         :rshare, :food_d, :e_self,
                         :grid_gw, :water, 0.015,
                         :carbon, 0, 50.0, 50.0,
                         :ptrust, :det, :stab)
                    """),
                    {
                        "wid": world_id, "cid": cid, "doc": doctrine,
                        "gdp": resolved["GDP_NOMINAL"],
                        "g_rate": resolved["GDP_GROWTH"],
                        "g_pot": resolved["GDP_GROWTH"],
                        "inf": resolved["INFLATION_RATE"],
                        "unemp": resolved["UNEMPLOYMENT_RATE"],
                        "prate": resolved["POLICY_RATE"],
                        "byield": resolved["BOND_YIELD_10Y"],
                        "debt": resolved["DEBT_TO_GDP"],
                        "fbal": resolved["FISCAL_BALANCE_RATIO"],
                        "tax": resolved["NOMINAL_TAX_RATE"],
                        "itax": resolved["INHERITANCE_TAX_RATE"],
                        "cap_open": resolved["CAPITAL_OPENNESS"],
                        "cb_indep": resolved["CB_INDEPENDENCE"],
                        "fx": resolved["FX_RESERVES_USD_BN"],
                        "ccode": currency_code,
                        "rshare": resolved["RESERVE_CURRENCY_SHARE"],
                        "food_d": resolved["FOOD_RESERVE_DAYS"],
                        "e_self": resolved["ENERGY_SELF_SUFFICIENCY"],
                        "grid_gw": resolved["POWER_GRID_SPARE_GW"],
                        "water": resolved["WATER_STRESS_INDEX"],
                        "carbon": resolved["CARBON_INTENSITY"],
                        "ptrust": resolved["PUBLIC_TRUST"],
                        "det": resolved["STRATEGIC_DETERRENCE"],
                        "stab": resolved["STRATEGIC_STABILITY"],
                    },
                )

                # sim_demographics 적재
                conn.execute(
                    text("""
                        INSERT INTO sim_demographics
                        (world_id, country_id, pop_youth_m, pop_working_m, pop_elderly_m,
                         tfr, life_expectancy, oadr, retirement_age_delta, pension_replacement,
                         pension_gdp_ratio, healthcare_gdp_ratio, net_immigration_rate, brain_drain_tfp_delta)
                        VALUES (:wid, :cid, :py, :pw, :pe, :tfr, :le, :oadr, 0.0, :prep, :pen_r, :hc_r, :imm, 0.0)
                    """),
                    {
                        "wid": world_id, "cid": cid, "py": pop_y, "pw": pop_w, "pe": pop_e,
                        "tfr": tfr, "le": resolved["LIFE_EXPECTANCY"], "oadr": oadr,
                        "prep": resolved["PENSION_REPLACEMENT"], "pen_r": pension_ratio,
                        "hc_r": hc_ratio, "imm": resolved["NET_IMMIGRATION_RATE"],
                    },
                )

                # sim_politics 적재
                conn.execute(
                    text("""
                        INSERT INTO sim_politics
                        (world_id, country_id, regime_type, ruling_seat_share, coalition_seat_share,
                         rule_of_law, corruption_index, next_election_date, unrest_level, interest_groups_json)
                        VALUES (:wid, :cid, :reg, :rs, :cs, :rol, :corr, NULL, 12.0, :ig)
                    """),
                    {
                        "wid": world_id, "cid": cid, "reg": regime,
                        "rs": resolved["RULING_SEAT_SHARE"], "cs": resolved["COALITION_SEAT_SHARE"],
                        "rol": resolved["RULE_OF_LAW"], "corr": resolved["CORRUPTION_INDEX"],
                        "ig": json.dumps(interest_groups, ensure_ascii=False),
                    },
                )

                # 초기 시점 기준선(sim_metric_history) 기록 -> v_world_comparison용
                for mcode, val in [
                    ("GDP_NOMINAL", resolved["GDP_NOMINAL"]),
                    ("DEBT_TO_GDP", resolved["DEBT_TO_GDP"]),
                    ("INFLATION_RATE", resolved["INFLATION_RATE"]),
                    ("BOND_YIELD_10Y", resolved["BOND_YIELD_10Y"]),
                    ("OADR", oadr),
                ]:
                    conn.execute(
                        text("""
                            INSERT INTO sim_metric_history (world_id, entity_id, metric_code, game_date, sim_value)
                            VALUES (:wid, :cid, :mc, :gdate, :val)
                        """),
                        {"wid": world_id, "cid": cid, "mc": mcode, "gdate": cfg.start_date, "val": float(val)},
                    )

            # 6) 해상 관문(Chokepoints) 초기화
            chokepoints_baseline = []
            for cp in chokepoint_rows:
                cp_id = cp["entity_id"]
                chokepoints_baseline.append({"id": cp_id, "lat": cp["lat"], "lon": cp["lon"]})
                conn.execute(
                    text("""
                        INSERT INTO sim_maritime_chokepoints
                        (world_id, chokepoint_id, transit_volume_idx, freight_cost_mult,
                         insurance_premium_bps, delay_days, nav_stability)
                        VALUES (:wid, :cpid, 100.0, 1.0, 25.0, 0.0, 90.0)
                    """),
                    {"wid": world_id, "cpid": cp_id},
                )

            # 7) 공개 기업(PUBLIC_CORP) -> sim_corporations 초기화
            corps_baseline = []
            for corp in corp_rows:
                cmeta = json.loads(corp["metadata_json"] or "{}")
                c_obs = obs_map.get(corp["entity_id"], {})
                rev_q = self._obs_or_default(c_obs, "CORP_REV_QUARTER", 5.0)
                mcap = self._obs_or_default(c_obs, "CORP_MARKET_CAP", 40.0)
                corps_baseline.append({"id": corp["entity_id"], "hq": corp["parent_entity_id"], "mcap": mcap})

                conn.execute(
                    text("""
                        INSERT INTO sim_corporations
                        (corp_id, world_id, corp_name, industry, hq_country_id, lifecycle_stage,
                         is_public, quarterly_revenue, cash_balance, total_debt, market_cap,
                         backlog_value, hq_lat, hq_lon)
                        VALUES (:cid, :wid, :cname, :ind, :hq, 'PUBLIC_IPO',
                                1, :rev, :cash, :debt, :mcap, :blog, :lat, :lon)
                    """),
                    {
                        "cid": f"{world_id}_{corp['entity_id']}",
                        "wid": world_id,
                        "cname": corp["name_en"],
                        "ind": cmeta.get("industry", "DEFENSE"),
                        "hq": corp["parent_entity_id"],
                        "rev": rev_q,
                        "cash": round(mcap * 0.08, 3),
                        "debt": round(mcap * 0.22, 3),
                        "mcap": mcap,
                        "blog": round(rev_q * 6.0, 3),
                        "lat": corp["lat"],
                        "lon": corp["lon"],
                    },
                )

            # 8) 양국 관계 & 금융위기 전염 익스포저 행렬 생성 (country_a < country_b 제약 준수)
            pair_count = 0
            sorted_ids = sorted(country_ids)
            for i in range(len(sorted_ids)):
                for j in range(i + 1, len(sorted_ids)):
                    ca, cb = sorted_ids[i], sorted_ids[j]
                    tension = round(rng.uniform(8.0, 28.0), 1)
                    exposure = round(rng.uniform(0.02, 0.14), 4)
                    conn.execute(
                        text("""
                            INSERT INTO sim_bilateral_relations
                            (world_id, country_a, country_b, tension, escalation_stage,
                             hotline_integrity, intel_fog, backchannel_active, trade_finance_exposure)
                            VALUES (:wid, :ca, :cb, :ten, 0, 0.65, 0.38, 0, :exp)
                        """),
                        {"wid": world_id, "ca": ca, "cb": cb, "ten": tension, "exp": exposure},
                    )
                    pair_count += 1

            # 9) snap_global_baselines 불변 적재
            conn.execute(
                text("""
                    INSERT INTO snap_global_baselines
                    (snapshot_id, currencies_json, chokepoints_json, cables_sats_json,
                     corporations_json, relations_json)
                    VALUES (:sid, :cur, :cp, :cs, :corps, :rel)
                """),
                {
                    "sid": snapshot_id,
                    "cur": json.dumps(MAJOR_CURRENCIES_DEFAULT, ensure_ascii=False),
                    "cp": json.dumps(chokepoints_baseline, ensure_ascii=False),
                    "cs": json.dumps({"note": "Default submarine cables & LEO constellation"}, ensure_ascii=False),
                    "corps": json.dumps(corps_baseline, ensure_ascii=False),
                    "rel": json.dumps({"bilateral_pairs": pair_count}, ensure_ascii=False),
                },
            )

            # 10) 초기 연대기 기록
            conn.execute(
                text("""
                    INSERT INTO sim_chronicle_events
                    (chronicle_id, world_id, game_date, event_type, headline, actor_ids_json, impact_summary_json)
                    VALUES (:id, :wid, :gdate, 'SYSTEM', :hl, '[]', :imp)
                """),
                {
                    "id": new_id("chr"), "wid": world_id, "gdate": cfg.start_date,
                    "hl": f"[{cfg.world_type}] 세계 스냅샷({cfg.real_data_cutoff} 기준) 초기화 완료",
                    "imp": json.dumps({"seed": cfg.rng_seed, "unknown_metrics_preserved": unknown_count}),
                },
            )

        return WorldInitResult(
            snapshot_id=snapshot_id,
            world_id=world_id,
            world_type=cfg.world_type,
            start_date=cfg.start_date,
            real_data_cutoff=cfg.real_data_cutoff,
            rng_seed=cfg.rng_seed,
            countries_initialized=len(country_ids),
            chokepoints_initialized=len(chokepoint_rows),
            bilateral_pairs_initialized=pair_count,
            corporations_initialized=len(corp_rows),
            unknown_metrics_count=unknown_count,
            provenance_summary=prov_counts,
        )

    # -------------------------------------------------------------------------
    # 내부 헬퍼: 미래 정보 차단(cutoff) 관측값 로더
    # -------------------------------------------------------------------------
    def _load_cutoff_observations(
        self, conn: Connection, real_data_cutoff: str
    ) -> dict[str, dict[str, dict[str, Any]]]:
        """
        reference_date <= real_data_cutoff 조건으로 미래 관측값을 완전히 차단하고,
        (entity_id, metric_code)별로 가장 최신의 단일 레코드만 선택.
        """
        rows = conn.execute(
            text("""
                SELECT entity_id, metric_code, numeric_value, unit, currency,
                       reference_date, source_id, source_record_id, data_type
                FROM rw_observations
                WHERE reference_date <= :cutoff
                  AND substr(COALESCE(published_at,collected_at),1,10) <= :cutoff
                  AND data_type != 'SIMULATED'
                ORDER BY reference_date DESC, published_at DESC, obs_id DESC
            """),
            {"cutoff": real_data_cutoff},
        ).mappings().all()

        result: dict[str, dict[str, dict[str, Any]]] = {}
        for r in rows:
            eid = r["entity_id"]
            mc = r["metric_code"]
            if eid not in result:
                result[eid] = {}
            if mc not in result[eid]:
                result[eid][mc] = dict(r)
        return result

    def _resolve_country_metrics(
        self,
        c_obs: dict[str, dict[str, Any]],
        overrides: dict[str, float],
        prov_counts: dict[str, int],
    ) -> tuple[dict[str, float], dict[str, dict[str, Any]], int]:
        resolved: dict[str, float] = {}
        provenance: dict[str, dict[str, Any]] = {}
        unknown_cnt = 0

        for metric_code, default_val in MODEL_DEFAULTS.items():
            # 1) CUSTOM_SANDBOX / ALTERNATE 명시적 오버라이드 우선
            if metric_code in overrides:
                resolved[metric_code] = float(overrides[metric_code])
                provenance[metric_code] = {
                    "data_type": "SIMULATED",
                    "source_id": "USER_CUSTOM_OVERRIDE",
                    "reference_date": None,
                    "raw_value": overrides[metric_code],
                }
                prov_counts["SIMULATED"] += 1
                continue

            # 2) rw_observations 관측값 확인
            obs = c_obs.get(metric_code)
            if obs and obs["data_type"] in ("OBSERVED", "ESTIMATED", "FORECAST", "SIMULATED") and obs["numeric_value"] is not None:
                resolved[metric_code] = float(obs["numeric_value"])
                provenance[metric_code] = {
                    "data_type": obs["data_type"],
                    "source_id": obs["source_id"],
                    "source_record_id": obs["source_record_id"],
                    "reference_date": obs["reference_date"],
                    "raw_value": obs["numeric_value"],
                    "unit": obs["unit"],
                    "currency": obs["currency"],
                }
                prov_counts[obs["data_type"]] += 1
            else:
                # 3) 관측값이 없거나 UNKNOWN인 경우: 현실 데이터라고 속이지 않고
                #    스냅샷 출처에 UNKNOWN으로 명시, 시뮬레이션 계산엔 모델 기본 추정치 사용
                resolved[metric_code] = default_val
                provenance[metric_code] = {
                    "data_type": "UNKNOWN",
                    "source_id": "MODEL_FALLBACK",
                    "reference_date": None,
                    "raw_value": None,
                    "simulation_fallback_used": default_val,
                }
                prov_counts["UNKNOWN"] += 1
                unknown_cnt += 1

        return resolved, provenance, unknown_cnt

    def _obs_or_default(self, obs_dict: dict[str, dict[str, Any]], code: str, default: float) -> float:
        obs = obs_dict.get(code)
        if obs and obs["numeric_value"] is not None and obs["data_type"] != "UNKNOWN":
            return float(obs["numeric_value"])
        return default
