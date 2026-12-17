from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import StaticPool

import tick_orchestrator
import world_onboarding_api
from tick_orchestrator import WorldTickOrchestrator, get_orchestrator, router as tick_router
from world_onboarding_api import (
    WorldOnboardingService,
    get_onboarding_service,
    onboarding_router,
)


@pytest.fixture()
def db_engine() -> Engine:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fk(dbapi_conn: sqlite3.Connection, _: Any) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys = ON;")
        cursor.close()

    root_dir = Path(__file__).resolve().parent.parent
    ddl_files = ["schema.sql", "schema_provinces.sql", "schema_admin_hierarchy.sql"]
    raw_conn = engine.raw_connection()
    try:
        for fname in ddl_files:
            fpath = root_dir / fname
            if fpath.exists():
                raw_conn.executescript(fpath.read_text(encoding="utf-8"))
        raw_conn.commit()
    finally:
        raw_conn.close()

    _seed_real_world_data(engine)
    return engine


def _seed_real_world_data(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO rw_data_sources (source_id, name, license_type, update_cadence) VALUES
            ('WORLDBANK', 'World Bank WDI', 'CC-BY-4.0', 'ANNUAL'),
            ('ECOS', 'Bank of Korea ECOS', 'OPEN_API', 'QUARTERLY'),
            ('IMF_WEO', 'IMF World Economic Outlook', 'PUBLIC_DOMAIN', 'QUARTERLY');
        """))

        conn.execute(text("""
            INSERT INTO rw_entities (entity_id, entity_type, legal_status, name_en, name_ko, parent_entity_id, continent, lat, lon, metadata_json) VALUES
            ('KOR', 'UN_MEMBER', 'SOVEREIGN', 'South Korea', '대한민국', NULL, 'ASIA', 37.56, 126.97, '{"currency_code":"KRW","regime_type":"DEMOCRACY","ai_doctrine":"LIBERAL_INSTITUTIONALIST"}'),
            ('USA', 'UN_MEMBER', 'SOVEREIGN', 'United States', '미국', NULL, 'NORTH_AMERICA', 38.90, -77.03, '{"currency_code":"USD","regime_type":"DEMOCRACY","ai_doctrine":"REALIST"}'),
            ('CHOK_HORMUZ', 'CHOKEPOINT', 'MARITIME_STRAIT', 'Strait of Hormuz', '호르무즈 해협', NULL, 'ASIA', 26.56, 56.25, '{}'),
            ('CORP_HANWHA', 'PUBLIC_CORP', 'LISTED', 'Hanwha Aerospace', '한화에어로스페이스', 'KOR', 'ASIA', 37.56, 126.97, '{"industry":"DEFENSE"}');
        """))

        observations = [
            ("obs_kor_gdp_21", "KOR", "GDP_NOMINAL", 1810.0, "USD_BN", "USD", "2021-12-31", "WORLDBANK", "OBSERVED"),
            ("obs_usa_gdp_21", "USA", "GDP_NOMINAL", 23315.0, "USD_BN", "USD", "2021-12-31", "WORLDBANK", "OBSERVED"),
            ("obs_kor_gdp_26", "KOR", "GDP_NOMINAL", 1950.0, "USD_BN", "USD", "2026-12-31", "ECOS", "OBSERVED"),
            ("obs_kor_pop_26", "KOR", "POP_TOTAL_M", 51.4, "MILLION", None, "2026-12-31", "ECOS", "OBSERVED"),
            ("obs_kor_tfr_26", "KOR", "TFR", 0.75, "BIRTHS", None, "2026-12-31", "ECOS", "OBSERVED"),
            ("obs_kor_life_26", "KOR", "LIFE_EXPECTANCY", 83.6, "YEARS", None, "2026-12-31", "ECOS", "OBSERVED"),
            ("obs_kor_itax_26", "KOR", "INHERITANCE_TAX_RATE", 0.50, "RATIO", None, "2026-12-31", "ECOS", "OBSERVED"),
            ("obs_kor_energy_26", "KOR", "ENERGY_SELF_SUFFICIENCY", 0.18, "RATIO", None, "2026-12-31", "ECOS", "OBSERVED"),
            ("obs_kor_grid_26", "KOR", "POWER_GRID_SPARE_GW", 14.0, "GW", None, "2026-12-31", "ECOS", "ESTIMATED"),
            ("obs_kor_debt_26", "KOR", "DEBT_TO_GDP", 0.54, "RATIO", None, "2026-12-31", "IMF_WEO", "OBSERVED"),
            ("obs_kor_rol_26", "KOR", "RULE_OF_LAW", 0.82, "INDEX", None, "2026-12-31", "WORLDBANK", "OBSERVED"),
            ("obs_kor_unk_26", "KOR", "WATER_STRESS_INDEX", None, "INDEX", None, "2026-12-31", "WORLDBANK", "UNKNOWN"),
            ("obs_usa_gdp_26", "USA", "GDP_NOMINAL", 30100.0, "USD_BN", "USD", "2026-12-31", "IMF_WEO", "OBSERVED"),
            ("obs_usa_pop_26", "USA", "POP_TOTAL_M", 341.0, "MILLION", None, "2026-12-31", "WORLDBANK", "OBSERVED"),
            ("obs_usa_tfr_26", "USA", "TFR", 1.62, "BIRTHS", None, "2026-12-31", "WORLDBANK", "OBSERVED"),
            ("obs_usa_debt_26", "USA", "DEBT_TO_GDP", 1.24, "RATIO", None, "2026-12-31", "IMF_WEO", "OBSERVED"),
            ("obs_usa_res_26", "USA", "RESERVE_CURRENCY_SHARE", 0.58, "RATIO", None, "2026-12-31", "IMF_WEO", "OBSERVED"),
            ("obs_usa_rol_26", "USA", "RULE_OF_LAW", 0.85, "INDEX", None, "2026-12-31", "WORLDBANK", "OBSERVED"),
            ("obs_hanwha_rev", "CORP_HANWHA", "CORP_REV_QUARTER", 2.4, "USD_BN", "USD", "2026-09-30", "ECOS", "OBSERVED"),
            ("obs_hanwha_mc", "CORP_HANWHA", "CORP_MARKET_CAP", 22.0, "USD_BN", "USD", "2026-12-31", "ECOS", "OBSERVED"),
        ]
        for oid, eid, mc, val, unit, cur, rdate, sid, dtype in observations:
            conn.execute(
                text("""
                    INSERT INTO rw_observations
                    (obs_id, entity_id, metric_code, numeric_value, unit, currency,
                     reference_date, published_at, collected_at, source_id, verification_status, data_type)
                    VALUES (:oid, :eid, :mc, :val, :unit, :cur, :rdate, :rdate, '2026-12-31T00:00:00Z', :sid, 'VERIFIED', :dtype)
                """),
                {"oid": oid, "eid": eid, "mc": mc, "val": val, "unit": unit, "cur": cur, "rdate": rdate, "sid": sid, "dtype": dtype},
            )


@pytest.fixture()
def client(db_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(tick_orchestrator, "db_engine", db_engine)
    monkeypatch.setattr(world_onboarding_api, "_engine", db_engine)

    app = FastAPI(title="GREY ZONE E2E Test App")
    app.include_router(onboarding_router)
    app.include_router(tick_router)

    app.dependency_overrides[get_onboarding_service] = lambda: WorldOnboardingService(db_engine)
    app.dependency_overrides[get_orchestrator] = lambda: WorldTickOrchestrator(db_engine)
    return TestClient(app)


def test_01_temporal_cutoff_and_unknown_guard(client: TestClient, db_engine: Engine) -> None:
    with pytest.raises(SQLAlchemyError):
        with db_engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO rw_observations
                (obs_id, entity_id, metric_code, numeric_value, unit, reference_date, collected_at, source_id, verification_status, data_type)
                VALUES ('obs_bad_unk', 'KOR', 'FAKE_METRIC', 0.0, 'PCT', '2026-12-31', '2026-12-31T00:00:00Z', 'ECOS', 'UNVERIFIED', 'UNKNOWN')
            """))

    bad_resp = client.post("/api/worlds/initialize", json={
        "world_name": "Invalid Future Leak",
        "world_type": "HISTORICAL",
        "start_date": "2022-02-24",
        "real_data_cutoff": "2026-12-31",
        "account_handle": "tester",
        "role_type": "NATION",
        "country_id": "KOR",
    })
    assert bad_resp.status_code == 422

    resp = client.post("/api/worlds/initialize", json={
        "world_name": "Historical 2022",
        "world_type": "HISTORICAL",
        "start_date": "2022-02-24",
        "real_data_cutoff": "2022-02-23",
        "rng_seed": 20220224,
        "account_handle": "historian",
        "role_type": "NATION",
        "country_id": "KOR",
    })
    assert resp.status_code == 201
    brief = resp.json()
    assert brief["nation_briefing"]["gdp_nominal_usd_bn"] == 1810.0

    with db_engine.connect() as conn:
        prov_raw = conn.execute(
            text("SELECT provenance_json FROM snap_country_baselines WHERE snapshot_id = :sid AND country_id = 'KOR'"),
            {"sid": brief["snapshot_id"]},
        ).scalar_one()
    prov = json.loads(prov_raw)
    assert prov["GDP_NOMINAL"]["data_type"] == "OBSERVED"
    assert prov["WATER_STRESS_INDEX"]["data_type"] == "UNKNOWN"
    assert prov["WATER_STRESS_INDEX"]["raw_value"] is None


