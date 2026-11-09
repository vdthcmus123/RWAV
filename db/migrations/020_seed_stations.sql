-- Nạp danh mục điểm từ config/stations.csv (được mount vào /seed trong container).
-- Chạy lại thủ công:  docker compose exec timescaledb psql -U rwav -d rwav -f /docker-entrypoint-initdb.d/020_seed_stations.sql

CREATE TEMP TABLE _stations_stage (LIKE stations INCLUDING DEFAULTS);
ALTER TABLE _stations_stage DROP COLUMN active;

\copy _stations_stage (station_id, name, province, region, region_code, lat, lon, elevation_m, kind) FROM '/seed/stations.csv' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')

INSERT INTO stations (station_id, name, province, region, region_code, lat, lon, elevation_m, kind)
SELECT station_id, name, province, region, region_code, lat, lon, elevation_m, kind
FROM _stations_stage
ON CONFLICT (station_id) DO UPDATE SET
    name = EXCLUDED.name, province = EXCLUDED.province, region = EXCLUDED.region,
    region_code = EXCLUDED.region_code, lat = EXCLUDED.lat, lon = EXCLUDED.lon,
    elevation_m = EXCLUDED.elevation_m, kind = EXCLUDED.kind;

DROP TABLE _stations_stage;

SELECT kind, count(*) FROM stations GROUP BY kind ORDER BY kind;
