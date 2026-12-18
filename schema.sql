-- SQLite 실행 시 필수 (PostgreSQL에서는 무시 또는 제거)
PRAGMA foreign_keys = ON;

-- 1.1 공개 데이터 출처 레지스트리
CREATE TABLE rw_data_sources (
    source_id       TEXT PRIMARY KEY,              -- 예: 'WORLDBANK', 'IMF_COFER', 'SIPRI', 'ECOS'
    name            TEXT NOT NULL,
    provider_url    TEXT,
    license_type    TEXT NOT NULL,                 -- 예: 'CC-BY-4.0', 'PUBLIC_DOMAIN', 'OPEN_API'
    update_cadence  TEXT NOT NULL CHECK (update_cadence IN (
                        'REALTIME', 'DAILY', 'WEEKLY', 'MONTHLY', 'QUARTERLY', 'ANNUAL', 'STATIC'
                    )),
    last_synced_at  TEXT
);

-- 1.2 현실 지리·국가·영토·관문 마스터 (195개국 + 자치/분쟁지역 + 주요 도시)
CREATE TABLE rw_entities (
    entity_id       TEXT PRIMARY KEY,              -- ISO3 코드('KOR', 'USA') 또는 커스텀('TWN', 'CHOK_HORMUZ')
    entity_type     TEXT NOT NULL CHECK (entity_type IN (
                        'UN_MEMBER', 'UN_OBSERVER', 'AUTONOMOUS_TERRITORY',
                        'DISPUTED_REGION', 'CITY', 'CHOKEPOINT', 'PUBLIC_CORP'
                    )),
    legal_status    TEXT NOT NULL,                 -- 법적 지위 명시 (사실상 통제 vs 국제 인정 구분)
    name_en         TEXT NOT NULL,
    name_ko         TEXT NOT NULL,
    parent_entity_id TEXT REFERENCES rw_entities(entity_id),
    continent       TEXT,
    lat             REAL,
    lon             REAL,
    metadata_json   TEXT NOT NULL DEFAULT '{}'     -- 수도, 통화코드, 국기코드, 관문 속성 등
);

-- 1.3 현실 관측 지표 (10대 메타데이터 + UNKNOWN 0 대체 금지 제약)
CREATE TABLE rw_observations (
    obs_id              TEXT PRIMARY KEY,
    entity_id           TEXT NOT NULL REFERENCES rw_entities(entity_id),
    metric_code         TEXT NOT NULL,             -- 예: 'GDP_NOMINAL', 'TFR', 'DEBT_TO_GDP', 'OIL_PROD'
    numeric_value       REAL,                      -- UNKNOWN이면 반드시 NULL
    text_value          TEXT,
    unit                TEXT NOT NULL,             -- 예: 'USD_BN', 'PCT', 'MILLION_PEOPLE', 'GW'
    currency            TEXT,                      -- 예: 'USD', 'KRW', NULL
    reference_date      TEXT NOT NULL,             -- 통계 기준일 (예: '2026-12-31')
    published_at        TEXT,                      -- 기관 발표일
    collected_at        TEXT NOT NULL,             -- 수집 시각
    source_id           TEXT NOT NULL REFERENCES rw_data_sources(source_id),
    source_record_id    TEXT,                      -- 원본 자료 식별자
    verification_status TEXT NOT NULL CHECK (verification_status IN ('VERIFIED', 'PROVISIONAL', 'UNVERIFIED')),
    data_type           TEXT NOT NULL CHECK (data_type IN ('OBSERVED', 'ESTIMATED', 'FORECAST', 'SIMULATED', 'UNKNOWN')),
    CHECK (data_type <> 'UNKNOWN' OR (numeric_value IS NULL AND text_value IS NULL))
);

CREATE INDEX idx_rw_obs_lookup ON rw_observations (entity_id, metric_code, reference_date DESC);

-- 1.4 현실 공개 사건 피드 (LIVE OBSERVATION / 참고 뉴스 / 외생 충격 변환 원본)
CREATE TABLE rw_public_events (
    event_id        TEXT PRIMARY KEY,
    source_id       TEXT NOT NULL REFERENCES rw_data_sources(source_id),
    origin_hash     TEXT NOT NULL,                 -- 순환보도 중복 제거용 원본 해시
    category        TEXT NOT NULL,                 -- CONFLICT, DISASTER, CABLE_OUTAGE, SANCTION, MACRO 등
    title           TEXT NOT NULL,
    entity_id       TEXT REFERENCES rw_entities(entity_id),
    lat             REAL,
    lon             REAL,
    occurred_at     TEXT NOT NULL,
    collected_at    TEXT NOT NULL,
    severity        REAL CHECK (severity BETWEEN 0 AND 100),
    confidence      REAL CHECK (confidence BETWEEN 0 AND 1),
    payload_json    TEXT NOT NULL DEFAULT '{}'
);

