-- Tuần 7: bổ sung cột cho anomaly_events (nguồn dữ liệu và điểm độ mạnh).
-- db-sink cũng tự chạy các lệnh này khi khởi động (idempotent) để DB đã tạo từ trước được cập nhật.
ALTER TABLE anomaly_events ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'open_meteo';
ALTER TABLE anomaly_events ADD COLUMN IF NOT EXISTS score REAL;
CREATE INDEX IF NOT EXISTS anomaly_source_time_idx ON anomaly_events (source, event_time DESC);
