PRAGMA foreign_keys = ON;

CREATE TABLE rw_data_sources (
    source_id       TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    provider_url    TEXT,
    license_type    TEXT NOT NULL,
    update_cadence  TEXT NOT NULL CHECK (update_cadence IN (
                        'REALTIME', 'DAILY', 'WEEKLY', 'MONTHLY', 'QUARTERLY', 'ANNUAL', 'STATIC'
                    )),
    last_synced_at  TEXT
);

CREATE TABLE rw_entities (
    entity_id        TEXT PRIMARY KEY,
    entity_type      TEXT NOT NULL CHECK (entity_type IN (
                        'UN_MEMBER', 'UN_OBSERVER', 'AUTONOMOUS_TERRITORY',
                        'DISPUTED_REGION', 'CITY', 'CHOKEPOINT', 'PUBLIC_CORP'
                     )),
    legal_status     TEXT NOT NULL,
    name_en          TEXT NOT NULL,
    name_ko          TEXT NOT NULL,
    parent_entity_id TEXT REFERENCES rw_entities(entity_id),
    continent        TEXT,
    lat              REAL,
    lon              REAL,
    metadata_json    TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE rw_observations (
    obs_id              TEXT PRIMARY KEY,
    entity_id           TEXT NOT NULL REFERENCES rw_entities(entity_id),
    metric_code         TEXT NOT NULL,
    numeric_value       REAL,
    text_value          TEXT,
    unit                TEXT NOT NULL,
    currency            TEXT,
    reference_date      TEXT NOT NULL,
    published_at        TEXT,
    collected_at        TEXT NOT NULL,
    source_id           TEXT NOT NULL REFERENCES rw_data_sources(source_id),
    source_record_id    TEXT,
    verification_status TEXT NOT NULL CHECK (verification_status IN ('VERIFIED', 'PROVISIONAL', 'UNVERIFIED')),
    data_type           TEXT NOT NULL CHECK (data_type IN ('OBSERVED', 'ESTIMATED', 'FORECAST', 'SIMULATED', 'UNKNOWN')),
    CHECK (data_type <> 'UNKNOWN' OR (numeric_value IS NULL AND text_value IS NULL))
);

CREATE INDEX idx_rw_obs_lookup ON rw_observations (entity_id, metric_code, reference_date DESC);

CREATE TABLE rw_public_events (
    event_id        TEXT PRIMARY KEY,
    source_id       TEXT NOT NULL REFERENCES rw_data_sources(source_id),
    origin_hash     TEXT NOT NULL,
    category        TEXT NOT NULL,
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

CREATE TABLE snap_worlds (
    snapshot_id      TEXT PRIMARY KEY,
    world_type       TEXT NOT NULL CHECK (world_type IN (
                        'REAL_WORLD', 'HISTORICAL', 'ALTERNATE', 'CUSTOM_SANDBOX', 'LIVE_OBSERVATION'
                     )),
    start_date       TEXT NOT NULL,
    real_data_cutoff TEXT NOT NULL,
    dataset_version  TEXT NOT NULL,
    map_data_version TEXT NOT NULL,
    rules_version    TEXT NOT NULL,
    rng_seed         INTEGER NOT NULL,
    created_at       TEXT NOT NULL
);

CREATE TABLE snap_country_baselines (
    snapshot_id        TEXT NOT NULL REFERENCES snap_worlds(snapshot_id),
    country_id         TEXT NOT NULL REFERENCES rw_entities(entity_id),
    macro_json         TEXT NOT NULL,
    demographics_json  TEXT NOT NULL,
    politics_json      TEXT NOT NULL,
    resources_json     TEXT NOT NULL,
    defense_intel_json TEXT NOT NULL,
    provenance_json    TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, country_id)
);

CREATE TABLE snap_global_baselines (
    snapshot_id       TEXT PRIMARY KEY REFERENCES snap_worlds(snapshot_id),
    currencies_json   TEXT NOT NULL,
    chokepoints_json  TEXT NOT NULL,
    cables_sats_json  TEXT NOT NULL,
    corporations_json TEXT NOT NULL,
    relations_json    TEXT NOT NULL
);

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
    world_id          TEXT PRIMARY KEY,
    snapshot_id       TEXT NOT NULL REFERENCES snap_worlds(snapshot_id),
    world_name        TEXT NOT NULL,
    is_multiplayer    INTEGER NOT NULL DEFAULT 0 CHECK (is_multiplayer IN (0, 1)),
    difficulty        TEXT NOT NULL CHECK (difficulty IN ('INTRO', 'NORMAL', 'EXPERT', 'REALISM')),
    real_event_mode   TEXT NOT NULL CHECK (real_event_mode IN ('INDEPENDENT', 'REFERENCE_NEWS', 'EXOGENOUS_SHOCK')),
    current_date      TEXT NOT NULL,
    tick_count        INTEGER NOT NULL DEFAULT 0,
    global_order_type TEXT NOT NULL DEFAULT 'MULTIPOLAR',
    arctic_nsr_months REAL NOT NULL DEFAULT 3.5,
    rng_state_json    TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);