def test_02_snapshot_immutability_and_3layer_comparison(client: TestClient, db_engine: Engine) -> None:
    resp = client.post("/api/worlds/initialize", json={
        "world_name": "Three Layer Isolation",
        "world_type": "REAL_WORLD",
        "start_date": "2027-01-01",
        "real_data_cutoff": "2026-12-31",
        "rng_seed": 20270101,
        "account_handle": "iso_player",
        "role_type": "NATION",
        "country_id": "KOR",
    })
    assert resp.status_code == 201
    world_id = resp.json()["world_id"]
    snapshot_id = resp.json()["snapshot_id"]

    with pytest.raises(SQLAlchemyError, match="immutable"):
        with db_engine.begin() as conn:
            conn.execute(text("UPDATE snap_worlds SET rng_seed = 999 WHERE snapshot_id = :sid"), {"sid": snapshot_id})

    tick_resp = client.post(f"/api/worlds/{world_id}/tick/quarter", json={"quarters": 1})
    assert tick_resp.status_code == 200
    sim_gdp_before_rw = db_engine.connect().execute(
        text("SELECT gdp_nominal FROM sim_countries WHERE world_id = :wid AND country_id = 'KOR'"),
        {"wid": world_id},
    ).scalar_one()

    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO rw_observations
            (obs_id, entity_id, metric_code, numeric_value, unit, currency, reference_date, published_at, collected_at, source_id, verification_status, data_type)
            VALUES ('obs_kor_gdp_27q1', 'KOR', 'GDP_NOMINAL', 2100.0, 'USD_BN', 'USD', '2027-04-01', '2027-04-01', '2027-04-02T00:00:00Z', 'ECOS', 'VERIFIED', 'OBSERVED')
        """))

    sim_gdp_after_rw = db_engine.connect().execute(
        text("SELECT gdp_nominal FROM sim_countries WHERE world_id = :wid AND country_id = 'KOR'"),
        {"wid": world_id},
    ).scalar_one()
    assert sim_gdp_after_rw == sim_gdp_before_rw
    assert sim_gdp_after_rw != 2100.0

    comp = client.get(f"/api/worlds/{world_id}/comparison", params={"entity_id": "KOR", "metric_code": "GDP_NOMINAL"})
    assert comp.status_code == 200
    series = comp.json()["series"]
    assert series[-1]["initial_real_value"] == 1950.0
    assert series[-1]["latest_real_observed_value"] == 2100.0


def test_03_deterministic_seed_reproducibility(client: TestClient, db_engine: Engine) -> None:
    payload = {
        "world_name": "Determ Run",
        "world_type": "REAL_WORLD",
        "start_date": "2027-01-01",
        "real_data_cutoff": "2026-12-31",
        "rng_seed": 7772027,
        "account_handle": "det_user",
        "role_type": "NATION",
        "country_id": "KOR",
    }
    w1 = client.post("/api/worlds/initialize", json=payload).json()["world_id"]
    w2 = client.post("/api/worlds/initialize", json=payload).json()["world_id"]

    assert client.post(f"/api/worlds/{w1}/tick/quarter", json={"quarters": 4}).status_code == 200
    assert client.post(f"/api/worlds/{w2}/tick/quarter", json={"quarters": 4}).status_code == 200

    with db_engine.connect() as conn:
        c1 = conn.execute(text("SELECT gdp_nominal, debt_to_gdp, bond_yield_10y FROM sim_countries WHERE world_id = :w AND country_id = 'KOR'"), {"w": w1}).one()
        c2 = conn.execute(text("SELECT gdp_nominal, debt_to_gdp, bond_yield_10y FROM sim_countries WHERE world_id = :w AND country_id = 'KOR'"), {"w": w2}).one()
        rng1 = conn.execute(text("SELECT rng_state_json FROM sim_worlds WHERE world_id = :w"), {"w": w1}).scalar_one()
        rng2 = conn.execute(text("SELECT rng_state_json FROM sim_worlds WHERE world_id = :w"), {"w": w2}).scalar_one()

    assert tuple(c1) == tuple(c2)
    assert rng1 == rng2


def test_04_role_onboarding_briefing_and_goal_registration(client: TestClient, db_engine: Engine) -> None:
    resp = client.post("/api/worlds/initialize", json={
        "world_name": "Seoul AI Dynasty",
        "world_type": "REAL_WORLD",
        "start_date": "2027-01-01",
        "real_data_cutoff": "2026-12-31",
        "difficulty": "EXPERT",
        "rng_seed": 20270925,
        "account_handle": "founder_oh",
        "role_type": "CORPORATION",
        "country_id": "KOR",
        "character_setup": {"full_name": "오현우", "birth_year": 2000, "background": "ENTREPRENEUR", "education_major": "AI_ENG"},
        "corporation_setup": {"corp_name": "Myungryun AI", "industry": "AI_LAB", "initial_stage": "BOOTSTRAP", "initial_capital_bn": 0.12},
        "dynasty_setup": {"dynasty_name": "명륜 가문", "governance_vehicle": "HOLDING_CO", "initial_aum_bn": 0.25, "heir_name": "오서준", "heir_birth_year": 2025},
    })
    assert resp.status_code == 201
    brief = resp.json()
    assert len(brief["selectable_goals"]) == 7

    wid, pid = brief["world_id"], brief["player_id"]
    assert client.post(f"/api/worlds/{wid}/players/{pid}/goals", json={"goal_codes": ["NAT_CREDIT_AAA"]}).status_code == 400
    ok_goal = client.post(f"/api/worlds/{wid}/players/{pid}/goals", json={"goal_codes": ["CORP_GEN2_FOUNDATION_AI", "CORP_VERTICAL_EMPIRE", "DYN_HOLDING_SHIELD"]})
    assert ok_goal.status_code == 200
    assert len(ok_goal.json()["active_milestones_tracker"]) == 3


def test_05_four_quarter_tick_and_ai_aging_feedback(client: TestClient, db_engine: Engine) -> None:
    base_payload: Dict[str, Any] = {
        "world_name": "AI Feedback World",
        "world_type": "REAL_WORLD",
        "start_date": "2027-01-01",
        "real_data_cutoff": "2026-12-31",
        "rng_seed": 4444,
        "account_handle": "ai_founder",
        "role_type": "CORPORATION",
        "country_id": "KOR",
        "corporation_setup": {"corp_name": "Korea Frontier Lab", "industry": "AI_LAB", "initial_capital_bn": 2.0},
    }
    b_ai = client.post("/api/worlds/initialize", json=base_payload).json()
    b_ctrl = client.post("/api/worlds/initialize", json={**base_payload, "world_name": "Control No AI"}).json()

    wid_ai, corp_id = b_ai["world_id"], b_ai["corporation_briefing"]["corp_id"]
    wid_ctrl = b_ctrl["world_id"]

    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO sim_foundation_models
            (model_id, world_id, owner_corp_id, model_name, generation, status,
             compute_pflops, power_gw_required, power_gw_secured, data_quality_index,
             alignment_safety_score, research_talent_index, training_progress_pct,
             deployment_strategy, cyber_weight_security, global_adoption_pct, macro_automation_boost)
            VALUES
            ('fm_gen2_kor', :wid, :cid, 'K-Sovereign-2', 2, 'TRAINING',
             400.0, 1.0, 1.0, 88.0, 75.0, 85.0, 95.0,
             'OPEN_WEIGHT', 95.0, 0.0, 0.0)
        """), {"wid": wid_ai, "cid": corp_id})

    assert client.post(f"/api/worlds/{wid_ai}/tick/quarter", json={"quarters": 4}).status_code == 200
    assert client.post(f"/api/worlds/{wid_ctrl}/tick/quarter", json={"quarters": 4}).status_code == 200

    with db_engine.connect() as conn:
        fm = conn.execute(text("SELECT status, global_adoption_pct FROM sim_foundation_models WHERE model_id = 'fm_gen2_kor'")).mappings().one()
        kor_ai = conn.execute(text("SELECT automation_growth, potential_gdp_growth FROM sim_countries WHERE world_id = :w AND country_id = 'KOR'"), {"w": wid_ai}).mappings().one()
        kor_ctrl = conn.execute(text("SELECT automation_growth, potential_gdp_growth FROM sim_countries WHERE world_id = :w AND country_id = 'KOR'"), {"w": wid_ctrl}).mappings().one()

    assert fm["status"] == "DEPLOYED"
    assert kor_ai["automation_growth"] > kor_ctrl["automation_growth"]
    assert kor_ai["potential_gdp_growth"] > kor_ctrl["potential_gdp_growth"]


