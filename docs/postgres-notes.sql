-- 1) 불변성 트리거 (PostgreSQL 전용 함수 방식)
CREATE OR REPLACE FUNCTION fn_block_snapshot_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'INITIAL_SNAPSHOT is immutable and cannot be modified';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_pg_snap_worlds_immutable
BEFORE UPDATE OR DELETE ON snap_worlds
FOR EACH ROW EXECUTE FUNCTION fn_block_snapshot_mutation();

-- 2) JSONB 변환 + GIN 인덱스 (이익집단, 트레잇, 제재, 지분 그래프 고속 검색)
ALTER TABLE sim_politics ALTER COLUMN interest_groups_json TYPE JSONB USING interest_groups_json::jsonb;
CREATE INDEX idx_sim_politics_groups_gin ON sim_politics USING GIN (interest_groups_json);

-- 3) PostGIS 공간 컬럼 추가 (3D 지구본 뷰포트 클러스터링 및 반경 조회)
ALTER TABLE sim_mega_projects ADD COLUMN geom GEOGRAPHY(Point, 4326);
CREATE INDEX idx_sim_mega_projects_geom ON sim_mega_projects USING GIST (geom);

-- 4) TimescaleDB 하이퍼테이블 전환 (장기 2027~2070년 시계열 비교 고속화)
-- SELECT create_hypertable('sim_metric_history', 'game_date', migrate_data => true);