-- 2.1 스냅샷 메타 레지스트리
CREATE TABLE snap_worlds (
    snapshot_id         TEXT PRIMARY KEY,
    world_type          TEXT NOT NULL CHECK (world_type IN (
                            'REAL_WORLD', 'HISTORICAL', 'ALTERNATE', 'CUSTOM_SANDBOX', 'LIVE_OBSERVATION'
                        )),
    start_date          TEXT NOT NULL,             -- 게임 시작 날짜 (예: '2027-01-01', '2008-09-15')
    real_data_cutoff    TEXT NOT NULL,             -- 미래 정보 차단 기준일
    dataset_version     TEXT NOT NULL,
    map_data_version    TEXT NOT NULL,
    rules_version       TEXT NOT NULL,             -- 예: 'v2.3.0'
    rng_seed            INTEGER NOT NULL,          -- 결정론적 시드
    created_at          TEXT NOT NULL
);

-- 2.2 국가별 불변 초기 상태 (Start vs. Now 비교 및 세계 복원 기준선)
CREATE TABLE snap_country_baselines (
    snapshot_id         TEXT NOT NULL REFERENCES snap_worlds(snapshot_id),
    country_id          TEXT NOT NULL REFERENCES rw_entities(entity_id),
    macro_json          TEXT NOT NULL,             -- GDP, 성장률, 물가, 부채, 외환보유액, 금리, 환율
    demographics_json   TEXT NOT NULL,             -- 유소년/생산가능/고령층, 출산율, 기대수명
    politics_json       TEXT NOT NULL,             -- 체제, 의석, 법치, 부패, 이익집단 초기 지지율
    resources_json      TEXT NOT NULL,             -- 식량·수자원·에너지 생산/소비/비축
    defense_intel_json  TEXT NOT NULL,             -- 국방예산, 억지력, 전략 안정성
    provenance_json     TEXT NOT NULL,             -- 각 초기 필드의 source_id, reference_date, data_type 기록
    PRIMARY KEY (snapshot_id, country_id)
);

-- 2.3 글로벌 인프라·통화·기업·외교 불변 초기 상태
CREATE TABLE snap_global_baselines (
    snapshot_id         TEXT PRIMARY KEY REFERENCES snap_worlds(snapshot_id),
    currencies_json     TEXT NOT NULL,             -- 9대+ 통화 비중, 환율, 통화권 구분
    chokepoints_json    TEXT NOT NULL,             -- 10대 해상 관문 (북극항로 포함)
    cables_sats_json    TEXT NOT NULL,             -- 해저 광케이블 & LEO 위성 초기 궤도
    corporations_json   TEXT NOT NULL,             -- 실제 방산·에너지·반도체·해운 기업 공시 초기값
    relations_json      TEXT NOT NULL              -- 조약, 제재, 국제기구 가입, 초기 분쟁 현황
);

-- [불변성 강제 트리거 — SQLite 문법 / PG에서는 BEFORE UPDATE OR DELETE FUNCTION으로 동일 적용]
CREATE TRIGGER trg_snap_worlds_immutable_upd
BEFORE UPDATE ON snap_worlds
BEGIN SELECT RAISE(ABORT, 'INITIAL_SNAPSHOT is immutable'); END;

CREATE TRIGGER trg_snap_country_immutable_upd
BEFORE UPDATE ON snap_country_baselines
BEGIN SELECT RAISE(ABORT, 'INITIAL_SNAPSHOT country baseline is immutable'); END;

CREATE TRIGGER trg_snap_global_immutable_upd
BEFORE UPDATE ON snap_global_baselines
BEGIN SELECT RAISE(ABORT, 'INITIAL_SNAPSHOT global baseline is immutable'); END;

CREATE TABLE sim_worlds (
    world_id            TEXT PRIMARY KEY,
    snapshot_id         TEXT NOT NULL REFERENCES snap_worlds(snapshot_id),
    world_name          TEXT NOT NULL,
    is_multiplayer      INTEGER NOT NULL DEFAULT 0 CHECK (is_multiplayer IN (0, 1)),
    difficulty          TEXT NOT NULL CHECK (difficulty IN ('INTRO', 'NORMAL', 'EXPERT', 'REALISM')),
    real_event_mode     TEXT NOT NULL CHECK (real_event_mode IN ('INDEPENDENT', 'REFERENCE_NEWS', 'EXOGENOUS_SHOCK')),
    current_date        TEXT NOT NULL,
    tick_count          INTEGER NOT NULL DEFAULT 0,
    global_order_type   TEXT NOT NULL DEFAULT 'MULTIPOLAR', -- UNIPOLAR, BIPOLAR, MULTIPOLAR, MULTI_RESERVE, FRAGMENTED 등
    arctic_nsr_months   REAL NOT NULL DEFAULT 3.5,          -- 북극항로 연간 항행 가능 개월 수 (기후 연동)
    rng_state_json      TEXT NOT NULL,                      -- 저장/불러오기 완전 재현용 RNG 내부 상태
    updated_at          TEXT NOT NULL
);