def test_06_dynasty_succession_tax_and_control_transfer(client: TestClient, db_engine: Engine) -> None:
    resp = client.post("/api/worlds/initialize", json={
        "world_name": "Dynasty Succession E2E",
        "world_type": "REAL_WORLD",
        "start_date": "2027-01-01",
        "real_data_cutoff": "2026-12-31",
        "rng_seed": 9001,
        "account_handle": "patriarch",
        "role_type": "INDIVIDUAL",
        "country_id": "KOR",
        "character_setup": {"full_name": "선대 회장", "birth_year": 1950, "background": "ENTREPRENEUR"},
        "corporation_setup": {"corp_name": "Daehan Strategic Holdings", "industry": "SEMICONDUCTOR", "initial_capital_bn": 5.0},
        "dynasty_setup": {"dynasty_name": "대한 가문", "governance_vehicle": "HOLDING_CO", "initial_aum_bn": 0.5, "heir_name": "적통 후계자", "heir_birth_year": 1998},
    })
    assert resp.status_code == 201
    brief = resp.json()
    wid, pid = brief["world_id"], brief["player_id"]
    dyn_id = brief["dynasty_briefing"]["dynasty_id"]
    heir_id = brief["dynasty_briefing"]["heirs"][0]["character_id"]

    tick_res = client.post(f"/api/worlds/{wid}/tick/quarter", json={"quarters": 4})
    assert tick_res.status_code == 200
    assert dyn_id in tick_res.json()[-1]["successions_executed"]

    with db_engine.connect() as conn:
        head_id = conn.execute(text("SELECT head_character_id FROM sim_dynasties WHERE dynasty_id = :d"), {"d": dyn_id}).scalar_one()
        ctrl_id = conn.execute(text("SELECT controlled_id FROM sim_players WHERE player_id = :p"), {"p": pid}).scalar_one()
    assert head_id == heir_id
    assert ctrl_id == heir_id


