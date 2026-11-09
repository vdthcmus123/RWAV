-- RWAV — schema lõi (mục 7 của RWAV.md)
-- Chạy tự động khi container TimescaleDB khởi tạo lần đầu.
-- Đơn vị: nhiệt độ °C, độ ẩm %, mưa mm, gió km/h, hướng gió độ, áp suất hPa, PM µg/m³.

CREATE EXTENSION IF NOT EXISTS timescaledb;

-- ------------------------------------------------------------------ Danh mục điểm
CREATE TABLE IF NOT EXISTS stations (
    station_id   TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    province     TEXT NOT NULL,
    region       TEXT NOT NULL,                 -- tên vùng dự báo, VD 'Bắc Trung Bộ'
    region_code  TEXT NOT NULL,                 -- slug: tbb, dbb, dbbb, btb, ttb, ntb, tn, nb
    lat          DOUBLE PRECISION NOT NULL CHECK (lat BETWEEN 5 AND 25),
    lon          DOUBLE PRECISION NOT NULL CHECK (lon BETWEEN 100 AND 118),
    elevation_m  REAL,
    kind         TEXT NOT NULL CHECK (kind IN ('province_center', 'grid', 'aqi_station')),
    active       BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE INDEX IF NOT EXISTS stations_region_idx ON stations (region_code);

-- ------------------------------------------------------------------ Quan trắc (wide)
CREATE TABLE IF NOT EXISTS observations (
    station_id        TEXT NOT NULL REFERENCES stations (station_id),
    event_time        TIMESTAMPTZ NOT NULL,
    source            TEXT NOT NULL,
    temperature_2m    REAL,
    relative_humidity REAL,
    precipitation     REAL,
    wind_speed_10m    REAL,
    wind_gusts_10m    REAL,
    wind_direction    REAL,
    surface_pressure  REAL,
    pm2_5             REAL,
    pm10              REAL,
    aqi               REAL,
    qc_flag           TEXT CHECK (qc_flag IN ('ok', 'suspect', 'bad')),
    qc_reasons        TEXT[],
    ingest_time       TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (station_id, event_time, source)
);
SELECT create_hypertable('observations', by_range('event_time', INTERVAL '1 day'),
                         if_not_exists => TRUE);

ALTER TABLE observations SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'station_id',
    timescaledb.compress_orderby   = 'event_time DESC'
);
SELECT add_compression_policy('observations', INTERVAL '7 days', if_not_exists => TRUE);

-- ------------------------------------------------------------------ Khí hậu nền
CREATE TABLE IF NOT EXISTS climatology (
    station_id TEXT     NOT NULL REFERENCES stations (station_id),
    metric     TEXT     NOT NULL,
    month      SMALLINT NOT NULL CHECK (month BETWEEN 1 AND 12),
    hour       SMALLINT NOT NULL CHECK (hour BETWEEN 0 AND 23),   -- giờ địa phương (UTC+7)
    mean REAL, std REAL,
    p01 REAL, p05 REAL, p50 REAL, p95 REAL, p99 REAL,
    n_samples  INT,
    PRIMARY KEY (station_id, metric, month, hour)
);

-- ------------------------------------------------------------------ Bất thường
-- Hypertable yêu cầu khóa duy nhất chứa cột thời gian -> PK (anomaly_id, event_time)
CREATE TABLE IF NOT EXISTS anomaly_events (
    anomaly_id   UUID        NOT NULL,
    station_id   TEXT        NOT NULL,
    event_time   TIMESTAMPTZ NOT NULL,
    metric       TEXT        NOT NULL,
    value        REAL, expected REAL, deviation REAL,
    anomaly_type TEXT,
    detectors    JSONB,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (anomaly_id, event_time)
);
SELECT create_hypertable('anomaly_events', by_range('event_time', INTERVAL '7 days'),
                         if_not_exists => TRUE);
CREATE INDEX IF NOT EXISTS anomaly_station_time_idx ON anomaly_events (station_id, event_time DESC);

-- ------------------------------------------------------------------ Cảnh báo
CREATE TABLE IF NOT EXISTS alerts (
    alert_id     UUID PRIMARY KEY,
    hazard_type  TEXT NOT NULL,
    severity     TEXT NOT NULL CHECK (severity IN ('info', 'low', 'medium', 'high', 'extreme')),
    status       TEXT NOT NULL CHECK (status IN ('open', 'escalated', 'resolved')),
    region       TEXT NOT NULL,
    station_ids  TEXT[] NOT NULL,
    started_at   TIMESTAMPTZ NOT NULL,
    updated_at   TIMESTAMPTZ NOT NULL,
    resolved_at  TIMESTAMPTZ,
    peak_value   REAL,
    summary      TEXT
);
CREATE INDEX IF NOT EXISTS alerts_status_idx ON alerts (status, updated_at DESC);

CREATE TABLE IF NOT EXISTS alert_history (
    id           BIGSERIAL PRIMARY KEY,
    alert_id     UUID NOT NULL REFERENCES alerts (alert_id) ON DELETE CASCADE,
    changed_at   TIMESTAMPTZ NOT NULL,
    old_status   TEXT, new_status   TEXT,
    old_severity TEXT, new_severity TEXT
);
CREATE INDEX IF NOT EXISTS alert_history_alert_idx ON alert_history (alert_id, changed_at);

-- ------------------------------------------------------------------ AI
CREATE TABLE IF NOT EXISTS insights (
    insight_id     UUID PRIMARY KEY,
    kind           TEXT NOT NULL CHECK (kind IN ('alert_card', 'daily_bulletin', 'chat')),
    alert_id       UUID REFERENCES alerts (alert_id),
    content        JSONB NOT NULL,
    evidence       JSONB NOT NULL,
    model          TEXT,
    prompt_version TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS insight_facts (
    fact_id         SERIAL PRIMARY KEY,
    topic           TEXT NOT NULL,     -- seasonality | trend | correlation | extreme | ...
    scope           TEXT NOT NULL,     -- station_id / region_code / 'national'
    statement       TEXT NOT NULL,
    metrics         JSONB,
    source_notebook TEXT
);

-- ------------------------------------------------------------------ Nhãn đánh giá
CREATE TABLE IF NOT EXISTS injected_anomalies (
    id           SERIAL PRIMARY KEY,
    station_id   TEXT NOT NULL,
    metric       TEXT NOT NULL,
    anomaly_type TEXT NOT NULL,
    start_time   TIMESTAMPTZ NOT NULL,
    end_time     TIMESTAMPTZ NOT NULL,
    magnitude    REAL,
    scenario     TEXT
);