CREATE TABLE sim_players (
    player_id           TEXT PRIMARY KEY,
    world_id            TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    account_handle      TEXT NOT NULL,
    role_type           TEXT NOT NULL CHECK (role_type IN (
                            'NATION', 'INDIVIDUAL', 'CORPORATION', 'ORGANIZATION', 'INT_ORG'
                        )),
    controlled_id       TEXT NOT NULL,             -- country_id / character_id / corp_id / org_id
    selected_goals_json TEXT NOT NULL DEFAULT '[]',-- 시작 브리핑에서 선택한 장기 목표 3종
    tutorial_state_json TEXT NOT NULL DEFAULT '{}',-- 10장 튜토리얼 진행 및 보상 상태
    joined_at_tick      INTEGER NOT NULL DEFAULT 0 -- 멀티플레이 후발 참가자 동기화 기준
);

-- 3.2.1 국가 경제·재정·기후·AI 독트린 상태
CREATE TABLE sim_countries (
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    country_id              TEXT NOT NULL REFERENCES rw_entities(entity_id),
    is_player_controlled    INTEGER NOT NULL DEFAULT 0,
    ai_doctrine             TEXT NOT NULL DEFAULT 'REALIST' CHECK (ai_doctrine IN (
                                'REALIST', 'LIBERAL_INSTITUTIONALIST', 'MERCANTILIST', 'REVISIONIST', 'NON_ALIGNED'
                            )),
    -- 거시경제 & 래퍼/구축효과 변수
    gdp_nominal             REAL NOT NULL,
    gdp_growth_rate         REAL NOT NULL,
    potential_gdp_growth    REAL NOT NULL,
    inflation_rate          REAL NOT NULL,
    unemployment_rate       REAL NOT NULL,
    policy_interest_rate    REAL NOT NULL,
    bond_yield_10y          REAL NOT NULL,
    sovereign_spread        REAL NOT NULL,
    credit_rating           TEXT NOT NULL DEFAULT 'A',      -- AAA ~ D
    debt_to_gdp             REAL NOT NULL,
    fiscal_balance_ratio    REAL NOT NULL,                  -- 흑자(+), 적자(-)
    nominal_tax_rate        REAL NOT NULL DEFAULT 0.28,
    inheritance_tax_rate    REAL NOT NULL DEFAULT 0.20,     -- v2.3 가문 승계 연동
    shadow_economy_ratio    REAL NOT NULL DEFAULT 0.12,
    capital_openness        REAL NOT NULL DEFAULT 0.70,
    capacity_utilization    REAL NOT NULL DEFAULT 0.80,
    cb_independence         REAL NOT NULL DEFAULT 0.75,
    fx_reserves_usd_bn      REAL NOT NULL,
    currency_code           TEXT NOT NULL,
    reserve_currency_share  REAL NOT NULL DEFAULT 0.0,
    -- 자원·식량·에너지·기술·기후
    food_reserve_days       REAL NOT NULL DEFAULT 60.0,
    energy_self_sufficiency REAL NOT NULL DEFAULT 0.50,
    power_grid_spare_gw     REAL NOT NULL DEFAULT 15.0,     -- v2.3 AI 데이터센터 전력 제약 연동
    water_stress_index      REAL NOT NULL DEFAULT 0.30,
    automation_growth       REAL NOT NULL DEFAULT 0.015,    -- v2.3 파운데이션 모델 보급 시 상승
    carbon_intensity        REAL NOT NULL DEFAULT 0.40,     -- CBAM 관세 충격 계수
    cbam_tariff_active      INTEGER NOT NULL DEFAULT 0,
    -- 게임 자원 & 인지/전략 안정도
    political_power         REAL NOT NULL DEFAULT 50.0,
    admin_capacity          REAL NOT NULL DEFAULT 50.0,
    public_trust            REAL NOT NULL DEFAULT 65.0,     -- 인지 안정도 (0~100)
    strategic_deterrence    REAL NOT NULL DEFAULT 30.0,
    strategic_stability     REAL NOT NULL DEFAULT 70.0,
    PRIMARY KEY (world_id, country_id)
);

