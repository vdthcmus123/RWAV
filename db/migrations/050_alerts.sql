-- Tuần 8: thêm cột cho alerts (nguồn, tên mức, điểm đạt đỉnh).
-- db-sink và alert-manager cũng tự chạy các lệnh này khi khởi động (idempotent) để DB đã tạo từ trước được cập nhật.
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'open_meteo';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS title TEXT;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS peak_station_id TEXT;
CREATE INDEX IF NOT EXISTS alerts_source_status_idx ON alerts (source, status, updated_at DESC);
