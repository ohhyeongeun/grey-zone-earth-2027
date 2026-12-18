from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import StaticPool

import tick_orchestrator
import world_onboarding_api
from tick_orchestrator import WorldTickOrchestrator, get_orchestrator
from tick_orchestrator import router as tick_router
from world_onboarding_api import (
    WorldOnboardingService,
    get_onboarding_service,
    onboarding_router,
)


# =============================================================================
# Fixtures use the same schema as the application.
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

    schema_path = Path(__file__).resolve().parents[1] / "schema.sql"
    ddl = schema_path.read_text(encoding="utf-8")
    raw_conn = engine.raw_connection()
    try:
        raw_conn.executescript(ddl)
        for file in ("schema_provinces.sql","schema_admin_hierarchy.sql"):
            raw_conn.executescript(schema_path.with_name(file).read_text("utf8"))
        raw_conn.commit()
    finally:
        raw_conn.close()

    _seed_real_world_data(engine)
    return engine


def _seed_real_world_data(engine: Engine) -> None:
    """테스트용 REAL_WORLD(rw_*) 공개 데이터 시드: 2021년·2026년 관측값 + UNKNOWN 포함."""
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

        # KOR: 2021년 과거 관측값 vs 2026년 최신 관측값 + UNKNOWN 지표 1건
        observations = [
            # 2021년 과거 데이터 (2022 역사 모드용)
            ("obs_kor_gdp_21", "KOR", "GDP_NOMINAL", 1810.0, "USD_BN", "USD", "2021-12-31", "WORLDBANK", "OBSERVED"),
            ("obs_usa_gdp_21", "USA", "GDP_NOMINAL", 23315.0, "USD_BN", "USD", "2021-12-31", "WORLDBANK", "OBSERVED"),
            # 2026년 최신 데이터 (2022 역사 모드에서는 미래 정보로 반드시 차단되어야 함)
            ("obs_kor_gdp_26", "KOR", "GDP_NOMINAL", 1950.0, "USD_BN", "USD", "2026-12-31", "ECOS", "OBSERVED"),
            ("obs_kor_pop_26", "KOR", "POP_TOTAL_M", 51.4, "MILLION", None, "2026-12-31", "ECOS", "OBSERVED"),
            ("obs_kor_tfr_26", "KOR", "TFR", 0.75, "BIRTHS", None, "2026-12-31", "ECOS", "OBSERVED"),
            ("obs_kor_life_26", "KOR", "LIFE_EXPECTANCY", 83.6, "YEARS", None, "2026-12-31", "ECOS", "OBSERVED"),
            ("obs_kor_itax_26", "KOR", "INHERITANCE_TAX_RATE", 0.50, "RATIO", None, "2026-12-31", "ECOS", "OBSERVED"),
            ("obs_kor_energy_26", "KOR", "ENERGY_SELF_SUFFICIENCY", 0.18, "RATIO", None, "2026-12-31", "ECOS", "OBSERVED"),
            ("obs_kor_grid_26", "KOR", "POWER_GRID_SPARE_GW", 14.0, "GW", None, "2026-12-31", "ECOS", "ESTIMATED"),
            ("obs_kor_debt_26", "KOR", "DEBT_TO_GDP", 0.54, "RATIO", None, "2026-12-31", "IMF_WEO", "OBSERVED"),
            ("obs_kor_rol_26", "KOR", "RULE_OF_LAW", 0.82, "INDEX", None, "2026-12-31", "WORLDBANK", "OBSERVED"),
            # 의도적 UNKNOWN 지표 (NULL 유지, 0으로 대체 금지)
            ("obs_kor_unk_26", "KOR", "WATER_STRESS_INDEX", None, "INDEX", None, "2026-12-31", "WORLDBANK", "UNKNOWN"),
            # USA 2026년 최신 데이터
            ("obs_usa_gdp_26", "USA", "GDP_NOMINAL", 30100.0, "USD_BN", "USD", "2026-12-31", "IMF_WEO", "OBSERVED"),
            ("obs_usa_pop_26", "USA", "POP_TOTAL_M", 341.0, "MILLION", None, "2026-12-31", "WORLDBANK", "OBSERVED"),
            ("obs_usa_tfr_26", "USA", "TFR", 1.62, "BIRTHS", None, "2026-12-31", "WORLDBANK", "OBSERVED"),
            ("obs_usa_debt_26", "USA", "DEBT_TO_GDP", 1.24, "RATIO", None, "2026-12-31", "IMF_WEO", "OBSERVED"),
            ("obs_usa_res_26", "USA", "RESERVE_CURRENCY_SHARE", 0.58, "RATIO", None, "2026-12-31", "IMF_WEO", "OBSERVED"),
            ("obs_usa_rol_26", "USA", "RULE_OF_LAW", 0.85, "INDEX", None, "2026-12-31", "WORLDBANK", "OBSERVED"),
            # 공개 기업 공시 시드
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
    """두 라우터를 단일 FastAPI 앱으로 통합하고 모든 DB 의존성을 인메모리 SQLite로 바인딩."""
    monkeypatch.setattr(tick_orchestrator, "db_engine", db_engine)
    monkeypatch.setattr(world_onboarding_api, "_engine", db_engine)

    app = FastAPI(title="GREY ZONE E2E Test App")
    app.include_router(onboarding_router)
    app.include_router(tick_router)

    app.dependency_overrides[get_onboarding_service] = lambda: WorldOnboardingService(db_engine)
    app.dependency_overrides[get_orchestrator] = lambda: WorldTickOrchestrator(db_engine)
    return TestClient(app)


# =============================================================================
# 3. E2E 테스트 케이스 (Test 01 ~ Test 08)
# =============================================================================

def test_01_temporal_cutoff_and_unknown_guard(client: TestClient, db_engine: Engine) -> None:
    """1) 역사 모드 미래 정보 차단, 2) cutoff > start_date 422 거부, 3) UNKNOWN 0 대체 차단."""
    # (A) UNKNOWN에 0이나 숫자를 넣으려 하면 DB CHECK 제약이 즉시 차단해야 함
    with pytest.raises(SQLAlchemyError), db_engine.begin() as conn:

        conn.execute(text("""
            INSERT INTO rw_observations
            (obs_id, entity_id, metric_code, numeric_value, unit, reference_date, collected_at, source_id, verification_status, data_type)
            VALUES ('obs_bad_unk', 'KOR', 'FAKE_METRIC', 0.0, 'PCT', '2026-12-31', '2026-12-31T00:00:00Z', 'ECOS', 'UNVERIFIED', 'UNKNOWN')
        """))

    # (B) HISTORICAL 모드에서 real_data_cutoff가 start_date보다 미래면 422 검증 오류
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

    # (C) 정상 2022 역사 모드 생성 -> 2026년 GDP(1950.0)가 아니라 2021년 GDP(1810.0)가 로드되어야 함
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

    # WATER_STRESS_INDEX 등 누락 지표는 provenance에 UNKNOWN으로 기록되어야 함
    with db_engine.connect() as conn:
        prov_raw = conn.execute(
            text("SELECT provenance_json FROM snap_country_baselines WHERE snapshot_id = :sid AND country_id = 'KOR'"),
            {"sid": brief["snapshot_id"]},
        ).scalar_one()
    prov = json.loads(prov_raw)
    assert prov["GDP_NOMINAL"]["data_type"] == "OBSERVED"
    assert prov["GDP_NOMINAL"]["reference_date"] == "2021-12-31"
    assert prov["WATER_STRESS_INDEX"]["data_type"] == "UNKNOWN"
    assert prov["WATER_STRESS_INDEX"]["raw_value"] is None


def test_02_snapshot_immutability_and_3layer_comparison(client: TestClient, db_engine: Engine) -> None:
    """INITIAL_SNAPSHOT 수정 불가 트리거 + 생성 후 rw_* 갱신 시 게임 세계 비오염 + 3시계열 비교."""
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

    # (A) snap_worlds / snap_country_baselines 수정 시도는 트리거가 원천 차단
    with pytest.raises(SQLAlchemyError, match="immutable"), db_engine.begin() as conn:

        conn.execute(
            text("UPDATE snap_worlds SET rng_seed = 999 WHERE snapshot_id = :sid"),
            {"sid": snapshot_id},
        )
    with pytest.raises(SQLAlchemyError, match="immutable"), db_engine.begin() as conn:

        conn.execute(
            text("UPDATE snap_country_baselines SET macro_json = '{}' WHERE snapshot_id = :sid AND country_id = 'KOR'"),
            {"sid": snapshot_id},
        )

    # (B) 1분기 진행 후, 현실 세계(rw_observations)에 2027-04-01 실제 GDP(2100.0)가 새로 발표되었다고 가정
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

    # (C) 게임 세계 GDP는 현실 신규 통계(2100.0)에 덮어쓰이지 않고, v_world_comparison에 3시계열이 독립 표시됨
    sim_gdp_after_rw = db_engine.connect().execute(
        text("SELECT gdp_nominal FROM sim_countries WHERE world_id = :wid AND country_id = 'KOR'"),
        {"wid": world_id},
    ).scalar_one()
    assert sim_gdp_after_rw == sim_gdp_before_rw
    assert sim_gdp_after_rw != 2100.0

    comp = client.get(f"/api/worlds/{world_id}/comparison", params={"entity_id": "KOR", "metric_code": "GDP_NOMINAL"})
    assert comp.status_code == 200
    series = comp.json()["series"]
    assert len(series) == 2
    q1_point = series[-1]
    assert q1_point["initial_real_value"] == 1950.0
    assert q1_point["latest_real_observed_value"] == 2100.0
    assert q1_point["sim_value"] == pytest.approx(sim_gdp_before_rw, rel=1e-4)


def test_03_deterministic_seed_reproducibility(client: TestClient, db_engine: Engine) -> None:
    """동일한 rng_seed와 초기 데이터로 두 세계를 4분기 진행하면 완벽히 동일한 결과가 재현됨."""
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
        r1 = conn.execute(text("SELECT tension, escalation_stage FROM sim_bilateral_relations WHERE world_id = :w"), {"w": w1}).all()
        r2 = conn.execute(text("SELECT tension, escalation_stage FROM sim_bilateral_relations WHERE world_id = :w"), {"w": w2}).all()
        rng1 = conn.execute(text("SELECT rng_state_json FROM sim_worlds WHERE world_id = :w"), {"w": w1}).scalar_one()
        rng2 = conn.execute(text("SELECT rng_state_json FROM sim_worlds WHERE world_id = :w"), {"w": w2}).scalar_one()

    assert tuple(c1) == tuple(c2)
    assert r1 == r2
    assert rng1 == rng2


def test_04_role_onboarding_briefing_and_goal_registration(client: TestClient, db_engine: Engine) -> None:
    """기업+가문 동시 온보딩 브리핑(저출산·상속세 과제 진단) + 장기 목표 검증 및 마일스톤 트래커 등록."""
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

    # 역할별 브리핑 블록 및 자동 구조적 과제 진단 확인
    assert brief["individual_briefing"]["full_name"] == "오현우"
    assert brief["corporation_briefing"]["corp_name"] == "Myungryun AI"
    assert brief["dynasty_briefing"]["dynasty_name"] == "명륜 가문"
    assert len(brief["dynasty_briefing"]["heirs"]) == 1
    assert any("저출산" in ch for ch in brief["key_challenges"])
    assert any("상속세" in ch for ch in brief["key_challenges"])
    # 기업 목표 4종 + 가문 목표 3종 = 7종 제시
    assert len(brief["selectable_goals"]) == 7

    wid, pid = brief["world_id"], brief["player_id"]

    # 무효 목표 코드 제출 시 400 차단
    bad_goal = client.post(f"/api/worlds/{wid}/players/{pid}/goals", json={"goal_codes": ["NAT_CREDIT_AAA"]})
    assert bad_goal.status_code == 400

    # 유효 3개 목표 등록 -> sim_progression 마일스톤 트래커 반영 확인
    ok_goal = client.post(f"/api/worlds/{wid}/players/{pid}/goals", json={
        "goal_codes": ["CORP_GEN2_FOUNDATION_AI", "CORP_VERTICAL_EMPIRE", "DYN_HOLDING_SHIELD"]
    })
    assert ok_goal.status_code == 200
    gdata = ok_goal.json()
    assert gdata["ready_to_start"] is True
    assert len(gdata["active_milestones_tracker"]) == 3

    with db_engine.connect() as conn:
        ms_json = conn.execute(
            text("SELECT active_milestones_json FROM sim_progression WHERE world_id = :wid AND subject_type = 'CORPORATION'"),
            {"wid": wid},
        ).scalar_one()
    assert len(json.loads(ms_json)) == 3


def test_05_four_quarter_tick_and_ai_aging_feedback(client: TestClient, db_engine: Engine) -> None:
    """Gen-2 파운데이션 모델 배포 -> 국가 automation_growth 증가(고령화 방어) vs 노동계 지지율 하락·사회 불안 역연동."""
    base_payload: dict[str, Any] = {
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

    # AI 월드에 학습 95% 완료 직전의 Gen-2 파운데이션 모델 배치 (Q1 완공 -> Q2~Q4 상용 배포)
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

    # 두 월드 모두 4분기(1년) 연속 진행
    res_ai = client.post(f"/api/worlds/{wid_ai}/tick/quarter", json={"quarters": 4})
    res_ctrl = client.post(f"/api/worlds/{wid_ctrl}/tick/quarter", json={"quarters": 4})
    assert res_ai.status_code == 200 and res_ctrl.status_code == 200
    assert res_ai.json()[-1]["annual_tick_executed"] is True
    assert res_ai.json()[-1]["current_date"] == "2028-01-01"

    with db_engine.connect() as conn:
        fm = conn.execute(text("SELECT status, global_adoption_pct, macro_automation_boost FROM sim_foundation_models WHERE model_id = 'fm_gen2_kor'")).mappings().one()
        kor_ai = conn.execute(text("SELECT automation_growth, potential_gdp_growth FROM sim_countries WHERE world_id = :w AND country_id = 'KOR'"), {"w": wid_ai}).mappings().one()
        kor_ctrl = conn.execute(text("SELECT automation_growth, potential_gdp_growth FROM sim_countries WHERE world_id = :w AND country_id = 'KOR'"), {"w": wid_ctrl}).mappings().one()
        pol_ai = conn.execute(text("SELECT unrest_level, interest_groups_json FROM sim_politics WHERE world_id = :w AND country_id = 'KOR'"), {"w": wid_ai}).mappings().one()
        pol_ctrl = conn.execute(text("SELECT unrest_level, interest_groups_json FROM sim_politics WHERE world_id = :w AND country_id = 'KOR'"), {"w": wid_ctrl}).mappings().one()
        nsr = conn.execute(text("SELECT arctic_nsr_months FROM sim_worlds WHERE world_id = :w"), {"w": wid_ai}).scalar_one()

    # 1) 파운데이션 모델 배포 완료 및 보급률 상승
    assert fm["status"] == "DEPLOYED"
    assert fm["global_adoption_pct"] > 20.0
    assert fm["macro_automation_boost"] > 0.0
    # 2) AI 자동화 가속 -> 고령화에도 불구하고 대조군보다 잠재성장률이 유의미하게 높음
    assert kor_ai["automation_growth"] > kor_ctrl["automation_growth"]
    assert kor_ai["potential_gdp_growth"] > kor_ctrl["potential_gdp_growth"]
    # 3) 반작용: 노동계 지지율 하락 & 사회 불안 상승
    assert pol_ai["unrest_level"] > pol_ctrl["unrest_level"]
    assert json.loads(pol_ai["interest_groups_json"])["labor"] < json.loads(pol_ctrl["interest_groups_json"])["labor"]
    # 4) 연간 틱 기후 연동: 북극항로 항행 개월 수 확대
    assert nsr > 3.5


def test_06_dynasty_succession_tax_and_control_transfer(client: TestClient, db_engine: Engine) -> None:
    """창업자 고령 은퇴 시 상속세·지주사 의결권 레버리지·후계자 제어권 연속 이양 및 형제의 난 딜레마 검증."""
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
    old_head_id = brief["individual_briefing"]["character_id"]
    dyn_id = brief["dynasty_briefing"]["dynasty_id"]
    heir_id = brief["dynasty_briefing"]["heirs"][0]["character_id"]
    corp_id = brief["corporation_briefing"]["corp_id"]

    # 2028년 기준 78세(1950년생) 도달하도록 4분기(연간 틱) 실행 + 경쟁 형제 추가(높은 rivalry로 형제의 난 유도)
    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO sim_characters
            (character_id, world_id, nationality_id, residence_country_id, full_name,
             birth_year, health, is_alive, career_title, skills_json)
            VALUES ('chr_rival_sib', :wid, 'KOR', 'KOR', '차남', 2001, 100.0, 1, '부사장', '{"mgmt": 55}')
        """), {"wid": wid})
        conn.execute(text("""
            INSERT INTO sim_dynasty_members (dynasty_id, character_id, relation_type, is_designated_heir, loyalty, rivalry_score)
            VALUES (:did, 'chr_rival_sib', 'SIBLING', 0, 25.0, 95.0)
        """), {"did": dyn_id})

    tick_res = client.post(f"/api/worlds/{wid}/tick/quarter", json={"quarters": 4})
    assert tick_res.status_code == 200
    last_q = tick_res.json()[-1]
    assert dyn_id in last_q["successions_executed"]

    with db_engine.connect() as conn:
        dyn = conn.execute(text("SELECT head_character_id, family_office_aum FROM sim_dynasties WHERE dynasty_id = :d"), {"d": dyn_id}).mappings().one()
        old_alive = conn.execute(text("SELECT is_alive FROM sim_characters WHERE character_id = :c"), {"c": old_head_id}).scalar_one()
        ctrl_id = conn.execute(text("SELECT controlled_id FROM sim_players WHERE player_id = :p"), {"p": pid}).scalar_one()
        hold = conn.execute(
            text("SELECT equity_pct, voting_pct FROM sim_equity_holdings WHERE world_id = :w AND holder_id = :d AND target_corp_id = :c"),
            {"w": wid, "d": dyn_id, "c": corp_id},
        ).mappings().one()
        chr_cnt = conn.execute(
            text("SELECT COUNT(*) FROM sim_chronicle_events WHERE world_id = :w AND event_type = 'SUCCESSION'"),
            {"w": wid},
        ).scalar_one()

    # 1) 후계자 승계 및 개인 플레이어 제어권 연속 이양 확인
    assert dyn["head_character_id"] == heir_id
    assert old_alive == 0
    assert ctrl_id == heir_id
    # 2) 한국 50% 상속세 적용으로 유동 AUM 감소 + 지분 일부 매각, 단 HOLDING_CO 레버리지(1.45x)로 의결권 방어
    assert dyn["family_office_aum"] < 0.5
    assert hold["equity_pct"] < 80.0
    assert hold["voting_pct"] > hold["equity_pct"]
    assert chr_cnt == 1


def test_07_nato_intel_fusion_dedup_and_red_team_alert(client: TestClient, db_engine: Engine) -> None:
    """NATO A~F/1~6 교차 검증: 동일 원천 순환보도 차단, Multi-INT 승격, 상충 시 레드팀 경보."""
    wid = client.post("/api/worlds/initialize", json={
        "world_name": "Intel Fusion World",
        "account_handle": "jcso_dir",
        "role_type": "NATION",
        "country_id": "KOR",
    }).json()["world_id"]

    with db_engine.begin() as conn:
        # Case 1: 동일 원천(hash_dup) 3건 재인용 + 독립 SIGINT 1건 + 독립 IMINT 1건
        reports_c1 = [
            ("r1", "case_cable", "hash_dup", "OSINT", "C", 2, 1),
            ("r2", "case_cable", "hash_dup", "OSINT", "D", 2, 1),
            ("r3", "case_cable", "hash_dup", "OSINT", "B", 2, 1),  # 동일 해시 중 최고 등급 B만 채택
            ("r4", "case_cable", "hash_sig", "SIGINT", "B", 2, 1),
            ("r5", "case_cable", "hash_imi", "IMINT", "A", 1, 1),
        ]
        # Case 2: 강력한 찬성(A1) vs 강력한 반박(A1) -> 레드팀 모순 경보
        reports_c2 = [
            ("r6", "case_conflict", "hash_pos", "SIGINT", "A", 1, 1),
            ("r7", "case_conflict", "hash_neg", "HUMINT", "A", 1, -1),
        ]
        for rid, cid, oh, mod, sg, ig, pol in reports_c1 + reports_c2:
            conn.execute(text("""
                INSERT INTO sim_intel_reports
                (report_id, world_id, case_id, origin_hash, modality, source_grade, info_grade, polarity, created_at_date, summary_text)
                VALUES (:rid, :wid, :cid, :oh, :mod, :sg, :ig, :pol, '2027-01-15', 'test intel')
            """), {"rid": rid, "wid": wid, "cid": cid, "oh": oh, "mod": mod, "sg": sg, "ig": ig, "pol": pol})

    f1 = client.post(f"/api/worlds/{wid}/intel/case_cable/fuse")
    assert f1.status_code == 200
    d1 = f1.json()
    assert d1["duplicates_filtered"] == 2
    assert d1["unique_origins_used"] == 3
    assert set(d1["modalities_corroborated"]) == {"IMINT", "OSINT", "SIGINT"}
    assert d1["fused_source_grade"] == "A"
    assert d1["fused_info_grade"] == 1
    assert d1["red_team_alert"] is False

    f2 = client.post(f"/api/worlds/{wid}/intel/case_conflict/fuse")
    assert f2.status_code == 200
    d2 = f2.json()
    assert d2["red_team_alert"] is True
    assert d2["fused_info_grade"] == 4


def test_08_policy_lag_activation_and_financial_contagion(client: TestClient, db_engine: Engine) -> None:
    """정책 시차(IN_LAG -> ACTIVE) 정시 발효 및 고부채 위기국의 교역국 국채금리 전염 검증."""
    wid = client.post("/api/worlds/initialize", json={
        "world_name": "Lag & Contagion",
        "account_handle": "macro_ops",
        "role_type": "NATION",
        "country_id": "KOR",
    }).json()["world_id"]

    with db_engine.begin() as conn:
        # 1) Q2(2027-07-01) 발효 예정 세율 인상 정책을 시차 대기열에 삽입
        conn.execute(text("""
            INSERT INTO sim_policy_lag_queue
            (queue_id, world_id, country_id, policy_code, proposed_at, enacted_at, effective_at, status, effects_json)
            VALUES ('q_tax_up', :wid, 'KOR', 'TAX_REFORM_2027', '2027-01-01', '2027-02-01', '2027-07-01', 'IN_LAG', '{"nominal_tax_delta": 0.05}')
        """), {"wid": wid})

        # 2) USA를 극단적 부채·정치불안 위기 상태로 설정하고 KOR-USA 금융 익스포저를 0.80으로 높임
        conn.execute(text("""
            UPDATE sim_countries
            SET debt_to_gdp = 2.60, fiscal_balance_ratio = -0.18, reserve_currency_share = 0.0
            WHERE world_id = :wid AND country_id = 'USA'
        """), {"wid": wid})
        conn.execute(text("""
            UPDATE sim_politics SET unrest_level = 95.0 WHERE world_id = :wid AND country_id = 'USA'
        """), {"wid": wid})
        conn.execute(text("""
            UPDATE sim_bilateral_relations
            SET trade_finance_exposure = 0.80
            WHERE world_id = :wid AND country_a = 'KOR' AND country_b = 'USA'
        """), {"wid": wid})

    # Q1 실행: 아직 2027-04-01이므로 정책은 IN_LAG 유지, 반면 USA 금융위기 전염은 즉시 KOR로 전파
    q1 = client.post(f"/api/worlds/{wid}/tick/quarter", json={"quarters": 1}).json()[0]
    assert "KOR" in q1["contagion_alerts"]
    assert q1["contagion_alerts"]["KOR"] > 0.005

    with db_engine.connect() as conn:
        st_q1 = conn.execute(text("SELECT status FROM sim_policy_lag_queue WHERE queue_id = 'q_tax_up'")).scalar_one()
    assert st_q1 == "IN_LAG"

    # Q2 실행(2027-07-01): 정책 시차 만료 -> ACTIVE 전환 및 세율 +0.05 반영
    client.post(f"/api/worlds/{wid}/tick/quarter", json={"quarters": 1})
    with db_engine.connect() as conn:
        st_q2 = conn.execute(text("SELECT status FROM sim_policy_lag_queue WHERE queue_id = 'q_tax_up'")).scalar_one()
        tax_kor = conn.execute(text("SELECT nominal_tax_rate FROM sim_countries WHERE world_id = :w AND country_id = 'KOR'"), {"w": wid}).scalar_one()
    assert st_q2 == "ACTIVE"
    assert tax_kor == pytest.approx(0.33, abs=1e-4)



def test_09_local_server_and_dilemma_catalog(tmp_path, monkeypatch):
    import main
    from dilemma_resolver import load_dilemma_catalog

    engine = create_engine("sqlite:///" + str(tmp_path / "game.db"))
    monkeypatch.setattr(tick_orchestrator, "db_engine", engine)
    monkeypatch.setattr(world_onboarding_api, "_engine", engine)
    try:
        with TestClient(main.app) as api:
            assert "GREY ZONE" in api.get("/").text
            assert len(load_dilemma_catalog()) == 20
            assert all(len(card["options"]) >= 2 for card in load_dilemma_catalog().values())
            with engine.connect() as c:
                assert c.scalar(text("SELECT count(*) FROM rw_entities")) == 220
                assert c.scalar(text("SELECT count(*) FROM rw_observations WHERE data_type IN ('OBSERVED','UNKNOWN')")) == 404
            world = api.post("/api/worlds/initialize", json={
                "world_name": "Korea demo", "account_handle": "test_player", "role_type": "NATION",
                "country_id": "KOR", "start_date": "2027-01-01", "real_data_cutoff": "2026-12-31",
            })
            assert world.status_code == 201, world.text
            result = world.json()
            assert result["nation_briefing"]["gdp_nominal_usd_bn"] == pytest.approx(1843.94956583)
            base = "/api/worlds/" + result["world_id"] + "/dilemmas/"
            player = result["player_id"]
            for code, card in load_dilemma_catalog().items():
                spawned = api.post(base + "spawn", json={"target_player_id": player, "event_code": code})
                assert spawned.status_code == 201, spawned.text
                resolved = api.post(base + spawned.json()["instance_id"] + "/resolve", json={
                    "player_id": player, "chosen_option_key": card["options"][0]["key"],
                })
                assert resolved.status_code == 200, resolved.text
                assert "public_trust" in resolved.json()["applied_changes"]["country"]
        with TestClient(main.app) as api:
            assert api.get("/").status_code == 200
    finally:
        engine.dispose()


def test_10_multiplayer_election(tmp_path,monkeypatch):
    import main
    from seed_world_entities import prepare_database
    engine=create_engine("sqlite:///"+str(tmp_path/"room.db"))
    monkeypatch.setattr(tick_orchestrator,"db_engine",engine)
    monkeypatch.setattr(world_onboarding_api,"_engine",engine)
    prepare_database(engine)
    with TestClient(main.app) as api:
        assert api.get("/health").json()["status"]=="ok"
        req={"world_name":"Twin City","country_id":"KOR","role_type":"INDIVIDUAL","account_handle":"mayor","is_multiplayer":True}
        host=api.post("/api/worlds/initialize",json=req).json()
        wid=host["world_id"]
        root="/api/worlds/"+wid
        guest=api.post(root+"/join",json={**req,"account_handle":"voter"}).json()
        cid=host["individual_briefing"]["character_id"]
        pid=guest["player_id"]
        assert pid!=host["player_id"]
        with engine.connect() as db:
            for table,n in [("sim_provinces",20),("sim_admin_units",224),("sim_maritime_chokepoints",10),("sim_corporations",8)]:
                assert db.scalar(text(f"SELECT COUNT(*) FROM {table}"))==n
            assert not db.execute(text("PRAGMA foreign_key_check")).all()
        path=root+"/admin/"
        assert api.post(path+"career/join",json={"character_id":cid,"adm3_unit_id":"KOR-30-230-540"}).json()["rank_level"]==1
        assert api.post(path+"career/"+cid+"/work").status_code==200
        eid=api.post(path+"elections/open?unit_id=KOR-30-230").json()["election_id"]
        election=path+"elections/"+eid
        assert api.post(election+"/candidates",json={"character_id":cid,"pledge":"공원 조성"}).status_code==200
        assert api.get(path+"elections").json()[0]["character_id"]==cid
        ballot={"voter_player_id":pid,"candidate_char_id":cid}
        assert api.post(election+"/vote",json=ballot).status_code==403
        with api.websocket_connect(f"/ws/worlds/{wid}?player_id={pid}") as ws:
            assert ws.receive_json()["type"]=="WORLD_SYNC"
            assert ws.receive_json()["type"]=="PRESENCE"
            assert api.post(election+"/vote",json=ballot).status_code==200
            assert api.post(election+"/vote",json=ballot).status_code==409
            assert api.post(election+"/finalize").json()["winner_char_id"]==cid
            assert ws.receive_json()["type"]=="ELECTION_RESULT"
            assert api.post(election+"/vote",json=ballot).status_code==409
        assert api.post(root+"/players/"+pid+"/progression/evaluate",json={"bonus_xp":999}).status_code==403
    engine.dispose()


def test_11_session_and_territory(tmp_path,monkeypatch):
    import main
    engine=create_engine("sqlite:///"+str(tmp_path/"province.db"))
    monkeypatch.setattr(tick_orchestrator,"db_engine",engine)
    monkeypatch.setattr(world_onboarding_api,"_engine",engine)
    with TestClient(main.app) as api:
        player=api.post("/api/worlds/initialize",json={"world_name":"Campaign","account_handle":"leader","role_type":"NATION","country_id":"JPN"}).json()
        wid=player["world_id"]
        path="/api/worlds/"+wid+"/provinces/KOR-30/"
        body={"attacker_country_id":"JPN","offensive_power":100}
        assert api.post(path+"occupy",json=body).status_code==403
        with engine.begin() as conn:
            conn.execute(text("UPDATE sim_bilateral_relations SET escalation_stage=4 WHERE country_a='JPN' AND country_b='KOR'"))
        for _ in range(10):
            res=api.post(path+"occupy",json=body)
            assert res.status_code==200,res.text
            if res.json()["captured_this_step"]:
                break
        assert res.json()["owner_country_id"]=="KOR"
        assert res.json()["controller_country_id"]=="JPN"
        assert api.post(path+"annex").json()["new_owner"]=="JPN"
        api.cookies.clear()
        assert api.get("/api/worlds/"+wid+"/players/"+player["player_id"]+"/briefing").status_code==403
    engine.dispose()