def test_07_nato_intel_fusion_dedup_and_red_team_alert(client: TestClient, db_engine: Engine) -> None:
    wid = client.post("/api/worlds/initialize", json={
        "world_name": "Intel Fusion World",
        "account_handle": "jcso_dir",
        "role_type": "NATION",
        "country_id": "KOR",
    }).json()["world_id"]

    with db_engine.begin() as conn:
        reports = [
            ("r1", "case_cable", "hash_dup", "OSINT", "C", 2, 1),
            ("r2", "case_cable", "hash_dup", "OSINT", "B", 2, 1),
            ("r3", "case_cable", "hash_sig", "SIGINT", "B", 2, 1),
            ("r4", "case_cable", "hash_imi", "IMINT", "A", 1, 1),
            ("r5", "case_conflict", "hash_pos", "SIGINT", "A", 1, 1),
            ("r6", "case_conflict", "hash_neg", "HUMINT", "A", 1, -1),
        ]
        for rid, cid, oh, mod, sg, ig, pol in reports:
            conn.execute(text("""
                INSERT INTO sim_intel_reports
                (report_id, world_id, case_id, origin_hash, modality, source_grade, info_grade, polarity, created_at_date, summary_text)
                VALUES (:rid, :wid, :cid, :oh, :mod, :sg, :ig, :pol, '2027-01-15', 'test intel')
            """), {"rid": rid, "wid": wid, "cid": cid, "oh": oh, "mod": mod, "sg": sg, "ig": ig, "pol": pol})

    d1 = client.post(f"/api/worlds/{wid}/intel/case_cable/fuse").json()
    assert d1["duplicates_filtered"] == 1
    assert d1["fused_source_grade"] == "A"
    assert d1["fused_info_grade"] == 1

    d2 = client.post(f"/api/worlds/{wid}/intel/case_conflict/fuse").json()
    assert d2["red_team_alert"] is True
    assert d2["fused_info_grade"] == 4


