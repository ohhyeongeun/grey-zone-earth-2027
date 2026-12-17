CREATE TABLE rw_provinces (
    province_id         TEXT PRIMARY KEY,
    country_id          TEXT NOT NULL REFERENCES rw_entities(entity_id),
    adm1_code           TEXT NOT NULL,
    name_en             TEXT NOT NULL,
    name_ko             TEXT NOT NULL,
    lat                 REAL NOT NULL,
    lon                 REAL NOT NULL,
    area_km2            REAL,
    base_pop_share      REAL NOT NULL DEFAULT 0.05,
    base_gdp_share      REAL NOT NULL DEFAULT 0.05,
    strategic_tags_json TEXT NOT NULL DEFAULT '[]',
    neighbors_json      TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE snap_province_baselines (
    snapshot_id         TEXT NOT NULL REFERENCES snap_worlds(snapshot_id),
    province_id         TEXT NOT NULL REFERENCES rw_provinces(province_id),
    owner_country_id    TEXT NOT NULL REFERENCES rw_entities(entity_id),
    core_countries_json TEXT NOT NULL,
    initial_infra_level REAL NOT NULL DEFAULT 80.0,
    PRIMARY KEY (snapshot_id, province_id)
);

CREATE TRIGGER trg_snap_province_immutable_upd
BEFORE UPDATE ON snap_province_baselines
BEGIN SELECT RAISE(ABORT, 'INITIAL_SNAPSHOT province baseline is immutable'); END;

CREATE TABLE sim_provinces (
    world_id              TEXT NOT NULL REFERENCES sim_worlds(world_id) ON DELETE CASCADE,
    province_id           TEXT NOT NULL REFERENCES rw_provinces(province_id),
    owner_country_id      TEXT NOT NULL REFERENCES rw_entities(entity_id),
    controller_country_id TEXT NOT NULL REFERENCES rw_entities(entity_id),
    core_countries_json   TEXT NOT NULL DEFAULT '[]',
    occupation_status     TEXT NOT NULL DEFAULT 'PEACE' CHECK (occupation_status IN (
                              'PEACE', 'CONTESTED', 'OCCUPIED', 'ANNEXED'
                          )),
    capture_progress      REAL NOT NULL DEFAULT 0.0 CHECK (capture_progress BETWEEN 0 AND 100),
    attacker_country_id   TEXT REFERENCES rw_entities(entity_id),
    resistance_level      REAL NOT NULL DEFAULT 0.0 CHECK (resistance_level BETWEEN 0 AND 100),
    compliance_level      REAL NOT NULL DEFAULT 100.0 CHECK (compliance_level BETWEEN 0 AND 100),
    infra_integrity       REAL NOT NULL DEFAULT 100.0 CHECK (infra_integrity BETWEEN 0 AND 100),
    power_grid_gw         REAL NOT NULL DEFAULT 1.0,
    fortification_level   REAL NOT NULL DEFAULT 10.0 CHECK (fortification_level BETWEEN 0 AND 100),
    PRIMARY KEY (world_id, province_id)
);

CREATE INDEX idx_sim_prov_controller ON sim_provinces (world_id, controller_country_id);
CREATE INDEX idx_sim_prov_owner ON sim_provinces (world_id, owner_country_id);