-- 3.2.2 인구 구조 및 재정 절벽 동학 (Annual Tick)
CREATE TABLE sim_demographics (
    world_id                TEXT NOT NULL,
    country_id              TEXT NOT NULL,
    pop_youth_m             REAL NOT NULL,          -- 0~14세 (백만)
    pop_working_m           REAL NOT NULL,          -- 15~64세 (백만)
    pop_elderly_m           REAL NOT NULL,          -- 65세+ (백만)
    tfr                     REAL NOT NULL,          -- 합계출산율
    life_expectancy         REAL NOT NULL,
    oadr                    REAL NOT NULL,          -- 노년부양비
    retirement_age_delta    REAL NOT NULL DEFAULT 0.0,
    pension_replacement     REAL NOT NULL DEFAULT 0.40,
    pension_gdp_ratio       REAL NOT NULL,          -- 연금 의무지출 / GDP
    healthcare_gdp_ratio    REAL NOT NULL,          -- 의료 의무지출 / GDP
    net_immigration_rate    REAL NOT NULL DEFAULT 0.0,
    brain_drain_tfp_delta   REAL NOT NULL DEFAULT 0.0,
    PRIMARY KEY (world_id, country_id),
    FOREIGN KEY (world_id, country_id) REFERENCES sim_countries(world_id, country_id) ON DELETE CASCADE
);

-- 3.2.3 국내 정치·의회·이익집단 마찰
CREATE TABLE sim_politics (
    world_id                TEXT NOT NULL,
    country_id              TEXT NOT NULL,
    regime_type             TEXT NOT NULL CHECK (regime_type IN ('DEMOCRACY', 'HYBRID', 'AUTHORITARIAN')),
    ruling_seat_share       REAL NOT NULL,          -- 여당 의석 비율 (0~1)
    coalition_seat_share    REAL NOT NULL,          -- 연정 포함 총 의석 비율
    rule_of_law             REAL NOT NULL,          -- 0~1 (래퍼곡선 최적세율 및 FDI 연동)
    corruption_index        REAL NOT NULL,          -- 0~1 (높을수록 부패)
    next_election_date      TEXT,
    unrest_level            REAL NOT NULL DEFAULT 10.0, -- 파업·시위 강도 (0~100)
    -- 7대 이익집단 지지율: {business, labor, farmers, youth, elderly, bureaucrats, military}
    interest_groups_json    TEXT NOT NULL,
    PRIMARY KEY (world_id, country_id),
    FOREIGN KEY (world_id, country_id) REFERENCES sim_countries(world_id, country_id) ON DELETE CASCADE
);

-- 3.2.4 정책 시차 대기열 (Policy Lag Queue)
CREATE TABLE sim_policy_lag_queue (
    queue_id                TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL,
    country_id              TEXT NOT NULL,
    policy_code             TEXT NOT NULL,
    proposed_at             TEXT NOT NULL,
    enacted_at              TEXT,                   -- 의회 통과일 (부결 시 NULL)
    effective_at            TEXT,                   -- 실제 효과 발효 예정일 (시차 반영)
    status                  TEXT NOT NULL CHECK (status IN (
                                'PARLIAMENT_REVIEW', 'REJECTED', 'IN_LAG', 'ACTIVE', 'EXPIRED'
                            )),
    effects_json            TEXT NOT NULL,
    FOREIGN KEY (world_id, country_id) REFERENCES sim_countries(world_id, country_id) ON DELETE CASCADE
);

-- 3.2.5 12차원 다차원 패권 점수
CREATE TABLE sim_hegemony_scores (
    world_id                TEXT NOT NULL,
    country_id              TEXT NOT NULL,
    deterrence_score        REAL NOT NULL,          -- 제1축: 전략적 억지력
    trade_maritime_score    REAL NOT NULL,          -- 제2축: 국제무역·해양
    currency_finance_score  REAL NOT NULL,          -- 제3축: 기축통화·금융
    energy_score            REAL NOT NULL,          -- 제4축: 에너지
    aux_scores_json         TEXT NOT NULL,          -- 식량·기술·산업·정보·외교·문화·자원·우주디지털(8축)
    weights_json            TEXT NOT NULL,          -- 산출 근거 및 가중치 공개용
    composite_index         REAL NOT NULL,
    PRIMARY KEY (world_id, country_id),
    FOREIGN KEY (world_id, country_id) REFERENCES sim_countries(world_id, country_id) ON DELETE CASCADE
);

-- 3.3.1 10대 해상 관문 (북극항로 포함)
CREATE TABLE sim_maritime_chokepoints (
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    chokepoint_id           TEXT NOT NULL REFERENCES rw_entities(entity_id),
    transit_volume_idx      REAL NOT NULL DEFAULT 100.0,
    freight_cost_mult       REAL NOT NULL DEFAULT 1.0,
    insurance_premium_bps   REAL NOT NULL DEFAULT 25.0,
    delay_days              REAL NOT NULL DEFAULT 0.0,
    nav_stability           REAL NOT NULL DEFAULT 90.0,
    PRIMARY KEY (world_id, chokepoint_id)
);