def test_08_policy_lag_activation_and_financial_contagion(client: TestClient, db_engine: Engine) -> None:
    wid = client.post("/api/worlds/initialize", json={
        "world_name": "Lag & Contagion",
        "account_handle": "macro_ops",
        "role_type": "NATION",
        "country_id": "KOR",
    }).json()["world_id"]

    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO sim_policy_lag_queue
            (queue_id, world_id, country_id, policy_code, proposed_at, enacted_at, effective_at, status, effects_json)
            VALUES ('q_tax_up', :wid, 'KOR', 'TAX_REFORM_2027', '2027-01-01', '2027-02-01', '2027-07-01', 'IN_LAG', '{"nominal_tax_delta": 0.05}')
        """), {"wid": wid})
        conn.execute(text("UPDATE sim_countries SET debt_to_gdp = 2.60, fiscal_balance_ratio = -0.18, reserve_currency_share = 0.0 WHERE world_id = :wid AND country_id = 'USA'"), {"wid": wid})
        conn.execute(text("UPDATE sim_politics SET unrest_level = 95.0 WHERE world_id = :wid AND country_id = 'USA'"), {"wid": wid})
        conn.execute(text("UPDATE sim_bilateral_relations SET trade_finance_exposure = 0.80 WHERE world_id = :wid AND country_a = 'KOR' AND country_b = 'USA'"), {"wid": wid})

    q1 = client.post(f"/api/worlds/{wid}/tick/quarter", json={"quarters": 1}).json()[0]
    assert "KOR" in q1["contagion_alerts"]

    client.post(f"/api/worlds/{wid}/tick/quarter", json={"quarters": 1})
    with db_engine.connect() as conn:
        st_q2 = conn.execute(text("SELECT status FROM sim_policy_lag_queue WHERE queue_id = 'q_tax_up'")).scalar_one()
        tax_kor = conn.execute(text("SELECT nominal_tax_rate FROM sim_countries WHERE world_id = :w AND country_id = 'KOR'"), {"w": wid}).scalar_one()
    assert st_q2 == "ACTIVE"
    assert tax_kor == pytest.approx(0.33, abs=1e-4)