CREATE TABLE sim_players (
    player_id           TEXT PRIMARY KEY,
    world_id            TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    account_handle      TEXT NOT NULL,
    role_type           TEXT NOT NULL CHECK (role_type IN (
                            'NATION', 'INDIVIDUAL', 'CORPORATION', 'ORGANIZATION', 'INT_ORG'
                        )),
    controlled_id       TEXT NOT NULL,
    selected_goals_json TEXT NOT NULL DEFAULT '[]',
    tutorial_state_json TEXT NOT NULL DEFAULT '{}',
    joined_at_tick      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE sim_countries (
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    country_id              TEXT NOT NULL REFERENCES rw_entities(entity_id),
    is_player_controlled    INTEGER NOT NULL DEFAULT 0,
    ai_doctrine             TEXT NOT NULL DEFAULT 'REALIST',
    gdp_nominal             REAL NOT NULL,
    gdp_growth_rate         REAL NOT NULL,
    potential_gdp_growth    REAL NOT NULL,
    inflation_rate          REAL NOT NULL,
    unemployment_rate       REAL NOT NULL,
    policy_interest_rate    REAL NOT NULL,
    bond_yield_10y          REAL NOT NULL,
    sovereign_spread        REAL NOT NULL,
    credit_rating           TEXT NOT NULL DEFAULT 'A',
    debt_to_gdp             REAL NOT NULL,
    fiscal_balance_ratio    REAL NOT NULL,
    nominal_tax_rate        REAL NOT NULL DEFAULT 0.28,
    inheritance_tax_rate    REAL NOT NULL DEFAULT 0.20,
    shadow_economy_ratio    REAL NOT NULL DEFAULT 0.12,
    capital_openness        REAL NOT NULL DEFAULT 0.70,
    capacity_utilization    REAL NOT NULL DEFAULT 0.80,
    cb_independence         REAL NOT NULL DEFAULT 0.75,
    fx_reserves_usd_bn      REAL NOT NULL,
    currency_code           TEXT NOT NULL,
    reserve_currency_share  REAL NOT NULL DEFAULT 0.0,
    food_reserve_days       REAL NOT NULL DEFAULT 60.0,
    energy_self_sufficiency REAL NOT NULL DEFAULT 0.50,
    power_grid_spare_gw     REAL NOT NULL DEFAULT 15.0,
    water_stress_index      REAL NOT NULL DEFAULT 0.30,
    automation_growth       REAL NOT NULL DEFAULT 0.015,
    carbon_intensity        REAL NOT NULL DEFAULT 0.40,
    cbam_tariff_active      INTEGER NOT NULL DEFAULT 0,
    political_power         REAL NOT NULL DEFAULT 50.0,
    admin_capacity          REAL NOT NULL DEFAULT 50.0,
    public_trust            REAL NOT NULL DEFAULT 65.0,
    strategic_deterrence    REAL NOT NULL DEFAULT 30.0,
    strategic_stability     REAL NOT NULL DEFAULT 70.0,
    PRIMARY KEY (world_id, country_id)
);

CREATE TABLE sim_demographics (
    world_id              TEXT NOT NULL,
    country_id            TEXT NOT NULL,
    pop_youth_m           REAL NOT NULL,
    pop_working_m         REAL NOT NULL,
    pop_elderly_m         REAL NOT NULL,
    tfr                   REAL NOT NULL,
    life_expectancy       REAL NOT NULL,
    oadr                  REAL NOT NULL,
    retirement_age_delta  REAL NOT NULL DEFAULT 0.0,
    pension_replacement   REAL NOT NULL DEFAULT 0.40,
    pension_gdp_ratio     REAL NOT NULL,
    healthcare_gdp_ratio  REAL NOT NULL,
    net_immigration_rate  REAL NOT NULL DEFAULT 0.0,
    brain_drain_tfp_delta REAL NOT NULL DEFAULT 0.0,
    PRIMARY KEY (world_id, country_id),
    FOREIGN KEY (world_id, country_id) REFERENCES sim_countries(world_id, country_id) ON DELETE CASCADE
);

CREATE TABLE sim_politics (
    world_id             TEXT NOT NULL,
    country_id           TEXT NOT NULL,
    regime_type          TEXT NOT NULL,
    ruling_seat_share    REAL NOT NULL,
    coalition_seat_share REAL NOT NULL,
    rule_of_law          REAL NOT NULL,
    corruption_index     REAL NOT NULL,
    next_election_date   TEXT,
    unrest_level         REAL NOT NULL DEFAULT 10.0,
    interest_groups_json TEXT NOT NULL,
    PRIMARY KEY (world_id, country_id),
    FOREIGN KEY (world_id, country_id) REFERENCES sim_countries(world_id, country_id) ON DELETE CASCADE
);

CREATE TABLE sim_policy_lag_queue (
    queue_id     TEXT PRIMARY KEY,
    world_id     TEXT NOT NULL,
    country_id   TEXT NOT NULL,
    policy_code  TEXT NOT NULL,
    proposed_at  TEXT NOT NULL,
    enacted_at   TEXT,
    effective_at TEXT,
    status       TEXT NOT NULL,
    effects_json TEXT NOT NULL,
    FOREIGN KEY (world_id, country_id) REFERENCES sim_countries(world_id, country_id) ON DELETE CASCADE
);

CREATE TABLE sim_hegemony_scores (
    world_id               TEXT NOT NULL,
    country_id             TEXT NOT NULL,
    deterrence_score       REAL NOT NULL,
    trade_maritime_score   REAL NOT NULL,
    currency_finance_score REAL NOT NULL,
    energy_score           REAL NOT NULL,
    aux_scores_json        TEXT NOT NULL,
    weights_json           TEXT NOT NULL,
    composite_index        REAL NOT NULL,
    PRIMARY KEY (world_id, country_id),
    FOREIGN KEY (world_id, country_id) REFERENCES sim_countries(world_id, country_id) ON DELETE CASCADE
);

CREATE TABLE sim_maritime_chokepoints (
    world_id              TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    chokepoint_id         TEXT NOT NULL REFERENCES rw_entities(entity_id),
    transit_volume_idx    REAL NOT NULL DEFAULT 100.0,
    freight_cost_mult     REAL NOT NULL DEFAULT 1.0,
    insurance_premium_bps REAL NOT NULL DEFAULT 25.0,
    delay_days            REAL NOT NULL DEFAULT 0.0,
    nav_stability         REAL NOT NULL DEFAULT 90.0,
    PRIMARY KEY (world_id, chokepoint_id)
);

CREATE TABLE sim_vessels (
    vessel_id              TEXT PRIMARY KEY,
    world_id               TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    vessel_class           TEXT NOT NULL,
    is_simulated_naval     INTEGER NOT NULL DEFAULT 0,
    flag_country_id        TEXT NOT NULL REFERENCES rw_entities(entity_id),
    owner_corp_id          TEXT,
    cargo_type             TEXT,
    cargo_volume           REAL DEFAULT 0.0,
    origin_country_id      TEXT REFERENCES rw_entities(entity_id),
    dest_country_id        TEXT REFERENCES rw_entities(entity_id),
    route_chokepoints_json TEXT NOT NULL DEFAULT '[]',
    progress_pct           REAL NOT NULL DEFAULT 0.0,
    freight_cost           REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE sim_infra_assets (
    asset_id                TEXT PRIMARY KEY,
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    asset_type              TEXT NOT NULL CHECK (asset_type IN ('SUBMARINE_CABLE', 'LEO_SATELLITE')),
    owner_type              TEXT NOT NULL CHECK (owner_type IN ('NATION', 'CORPORATION', 'CONSORTIUM')),
    owner_id                TEXT NOT NULL,
    status                  TEXT NOT NULL CHECK (status IN ('ACTIVE', 'DEGRADED', 'SABOTAGED', 'REPAIRING')),
    endpoints_or_orbit_json TEXT NOT NULL,
    sigint_cost_penalty     REAL NOT NULL DEFAULT 0.0,
    sabotaged_at            TEXT
);

CREATE TABLE sim_bilateral_relations (
    world_id               TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    country_a              TEXT NOT NULL REFERENCES rw_entities(entity_id),
    country_b              TEXT NOT NULL REFERENCES rw_entities(entity_id),
    tension                REAL NOT NULL DEFAULT 15.0 CHECK (tension BETWEEN 0 AND 100),
    escalation_stage       INTEGER NOT NULL DEFAULT 0 CHECK (escalation_stage BETWEEN 0 AND 5),
    hotline_integrity      REAL NOT NULL DEFAULT 0.60,
    intel_fog              REAL NOT NULL DEFAULT 0.40,
    backchannel_active     INTEGER NOT NULL DEFAULT 0,
    trade_finance_exposure REAL NOT NULL DEFAULT 0.05,
    sanctions_json         TEXT NOT NULL DEFAULT '[]',
    treaties_json          TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (world_id, country_a, country_b),
    CHECK (country_a < country_b)
);

CREATE TABLE sim_intel_reports (
    report_id             TEXT PRIMARY KEY,
    world_id              TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    owner_player_id       TEXT REFERENCES sim_players(player_id),
    case_id               TEXT NOT NULL,
    origin_hash           TEXT NOT NULL,
    modality              TEXT NOT NULL CHECK (modality IN ('OSINT', 'SIGINT', 'IMINT', 'HUMINT', 'ECONINT')),
    source_grade          TEXT NOT NULL CHECK (source_grade IN ('A', 'B', 'C', 'D', 'E', 'F')),
    info_grade            INTEGER NOT NULL CHECK (info_grade BETWEEN 1 AND 6),
    polarity              INTEGER NOT NULL CHECK (polarity IN (-1, 0, 1)),
    posterior_prob        REAL,
    contradiction_index   REAL DEFAULT 0.0,
    red_team_alert        INTEGER NOT NULL DEFAULT 0,
    deniability_remaining REAL DEFAULT 100.0,
    created_at_date       TEXT NOT NULL,
    summary_text          TEXT NOT NULL
);

CREATE INDEX idx_intel_case_origin ON sim_intel_reports (world_id, case_id, origin_hash);

CREATE TABLE sim_progression (
    progression_id         TEXT PRIMARY KEY,
    world_id               TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    subject_type           TEXT NOT NULL CHECK (subject_type IN ('PLAYER', 'NATION', 'CORPORATION', 'DYNASTY')),
    subject_id             TEXT NOT NULL,
    tier                   INTEGER NOT NULL DEFAULT 1 CHECK (tier BETWEEN 1 AND 5),
    xp                     REAL NOT NULL DEFAULT 0.0,
    renown                 REAL NOT NULL DEFAULT 0.0,
    unlocked_features_json TEXT NOT NULL DEFAULT '[]',
    active_milestones_json TEXT NOT NULL DEFAULT '[]',
    UNIQUE (world_id, subject_type, subject_id)
);

CREATE TABLE sim_mega_projects (
    project_id         TEXT PRIMARY KEY,
    world_id           TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    owner_type         TEXT NOT NULL CHECK (owner_type IN ('NATION', 'CORPORATION', 'CONSORTIUM')),
    owner_id           TEXT NOT NULL,
    project_code       TEXT NOT NULL,
    branch             TEXT NOT NULL CHECK (branch IN ('FINANCE', 'TECH_SPACE', 'ENERGY_FOOD', 'SECURITY_INTEL')),
    stage              TEXT NOT NULL CHECK (stage IN ('PLANNED', 'CONSTRUCTION', 'DILEMMA_HOLD', 'COMPLETED', 'HALTED')),
    progress_pct       REAL NOT NULL DEFAULT 0.0,
    capex_invested     REAL NOT NULL DEFAULT 0.0,
    capex_required     REAL NOT NULL,
    lat                REAL,
    lon                REAL,
    beacon_active      INTEGER NOT NULL DEFAULT 0,
    granted_trait_code TEXT,
    completed_at_date  TEXT
);

CREATE TABLE sim_traits (
    trait_instance_id TEXT PRIMARY KEY,
    world_id          TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    subject_type      TEXT NOT NULL CHECK (subject_type IN ('NATION', 'CHARACTER', 'DYNASTY', 'CORPORATION')),
    subject_id        TEXT NOT NULL,
    trait_code        TEXT NOT NULL,
    modifiers_json    TEXT NOT NULL,
    acquired_at_date  TEXT NOT NULL
);

CREATE TABLE sim_dilemma_instances (
    instance_id       TEXT PRIMARY KEY,
    world_id          TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    target_player_id  TEXT NOT NULL REFERENCES sim_players(player_id) ON DELETE CASCADE,
    event_code        TEXT NOT NULL,
    category          TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('PENDING', 'RESOLVED', 'EXPIRED')),
    options_json      TEXT NOT NULL,
    chosen_option_key TEXT,
    consequences_json TEXT,
    triggered_at_date TEXT NOT NULL,
    resolved_at_date  TEXT
);

CREATE TABLE sim_chronicle_events (
    chronicle_id        TEXT PRIMARY KEY,
    world_id            TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    game_date           TEXT NOT NULL,
    event_type          TEXT NOT NULL,
    headline            TEXT NOT NULL,
    actor_ids_json      TEXT NOT NULL DEFAULT '[]',
    impact_summary_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE sim_metric_history (
    world_id    TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    entity_id   TEXT NOT NULL,
    metric_code TEXT NOT NULL,
    game_date   TEXT NOT NULL,
    sim_value   REAL NOT NULL,
    PRIMARY KEY (world_id, entity_id, metric_code, game_date)
);

CREATE TABLE sim_characters (
    character_id         TEXT PRIMARY KEY,
    world_id             TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    nationality_id       TEXT NOT NULL REFERENCES rw_entities(entity_id),
    residence_country_id TEXT NOT NULL REFERENCES rw_entities(entity_id),
    full_name            TEXT NOT NULL,
    birth_year           INTEGER NOT NULL,
    health               REAL NOT NULL DEFAULT 100.0,
    fatigue              REAL NOT NULL DEFAULT 0.0,
    is_alive             INTEGER NOT NULL DEFAULT 1,
    education_major      TEXT,
    career_title         TEXT NOT NULL,
    personal_cash        REAL NOT NULL DEFAULT 0.0,
    personal_debt        REAL NOT NULL DEFAULT 0.0,
    opsec_score          REAL NOT NULL DEFAULT 50.0,
    skills_json          TEXT NOT NULL
);

CREATE TABLE sim_dynasties (
    dynasty_id             TEXT PRIMARY KEY,
    world_id               TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    dynasty_name           TEXT NOT NULL,
    hq_country_id          TEXT NOT NULL REFERENCES rw_entities(entity_id),
    head_character_id      TEXT NOT NULL REFERENCES sim_characters(character_id),
    family_office_aum      REAL NOT NULL DEFAULT 0.0,
    governance_vehicle     TEXT NOT NULL DEFAULT 'DIRECT' CHECK (governance_vehicle IN (
                               'DIRECT', 'HOLDING_CO', 'PUBLIC_FOUNDATION', 'DUAL_CLASS', 'OFFSHORE_TRUST'
                           )),
    patronage_network_json TEXT NOT NULL DEFAULT '{}',
    succession_crisis_risk REAL NOT NULL DEFAULT 0.0,
    founded_at_date        TEXT NOT NULL
);

CREATE TABLE sim_dynasty_members (
    dynasty_id         TEXT NOT NULL REFERENCES sim_dynasties(dynasty_id) ON DELETE CASCADE,
    character_id       TEXT NOT NULL REFERENCES sim_characters(character_id) ON DELETE CASCADE,
    relation_type      TEXT NOT NULL CHECK (relation_type IN ('FOUNDER', 'SPOUSE', 'HEIR', 'SIBLING', 'EXECUTIVE_ALLY')),
    is_designated_heir INTEGER NOT NULL DEFAULT 0,
    loyalty            REAL NOT NULL DEFAULT 75.0,
    rivalry_score      REAL NOT NULL DEFAULT 0.0,
    PRIMARY KEY (dynasty_id, character_id)
);

CREATE TABLE sim_corporations (
    corp_id                   TEXT PRIMARY KEY,
    world_id                  TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    corp_name                 TEXT NOT NULL,
    industry                  TEXT NOT NULL,
    hq_country_id             TEXT NOT NULL REFERENCES rw_entities(entity_id),
    lifecycle_stage           TEXT NOT NULL CHECK (lifecycle_stage IN (
                                  'BOOTSTRAP', 'SERIES_A_D', 'GROWTH', 'PUBLIC_IPO', 'HOLDING_CO', 'MEGACORP'
                              )),
    parent_corp_id            TEXT REFERENCES sim_corporations(corp_id),
    is_public                 INTEGER NOT NULL DEFAULT 0,
    is_systemically_important INTEGER NOT NULL DEFAULT 0,
    quarterly_revenue         REAL NOT NULL DEFAULT 0.0,
    quarterly_cogs            REAL NOT NULL DEFAULT 0.0,
    quarterly_rd_capex        REAL NOT NULL DEFAULT 0.0,
    quarterly_interest_exp    REAL NOT NULL DEFAULT 0.0,
    quarterly_net_income      REAL NOT NULL DEFAULT 0.0,
    cash_balance              REAL NOT NULL DEFAULT 0.0,
    total_debt                REAL NOT NULL DEFAULT 0.0,
    market_cap                REAL NOT NULL DEFAULT 0.0,
    backlog_value             REAL NOT NULL DEFAULT 0.0,
    antitrust_pressure        REAL NOT NULL DEFAULT 0.0,
    hq_lat                    REAL,
    hq_lon                    REAL
);

CREATE TABLE sim_equity_holdings (
    world_id       TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    holder_type    TEXT NOT NULL CHECK (holder_type IN ('CHARACTER', 'DYNASTY', 'CORPORATION', 'NATION', 'VC_FUND')),
    holder_id      TEXT NOT NULL,
    target_corp_id TEXT NOT NULL REFERENCES sim_corporations(corp_id) ON DELETE CASCADE,
    equity_pct     REAL NOT NULL CHECK (equity_pct BETWEEN 0 AND 100),
    voting_pct     REAL NOT NULL CHECK (voting_pct BETWEEN 0 AND 100),
    PRIMARY KEY (world_id, holder_type, holder_id, target_corp_id)
);

CREATE TABLE sim_foundation_models (
    model_id               TEXT PRIMARY KEY,
    world_id               TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    owner_corp_id          TEXT NOT NULL REFERENCES sim_corporations(corp_id) ON DELETE CASCADE,
    model_name             TEXT NOT NULL,
    generation             INTEGER NOT NULL CHECK (generation BETWEEN 1 AND 4),
    status                 TEXT NOT NULL CHECK (status IN ('PLANNING', 'TRAINING', 'DEPLOYED', 'COMPROMISED', 'RESTRICTED')),
    compute_pflops         REAL NOT NULL DEFAULT 0.0,
    power_gw_required      REAL NOT NULL DEFAULT 0.5,
    power_gw_secured       REAL NOT NULL DEFAULT 0.0,
    data_quality_index     REAL NOT NULL DEFAULT 50.0,
    alignment_safety_score REAL NOT NULL DEFAULT 50.0,
    research_talent_index  REAL NOT NULL DEFAULT 50.0,
    training_progress_pct  REAL NOT NULL DEFAULT 0.0,
    deployment_strategy    TEXT NOT NULL CHECK (deployment_strategy IN ('CLOSED_API', 'OPEN_WEIGHT', 'SOVEREIGN_DEFENSE')),
    cyber_weight_security  REAL NOT NULL DEFAULT 60.0,
    global_adoption_pct    REAL NOT NULL DEFAULT 0.0,
    macro_automation_boost REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE sim_opportunity_signals (
    signal_id           TEXT PRIMARY KEY,
    world_id            TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    source_country_id   TEXT REFERENCES rw_entities(entity_id),
    signal_type         TEXT NOT NULL,
    min_intel_grade     TEXT NOT NULL DEFAULT 'C',
    detected_at_date    TEXT NOT NULL,
    expires_at_date     TEXT NOT NULL,
    opportunity_payload TEXT NOT NULL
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
        SELECT o.numeric_value
        FROM rw_observations o
        WHERE o.entity_id = m.entity_id
          AND o.metric_code = m.metric_code
          AND o.reference_date <= s.real_data_cutoff
          AND o.data_type IN ('OBSERVED', 'ESTIMATED', 'FORECAST')
        ORDER BY o.reference_date DESC
        LIMIT 1
    ) AS initial_real_value,
    (
        SELECT o2.numeric_value
        FROM rw_observations o2
        WHERE o2.entity_id = m.entity_id
          AND o2.metric_code = m.metric_code
          AND o2.reference_date <= m.game_date
          AND o2.data_type = 'OBSERVED'
        ORDER BY o2.reference_date DESC
        LIMIT 1
    ) AS latest_real_observed_value
FROM sim_metric_history m
JOIN sim_worlds w ON w.world_id = m.world_id
JOIN snap_worlds s ON s.snapshot_id = w.snapshot_id;
