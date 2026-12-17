-- Layer 1: REAL_WORLD (Natural Earth 10m Admin-1 / geoBoundaries 기반 시·도 마스터)
CREATE TABLE rw_provinces (
    province_id         TEXT PRIMARY KEY,          -- 예: 'KOR-11'(서울), 'KOR-41'(경기), 'USA-CA'(캘리포니아)
    country_id          TEXT NOT NULL REFERENCES rw_entities(entity_id),
    adm1_code           TEXT NOT NULL,             -- ISO 3166-2 코드 (예: 'KR-11', 'US-CA')
    name_en             TEXT NOT NULL,
    name_ko             TEXT NOT NULL,
    lat                 REAL NOT NULL,
    lon                 REAL NOT NULL,
    area_km2            REAL,
    base_pop_share      REAL NOT NULL DEFAULT 0.05, -- 국가 전체 인구 대비 비중
    base_gdp_share      REAL NOT NULL DEFAULT 0.05, -- 국가 전체 GDP 대비 비중
    strategic_tags_json TEXT NOT NULL DEFAULT '[]', -- ["CAPITAL", "SEMICONDUCTOR", "PORT", "ENERGY", "BREADBASKET"]
    neighbors_json      TEXT NOT NULL DEFAULT '[]'  -- 인접 프로빈스 ID 목록 (지상 진격 경로 판정용)
);

-- Layer 2: INITIAL_SNAPSHOT (불변 초기 시·도 상태)
CREATE TABLE snap_province_baselines (
    snapshot_id         TEXT NOT NULL REFERENCES snap_worlds(snapshot_id),
    province_id         TEXT NOT NULL REFERENCES rw_provinces(province_id),
    owner_country_id    TEXT NOT NULL REFERENCES rw_entities(entity_id),
    core_countries_json TEXT NOT NULL,             -- 초기 핵심 영토 보유국 목록
    initial_infra_level REAL NOT NULL DEFAULT 80.0,
    PRIMARY KEY (snapshot_id, province_id)
);

CREATE TRIGGER trg_snap_province_immutable_upd
BEFORE UPDATE ON snap_province_baselines
BEGIN SELECT RAISE(ABORT, 'INITIAL_SNAPSHOT province baseline is immutable'); END;

-- Layer 3: SIMULATION_WORLD (전쟁·점령·탈취·인프라 피해가 실시간 반영되는 가변 상태)
CREATE TABLE sim_provinces (
    world_id              TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    province_id           TEXT NOT NULL REFERENCES rw_provinces(province_id),
    owner_country_id      TEXT NOT NULL REFERENCES rw_entities(entity_id), -- 법적 소유국 (De Jure)
    controller_country_id TEXT NOT NULL REFERENCES rw_entities(entity_id), -- 실제 통제국 (De Facto)
    core_countries_json   TEXT NOT NULL DEFAULT '[]',
    occupation_status     TEXT NOT NULL DEFAULT 'PEACE' CHECK (occupation_status IN (
                              'PEACE', 'CONTESTED', 'OCCUPIED', 'ANNEXED'
                          )),
    -- 점령전 진행도 (0: 소유국 완전 통제 ~ 100: 공격국 완전 점령)
    capture_progress      REAL NOT NULL DEFAULT 0.0 CHECK (capture_progress BETWEEN 0 AND 100),
    attacker_country_id   TEXT REFERENCES rw_entities(entity_id),
    -- 점령지 통치 변수
    resistance_level      REAL NOT NULL DEFAULT 0.0 CHECK (resistance_level BETWEEN 0 AND 100),
    compliance_level      REAL NOT NULL DEFAULT 100.0 CHECK (compliance_level BETWEEN 0 AND 100),
    -- 지역 인프라 및 자원 상태
    infra_integrity       REAL NOT NULL DEFAULT 100.0 CHECK (infra_integrity BETWEEN 0 AND 100),
    power_grid_gw         REAL NOT NULL DEFAULT 1.0,
    fortification_level   REAL NOT NULL DEFAULT 10.0 CHECK (fortification_level BETWEEN 0 AND 100),
    PRIMARY KEY (world_id, province_id)
);

CREATE INDEX idx_sim_prov_controller ON sim_provinces (world_id, controller_country_id);
CREATE INDEX idx_sim_prov_owner ON sim_provinces (world_id, owner_country_id);
