CREATE TABLE rw_admin_units (
    unit_id             TEXT PRIMARY KEY,
    country_id          TEXT NOT NULL REFERENCES rw_entities(entity_id),
    parent_unit_id      TEXT REFERENCES rw_admin_units(unit_id),
    adm_level           INTEGER NOT NULL CHECK (adm_level BETWEEN 0 AND 3),
    name_ko             TEXT NOT NULL,
    name_en             TEXT NOT NULL,
    lat                 REAL NOT NULL,
    lon                 REAL NOT NULL,
    pop_share           REAL NOT NULL DEFAULT 0.01,
    gdp_share           REAL NOT NULL DEFAULT 0.01,
    strategic_tags_json TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX idx_rw_admin_parent ON rw_admin_units (parent_unit_id, adm_level);

CREATE TABLE sim_admin_units (
    world_id                TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    unit_id                 TEXT NOT NULL REFERENCES rw_admin_units(unit_id),
    owner_country_id        TEXT NOT NULL REFERENCES rw_entities(entity_id),
    controller_country_id   TEXT NOT NULL REFERENCES rw_entities(entity_id),
    active_leader_char_id   TEXT REFERENCES sim_characters(character_id),
    last_leader_active_tick INTEGER NOT NULL DEFAULT 0,
    local_budget_usd_m      REAL NOT NULL DEFAULT 10.0,
    local_approval          REAL NOT NULL DEFAULT 55.0 CHECK (local_approval BETWEEN 0 AND 100),
    infra_integrity         REAL NOT NULL DEFAULT 90.0 CHECK (infra_integrity BETWEEN 0 AND 100),
    term_end_date           TEXT,
    PRIMARY KEY (world_id, unit_id)
);

CREATE TABLE sim_public_careers (
    world_id          TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    character_id      TEXT NOT NULL REFERENCES sim_characters(character_id) ON DELETE CASCADE,
    assigned_unit_id  TEXT NOT NULL REFERENCES rw_admin_units(unit_id),
    career_track      TEXT NOT NULL CHECK (career_track IN ('BUREAUCRAT', 'ELECTED_OFFICIAL')),
    rank_level        INTEGER NOT NULL DEFAULT 1 CHECK (rank_level BETWEEN 1 AND 8),
    title_ko          TEXT NOT NULL,
    performance_score REAL NOT NULL DEFAULT 0.0,
    local_reputation  REAL NOT NULL DEFAULT 10.0,
    appointed_at_date TEXT NOT NULL,
    PRIMARY KEY (world_id, character_id)
);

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
    election_id      TEXT NOT NULL REFERENCES sim_elections(election_id) ON DELETE CASCADE,
    character_id     TEXT NOT NULL REFERENCES sim_characters(character_id) ON DELETE CASCADE,
    pledge_summary   TEXT NOT NULL,
    campaign_budget  REAL NOT NULL DEFAULT 0.0,
    player_votes     INTEGER NOT NULL DEFAULT 0,
    ai_citizen_votes INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (election_id, character_id)
);

CREATE TABLE sim_election_votes (
    election_id       TEXT NOT NULL REFERENCES sim_elections(election_id) ON DELETE CASCADE,
    voter_player_id   TEXT NOT NULL REFERENCES sim_players(player_id) ON DELETE CASCADE,
    candidate_char_id TEXT NOT NULL REFERENCES sim_characters(character_id),
    cast_at_date      TEXT NOT NULL,
    PRIMARY KEY (election_id, voter_player_id)
);