-- 3.3.2 상업·가상 군사 선박 (실제 무역 계약 연동)
CREATE TABLE sim_vessels (
    vessel_id               TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    vessel_class            TEXT NOT NULL,          -- CONTAINER, CRUDE_TANKER, LNG, SIM_DESTROYER 등
    is_simulated_naval      INTEGER NOT NULL DEFAULT 0,
    flag_country_id         TEXT NOT NULL REFERENCES rw_entities(entity_id),
    owner_corp_id           TEXT,                   -- sim_corporations 참조 (플레이어 기업 소유 시각화)
    cargo_type              TEXT,
    cargo_volume            REAL DEFAULT 0.0,
    origin_country_id       TEXT REFERENCES rw_entities(entity_id),
    dest_country_id         TEXT REFERENCES rw_entities(entity_id),
    route_chokepoints_json  TEXT NOT NULL DEFAULT '[]',
    progress_pct            REAL NOT NULL DEFAULT 0.0,
    freight_cost            REAL NOT NULL DEFAULT 0.0
);

-- 3.3.3 해저 광케이블 & 저궤도 첩보 위성(LEO)
CREATE TABLE sim_infra_assets (
    asset_id                TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    asset_type              TEXT NOT NULL CHECK (asset_type IN ('SUBMARINE_CABLE', 'LEO_SATELLITE')),
    owner_type              TEXT NOT NULL CHECK (owner_type IN ('NATION', 'CORPORATION', 'CONSORTIUM')),
    owner_id                TEXT NOT NULL,
    status                  TEXT NOT NULL CHECK (status IN ('ACTIVE', 'DEGRADED', 'SABOTAGED', 'REPAIRING')),
    endpoints_or_orbit_json TEXT NOT NULL,          -- 케이블 연결 노드 또는 위성 궤도 파라미터
    sigint_cost_penalty     REAL NOT NULL DEFAULT 0.0,
    sabotaged_at            TEXT
);

-- 3.3.4 양국 관계, 금융 전염 익스포저 & 5단계 위기 고조 사다리
CREATE TABLE sim_bilateral_relations (
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    country_a               TEXT NOT NULL REFERENCES rw_entities(entity_id),
    country_b               TEXT NOT NULL REFERENCES rw_entities(entity_id),
    tension                 REAL NOT NULL DEFAULT 15.0 CHECK (tension BETWEEN 0 AND 100),
    escalation_stage        INTEGER NOT NULL DEFAULT 0 CHECK (escalation_stage BETWEEN 0 AND 5),
    hotline_integrity       REAL NOT NULL DEFAULT 0.60,
    intel_fog               REAL NOT NULL DEFAULT 0.40,
    backchannel_active      INTEGER NOT NULL DEFAULT 0,
    trade_finance_exposure  REAL NOT NULL DEFAULT 0.05, -- 금융위기 전염 가중치 W_ij
    sanctions_json          TEXT NOT NULL DEFAULT '[]',
    treaties_json           TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (world_id, country_a, country_b),
    CHECK (country_a < country_b)
);

-- 3.3.5 NATO 첩보 보고서 (A~F / 1~6) & 순환보도 차단
CREATE TABLE sim_intel_reports (
    report_id               TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    owner_player_id         TEXT REFERENCES sim_players(player_id),
    case_id                 TEXT NOT NULL,          -- 동일 사건 교차 검증 그룹 ID
    origin_hash             TEXT NOT NULL,          -- 동일 원천 출처 중복 카운트 차단
    modality                TEXT NOT NULL CHECK (modality IN ('OSINT', 'SIGINT', 'IMINT', 'HUMINT', 'ECONINT')),
    source_grade            TEXT NOT NULL CHECK (source_grade IN ('A', 'B', 'C', 'D', 'E', 'F')),
    info_grade              INTEGER NOT NULL CHECK (info_grade BETWEEN 1 AND 6),
    polarity                INTEGER NOT NULL CHECK (polarity IN (-1, 0, 1)),
    posterior_prob          REAL,
    contradiction_index     REAL DEFAULT 0.0,
    red_team_alert          INTEGER NOT NULL DEFAULT 0,
    deniability_remaining   REAL DEFAULT 100.0,     -- 비인가 작전 은밀도 잔여치
    created_at_date         TEXT NOT NULL,
    summary_text            TEXT NOT NULL
);

CREATE INDEX idx_intel_case_origin ON sim_intel_reports (world_id, case_id, origin_hash);

