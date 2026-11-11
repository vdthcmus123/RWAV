-- Tuần 10: Insight Card do insight-worker sinh (bảng insights có từ 010; thêm cột phục vụ lọc và hiển thị).
-- insight-worker cũng tự chạy các lệnh này khi khởi động (DB đã có từ trước vẫn dùng được).
ALTER TABLE insights ADD COLUMN IF NOT EXISTS source   TEXT;       -- nguồn của cảnh báo
ALTER TABLE insights ADD COLUMN IF NOT EXISTS severity TEXT;       -- mức cảnh báo lúc sinh thẻ
ALTER TABLE insights ADD COLUMN IF NOT EXISTS mode     TEXT;       -- llm | template
ALTER TABLE insights ADD COLUMN IF NOT EXISTS verified BOOLEAN;    -- mọi con số khớp kết quả tool
ALTER TABLE insights ADD COLUMN IF NOT EXISTS meta     JSONB;      -- số lượt gọi, token, độ trễ, lý do dự phòng
CREATE INDEX IF NOT EXISTS insights_alert_idx ON insights (alert_id, created_at DESC);
