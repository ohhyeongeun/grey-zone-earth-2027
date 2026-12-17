"""Create a local SQLite demo only on first launch. Never overwrite a current world."""

import json
from pathlib import Path

from sqlalchemy import Engine

ROOT = Path(__file__).resolve().parent


def prepare_database(engine: Engine) -> None:
    raw = engine.raw_connection()
    try:
        db = raw.driver_connection
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sim_worlds'").fetchone():
            return
        schema = "\n".join(
            (ROOT / f).read_text(encoding="utf-8")
            for f in ("schema.sql", "schema_provinces.sql", "schema_admin_hierarchy.sql")
        )
        db.executescript("PRAGMA foreign_keys = ON; BEGIN IMMEDIATE;\n" + schema)
        db.execute("""
            INSERT INTO rw_data_sources (source_id, name, license_type, update_cadence)
            VALUES ('SCENARIO', '2027 시나리오용 가상 수치', 'DEMO', 'STATIC')
        """)
        regions = json.loads((ROOT / "countries.json").read_text(encoding="utf-8"))
        statuses = {"AUTONOMOUS": "AUTONOMOUS_TERRITORY", "DISPUTED": "DISPUTED_REGION"}
        for iso, _num, ko, en, continent, capital, lat, lon, gdp, pop, status in regions:
            db.execute("""
                INSERT INTO rw_entities
                (entity_id,entity_type,legal_status,name_en,name_ko,continent,lat,lon,metadata_json)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (iso, statuses.get(status, status), status, en, ko, continent,
                  lat, lon, json.dumps({"capital": capital})))
            for metric, value, unit in (("GDP_NOMINAL", gdp, "USD_BN"), ("POP_TOTAL_M", pop, "MILLION")):
                db.execute("""
                    INSERT INTO rw_observations
                    (obs_id, entity_id, metric_code, numeric_value, unit, reference_date,
                     published_at, collected_at, source_id, verification_status, data_type)
                    VALUES (?,?,?,?,?,'2026-12-31','2026-12-31','2026-12-31',
                            'SCENARIO','VERIFIED','SIMULATED')
                """, (iso + "_" + metric, iso, metric, value, unit))
        raw.commit()
    except BaseException:
        raw.rollback()
        raise
    finally:
        raw.close()