-- 3.4.1 역할별 5단계 위상 승급(Tier Ascension) & 기능 해금
CREATE TABLE sim_progression (
    progression_id          TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    subject_type            TEXT NOT NULL CHECK (subject_type IN ('PLAYER', 'NATION', 'CORPORATION', 'DYNASTY')),
    subject_id              TEXT NOT NULL,
    tier                    INTEGER NOT NULL DEFAULT 1 CHECK (tier BETWEEN 1 AND 5),
    xp                      REAL NOT NULL DEFAULT 0.0,
    renown                  REAL NOT NULL DEFAULT 0.0,
    unlocked_features_json  TEXT NOT NULL DEFAULT '[]', -- 서버 측 권한 검증(부정행위 방지) 기준
    active_milestones_json  TEXT NOT NULL DEFAULT '[]', -- 좌상단 상시 트래커 3종 진행률
    UNIQUE (world_id, subject_type, subject_id)
);

-- 3.4.2 중점 트리 & 메가 프로젝트 (3D 지구본 비콘 연동)
CREATE TABLE sim_mega_projects (
    project_id              TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    owner_type              TEXT NOT NULL CHECK (owner_type IN ('NATION', 'CORPORATION', 'CONSORTIUM')),
    owner_id                TEXT NOT NULL,
    project_code            TEXT NOT NULL,          -- 예: 'SEMI_MEGACLUSTER', 'LEO_CONSTELLATION', 'SMR_GRID'
    branch                  TEXT NOT NULL CHECK (branch IN ('FINANCE', 'TECH_SPACE', 'ENERGY_FOOD', 'SECURITY_INTEL')),
    stage                   TEXT NOT NULL CHECK (stage IN ('PLANNED', 'CONSTRUCTION', 'DILEMMA_HOLD', 'COMPLETED', 'HALTED')),
    progress_pct            REAL NOT NULL DEFAULT 0.0,
    capex_invested          REAL NOT NULL DEFAULT 0.0,
    capex_required          REAL NOT NULL,
    lat                     REAL,
    lon                     REAL,
    beacon_active           INTEGER NOT NULL DEFAULT 0,
    granted_trait_code      TEXT,
    completed_at_date       TEXT
);

-- 3.4.3 영구 특성(Traits)
CREATE TABLE sim_traits (
    trait_instance_id       TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    subject_type            TEXT NOT NULL CHECK (subject_type IN ('NATION', 'CHARACTER', 'DYNASTY', 'CORPORATION')),
    subject_id              TEXT NOT NULL,
    trait_code              TEXT NOT NULL,          -- 예: 'BASTION_OF_TRUST', 'GREY_ZONE_ARCHITECT'
    modifiers_json          TEXT NOT NULL,          -- 패시브 보너스 계수
    acquired_at_date        TEXT NOT NULL
);

-- 3.4.4 분기별 딜레마 이벤트 카드
CREATE TABLE sim_dilemma_instances (
    instance_id             TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    target_player_id        TEXT NOT NULL REFERENCES sim_players(player_id) ON DELETE CASCADE,
    event_code              TEXT NOT NULL,
    category                TEXT NOT NULL,          -- MACRO, INTEL, DYNASTY, AI_SAFETY, CORPORATE
    status                  TEXT NOT NULL CHECK (status IN ('PENDING', 'RESOLVED', 'EXPIRED')),
    options_json            TEXT NOT NULL,
    chosen_option_key       TEXT,
    consequences_json       TEXT,
    triggered_at_date       TEXT NOT NULL,
    resolved_at_date        TEXT
);

