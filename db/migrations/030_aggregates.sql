-- Continuous aggregates phục vụ API/biểu đồ. materialized_only = false để
-- dữ liệu mới nhất (chưa materialize) vẫn xuất hiện khi truy vấn (real-time aggregate).
-- Nhóm theo `source` để KHÔNG trộn dữ liệu thật (open_meteo) với giả lập (simulator) hay replay.

CREATE MATERIALIZED VIEW IF NOT EXISTS obs_hourly
WITH (timescaledb.continuous, timescaledb.materialized_only = false) AS
SELECT station_id,
       source,
       time_bucket(INTERVAL '1 hour', event_time) AS bucket,
       avg(temperature_2m)    AS temp_avg,
       max(temperature_2m)    AS temp_max,
       min(temperature_2m)    AS temp_min,
       avg(relative_humidity) AS rh_avg,
       sum(precipitation)     AS precip_sum,
       avg(wind_speed_10m)    AS wind_avg,
       max(wind_gusts_10m)    AS gust_max,
       avg(surface_pressure)  AS pressure_avg,
       avg(pm2_5)             AS pm25_avg,
       avg(pm10)              AS pm10_avg,
       max(aqi)               AS aqi_max,
       count(*)               AS n_obs
FROM observations
WHERE qc_flag IS DISTINCT FROM 'bad'
GROUP BY station_id, source, bucket
WITH NO DATA;

SELECT add_continuous_aggregate_policy('obs_hourly',
    start_offset      => INTERVAL '3 days',
    end_offset        => INTERVAL '5 minutes',
    schedule_interval => INTERVAL '5 minutes',
    if_not_exists     => TRUE);

-- Ngày theo giờ Việt Nam (Asia/Ho_Chi_Minh) để khớp định nghĩa Tmax/Tavg ngày của cảnh báo.
CREATE MATERIALIZED VIEW IF NOT EXISTS obs_daily
WITH (timescaledb.continuous, timescaledb.materialized_only = false) AS
SELECT station_id,
       source,
       time_bucket(INTERVAL '1 day', event_time, 'Asia/Ho_Chi_Minh') AS bucket,
       avg(temperature_2m)    AS temp_avg,
       max(temperature_2m)    AS temp_max,
       min(temperature_2m)    AS temp_min,
       avg(relative_humidity) AS rh_avg,
       sum(precipitation)     AS precip_sum,
       max(wind_gusts_10m)    AS gust_max,
       avg(pm2_5)             AS pm25_avg,
       max(aqi)               AS aqi_max,
       count(*)               AS n_obs
FROM observations
WHERE qc_flag IS DISTINCT FROM 'bad'
GROUP BY station_id, source, bucket
WITH NO DATA;

SELECT add_continuous_aggregate_policy('obs_daily',
    start_offset      => INTERVAL '7 days',
    end_offset        => INTERVAL '1 hour',
    schedule_interval => INTERVAL '30 minutes',
    if_not_exists     => TRUE);
