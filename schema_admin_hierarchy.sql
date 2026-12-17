-- 1.1 REAL_WORLD: 재귀적 다계층 행정구역 마스터 (ADM0 국가 ~ ADM3 읍·면·동)
CREATE TABLE rw_admin_units (
    unit_id             TEXT PRIMARY KEY,          -- 예: 'KOR', 'KOR-30'(대전), 'KOR-30-230'(대덕구), 'KOR-30-230-540'(신탄진동)
    country_id          TEXT NOT NULL REFERENCES rw_entities(entity_id),
    parent_unit_id      TEXT REFERENCES rw_admin_units(unit_id),
    adm_level           INTEGER NOT NULL CHECK (adm_level BETWEEN 0 AND 3), -- 0:국가, 1:시·도, 2:시·군·구, 3:읍·면·동
    name_ko             TEXT NOT NULL,
    name_en             TEXT NOT NULL,
    lat                 REAL NOT NULL,
    lon                 REAL NOT NULL,
    pop_share           REAL NOT NULL DEFAULT 0.01, -- 상위 구역 대비 인구 비중
    gdp_share           REAL NOT NULL DEFAULT 0.01, -- 상위 구역 대비 경제 비중
    strategic_tags_json TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX idx_rw_admin_parent ON rw_admin_units (parent_unit_id, adm_level);

-- 1.2 SIMULATION_WORLD: 행정구역별 실시간 통치·점령·활성 상태
CREATE TABLE sim_admin_units (
    world_id              TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    unit_id               TEXT NOT NULL REFERENCES rw_admin_units(unit_id),
    owner_country_id      TEXT NOT NULL REFERENCES rw_entities(entity_id), -- 법적 소유국
    controller_country_id TEXT NOT NULL REFERENCES rw_entities(entity_id), -- 실제 통제국 (전쟁 점령 시 변경)
    active_leader_char_id TEXT REFERENCES sim_characters(character_id),    -- NULL이면 AI 대행(멈춰있는 지역/국가)
    last_leader_active_tick INTEGER NOT NULL DEFAULT 0,                    -- 장기간 미접속 시 보궐선거 트리거용
    local_budget_usd_m    REAL NOT NULL DEFAULT 10.0,
    local_approval        REAL NOT NULL DEFAULT 55.0 CHECK (local_approval BETWEEN 0 AND 100),
    infra_integrity       REAL NOT NULL DEFAULT 90.0 CHECK (infra_integrity BETWEEN 0 AND 100),
    term_end_date         TEXT,                                            -- 현 지도자 임기 종료일
    PRIMARY KEY (world_id, unit_id)
);

-- 1.3 개인의 행정직·정치직 커리어 (모두가 개인으로 시작해 최하위부터 승진)
CREATE TABLE sim_public_careers (
    world_id            TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    character_id        TEXT NOT NULL REFERENCES sim_characters(character_id) ON DELETE CASCADE,
    assigned_unit_id    TEXT NOT NULL REFERENCES rw_admin_units(unit_id),
    career_track        TEXT NOT NULL CHECK (career_track IN ('BUREAUCRAT', 'ELECTED_OFFICIAL')),
    rank_level          INTEGER NOT NULL DEFAULT 1 CHECK (rank_level BETWEEN 1 AND 8),
    title_ko            TEXT NOT NULL,             -- 예: '읍·면·동 주무관(9급)' -> '시장·군수·구청장' -> '대통령'
    performance_score   REAL NOT NULL DEFAULT 0.0, -- 행정 실적 누적치 (승진/출마 자격)
    local_reputation    REAL NOT NULL DEFAULT 10.0,
    appointed_at_date   TEXT NOT NULL,
    PRIMARY KEY (world_id, character_id)
);

-- 1.4 온라인 선거 세션 (지방선거 · 총선 · 대선 · 멈춰있는 국가 보궐선거)
CREATE TABLE sim_elections (
    election_id         TEXT PRIMARY KEY,
    world_id            TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    unit_id             TEXT NOT NULL REFERENCES rw_admin_units(unit_id),
    adm_level           INTEGER NOT NULL CHECK (adm_level BETWEEN 0 AND 3),
    election_type       TEXT NOT NULL CHECK (election_type IN ('REGULAR', 'SPECIAL_VACANCY', 'RECALL')),
    status              TEXT NOT NULL CHECK (status IN ('CAMPAIGNING', 'VOTING', 'COMPLETED', 'CANCELLED')),
    opened_at_date      TEXT NOT NULL,
    voting_end_date     TEXT NOT NULL,
    winner_char_id      TEXT REFERENCES sim_characters(character_id),
    result_summary_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE sim_election_candidates (
    election_id         TEXT NOT NULL REFERENCES sim_elections(election_id) ON DELETE CASCADE,
    character_id        TEXT NOT NULL REFERENCES sim_characters(character_id) ON DELETE CASCADE,
    pledge_summary      TEXT NOT NULL,
    campaign_budget     REAL NOT NULL DEFAULT 0.0,
    player_votes        INTEGER NOT NULL DEFAULT 0,
    ai_citizen_votes    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (election_id, character_id)
);

CREATE TABLE sim_election_votes (
    election_id         TEXT NOT NULL REFERENCES sim_elections(election_id) ON DELETE CASCADE,
    voter_player_id     TEXT NOT NULL REFERENCES sim_players(player_id) ON DELETE CASCADE,
    candidate_char_id   TEXT NOT NULL REFERENCES sim_characters(character_id),
    cast_at_date        TEXT NOT NULL,
    PRIMARY KEY (election_id, voter_player_id)     -- 1인 1표 중복 투표 원천 차단
);
