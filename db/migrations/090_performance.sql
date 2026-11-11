-- Tuần 13: chỉ mục cho các truy vấn hay dùng nhất (đo bằng scripts/load_test.py --api-only trước/sau).
-- "Số liệu mới nhất theo nguồn" (DISTINCT ON station_id ... ORDER BY event_time DESC), System summary, AI tools.
CREATE INDEX IF NOT EXISTS obs_source_station_time_idx ON observations (source, station_id, event_time DESC);
-- Bản tin mới nhất theo nguồn, danh sách insight.
CREATE INDEX IF NOT EXISTS insights_kind_source_idx ON insights (kind, source, created_at DESC);
-- Lọc bất thường theo nguồn + điểm (trang Địa điểm, AI get_anomalies).
CREATE INDEX IF NOT EXISTS anomaly_source_station_time_idx ON anomaly_events (source, station_id, event_time DESC);