-- 3.4.5 가상 역사 연대기 & 세계 비교 시계열 기록
CREATE TABLE sim_chronicle_events (
    chronicle_id            TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    game_date               TEXT NOT NULL,
    event_type              TEXT NOT NULL,          -- POLICY, ELECTION, CRISIS, MEGA_PROJECT, AI_BREAKTHROUGH, SUCCESSION
    headline                TEXT NOT NULL,
    actor_ids_json          TEXT NOT NULL DEFAULT '[]',
    impact_summary_json     TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE sim_metric_history (
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    entity_id               TEXT NOT NULL,
    metric_code             TEXT NOT NULL,
    game_date               TEXT NOT NULL,
    sim_value               REAL NOT NULL,
    PRIMARY KEY (world_id, entity_id, metric_code, game_date)
);

-- 3.5.1 개인 캐릭터 (창업자·분석가·배우자·후계자)
CREATE TABLE sim_characters (
    character_id            TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    nationality_id          TEXT NOT NULL REFERENCES rw_entities(entity_id),
    residence_country_id    TEXT NOT NULL REFERENCES rw_entities(entity_id),
    full_name               TEXT NOT NULL,
    birth_year              INTEGER NOT NULL,
    health                  REAL NOT NULL DEFAULT 100.0,
    fatigue                 REAL NOT NULL DEFAULT 0.0,
    is_alive                INTEGER NOT NULL DEFAULT 1,
    education_major         TEXT,                   -- AI_ENG, FINANCE, INTL_POLITICS, LAW 등
    career_title            TEXT NOT NULL,
    personal_cash           REAL NOT NULL DEFAULT 0.0,
    personal_debt           REAL NOT NULL DEFAULT 0.0,
    opsec_score             REAL NOT NULL DEFAULT 50.0, -- 개인 디지털 보안 수준
    skills_json             TEXT NOT NULL           -- 정보분석, 경제, 금융, 코딩, 협상, 조직운영 등
);

-- 3.5.2 가문(Dynasty) & 패밀리오피스
CREATE TABLE sim_dynasties (
    dynasty_id              TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    dynasty_name            TEXT NOT NULL,
    hq_country_id           TEXT NOT NULL REFERENCES rw_entities(entity_id),
    head_character_id       TEXT NOT NULL REFERENCES sim_characters(character_id),
    family_office_aum       REAL NOT NULL DEFAULT 0.0,
    governance_vehicle      TEXT NOT NULL DEFAULT 'DIRECT' CHECK (governance_vehicle IN (
                                'DIRECT', 'HOLDING_CO', 'PUBLIC_FOUNDATION', 'DUAL_CLASS', 'OFFSHORE_TRUST'
                            )),
    patronage_network_json  TEXT NOT NULL DEFAULT '{}', -- 정재계·학계·해외 가문 동맹 수치
    succession_crisis_risk  REAL NOT NULL DEFAULT 0.0,  -- 형제의 난 / 행동주의 펀드 위협도
    founded_at_date         TEXT NOT NULL
);

CREATE TABLE sim_dynasty_members (
    dynasty_id              TEXT NOT NULL REFERENCES sim_dynasties(dynasty_id) ON DELETE CASCADE,
    character_id            TEXT NOT NULL REFERENCES sim_characters(character_id) ON DELETE CASCADE,
    relation_type           TEXT NOT NULL CHECK (relation_type IN ('FOUNDER', 'SPOUSE', 'HEIR', 'SIBLING', 'EXECUTIVE_ALLY')),
    is_designated_heir      INTEGER NOT NULL DEFAULT 0,
    loyalty                 REAL NOT NULL DEFAULT 75.0,
    rivalry_score           REAL NOT NULL DEFAULT 0.0,
    PRIMARY KEY (dynasty_id, character_id)
);

-- 3.5.3 실질 기업 제국 (Startup -> Holding -> Megacorp + 분기 재무제표)
CREATE TABLE sim_corporations (
    corp_id                     TEXT PRIMARY KEY,
    world_id                    TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    corp_name                   TEXT NOT NULL,
    industry                    TEXT NOT NULL,      -- SEMICONDUCTOR, ENERGY_SMR, AI_LAB, SHIPPING, DEFENSE, FINANCE 등
    hq_country_id               TEXT NOT NULL REFERENCES rw_entities(entity_id),
    lifecycle_stage             TEXT NOT NULL CHECK (lifecycle_stage IN (
                                    'BOOTSTRAP', 'SERIES_A_D', 'GROWTH', 'PUBLIC_IPO', 'HOLDING_CO', 'MEGACORP'
                                )),
    parent_corp_id              TEXT REFERENCES sim_corporations(corp_id), -- 수직계열화/자회사 구조
    is_public                   INTEGER NOT NULL DEFAULT 0,
    is_systemically_important   INTEGER NOT NULL DEFAULT 0, -- 체제 핵심 기업(정책 협상 해금)
    -- 분기 재무제표 (거시 금리·에너지·물가 연동)
    quarterly_revenue           REAL NOT NULL DEFAULT 0.0,
    quarterly_cogs              REAL NOT NULL DEFAULT 0.0,
    quarterly_rd_capex          REAL NOT NULL DEFAULT 0.0,
    quarterly_interest_exp      REAL NOT NULL DEFAULT 0.0,
    quarterly_net_income        REAL NOT NULL DEFAULT 0.0,
    cash_balance                REAL NOT NULL DEFAULT 0.0,
    total_debt                  REAL NOT NULL DEFAULT 0.0,
    market_cap                  REAL NOT NULL DEFAULT 0.0,
    backlog_value               REAL NOT NULL DEFAULT 0.0,  -- 방산·조선 수주잔고
    antitrust_pressure          REAL NOT NULL DEFAULT 0.0,  -- 독과점 규제/분할 압박 (0~100)
    hq_lat                      REAL,
    hq_lon                      REAL
);

-- 3.5.4 지배구조 및 지분 소유 그래프 (의결권 분리 지원)
CREATE TABLE sim_equity_holdings (
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    holder_type             TEXT NOT NULL CHECK (holder_type IN ('CHARACTER', 'DYNASTY', 'CORPORATION', 'NATION', 'VC_FUND')),
    holder_id               TEXT NOT NULL,
    target_corp_id          TEXT NOT NULL REFERENCES sim_corporations(corp_id) ON DELETE CASCADE,
    equity_pct              REAL NOT NULL CHECK (equity_pct BETWEEN 0 AND 100), -- 경제적 지분율
    voting_pct              REAL NOT NULL CHECK (voting_pct BETWEEN 0 AND 100), -- 차등의결권/재단 의결권
    PRIMARY KEY (world_id, holder_type, holder_id, target_corp_id)
);

-- 3.5.5 파운데이션 모델 개발 및 AI 패권 파이프라인
CREATE TABLE sim_foundation_models (
    model_id                TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    owner_corp_id           TEXT NOT NULL REFERENCES sim_corporations(corp_id) ON DELETE CASCADE,
    model_name              TEXT NOT NULL,
    generation              INTEGER NOT NULL CHECK (generation BETWEEN 1 AND 4), -- Gen-1 ~ Gen-4 소버린 AI
    status                  TEXT NOT NULL CHECK (status IN ('PLANNING', 'TRAINING', 'DEPLOYED', 'COMPROMISED', 'RESTRICTED')),
    -- 4대 물리·인적 투입 병목
    compute_pflops          REAL NOT NULL DEFAULT 0.0,      -- 반도체 수출통제 연동
    power_gw_required       REAL NOT NULL DEFAULT 0.5,
    power_gw_secured        REAL NOT NULL DEFAULT 0.0,      -- 국가 전력망 또는 자체 SMR 자회사 확보분
    data_quality_index      REAL NOT NULL DEFAULT 50.0,
    alignment_safety_score  REAL NOT NULL DEFAULT 50.0,
    research_talent_index   REAL NOT NULL DEFAULT 50.0,
    -- 학습 진행·사업화·보안·거시 역연동
    training_progress_pct   REAL NOT NULL DEFAULT 0.0,
    deployment_strategy     TEXT NOT NULL CHECK (deployment_strategy IN ('CLOSED_API', 'OPEN_WEIGHT', 'SOVEREIGN_DEFENSE')),
    cyber_weight_security   REAL NOT NULL DEFAULT 60.0,     -- 낮으면 Zero-Day 가중치 탈취 대상
    global_adoption_pct     REAL NOT NULL DEFAULT 0.0,
    macro_automation_boost  REAL NOT NULL DEFAULT 0.0       -- 국가 automation_growth에 가산되는 자동화 기여치
);

-- 3.5.6 개인 거시-미시 기회 포착 레이더 (Macro-to-Micro Radar)
CREATE TABLE sim_opportunity_signals (
    signal_id               TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    source_country_id       TEXT REFERENCES rw_entities(entity_id),
    signal_type             TEXT NOT NULL,          -- POWER_SHORTAGE, CHIP_BOTTLENECK, RATE_PIVOT, GRAIN_SHOCK 등
    min_intel_grade         TEXT NOT NULL DEFAULT 'C', -- 플레이어 분석 역량/첩보 등급 필터
    detected_at_date        TEXT NOT NULL,
    expires_at_date         TEXT NOT NULL,
    opportunity_payload     TEXT NOT NULL
);

CREATE VIEW v_world_comparison AS
SELECT
    m.world_id,
    w.snapshot_id,
    m.entity_id,
    m.metric_code,
    m.game_date,
    m.sim_value,
    (
        SELECT json_extract(b.provenance_json, '$.' || m.metric_code || '.raw_value')
        FROM snap_country_baselines b
        WHERE b.snapshot_id=w.snapshot_id AND b.country_id=m.entity_id
        AND json_extract(b.provenance_json, '$.' || m.metric_code || '.data_type') IN ('OBSERVED','ESTIMATED')
    ) AS initial_real_value,
    (
        SELECT o2.numeric_value
        FROM rw_observations o2
        WHERE o2.entity_id = m.entity_id
          AND o2.metric_code = m.metric_code
          AND o2.reference_date <= m.game_date
          AND o2.reference_date > s.real_data_cutoff
          AND substr(coalesce(o2.published_at,o2.collected_at),1,10) <= m.game_date
          AND o2.data_type = 'OBSERVED'
        ORDER BY o2.reference_date DESC, o2.published_at DESC, o2.obs_id DESC
        LIMIT 1
    ) AS latest_real_observed_value
FROM sim_metric_history m
JOIN sim_worlds w ON w.world_id = m.world_id
JOIN snap_worlds s ON s.snapshot_id = w.snapshot_id;
