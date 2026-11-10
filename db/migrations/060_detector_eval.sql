-- Tuần 9: kết quả đánh giá detector (scripts/evaluate_detectors.py: split validation/test;
-- scripts/evaluate_online.py: split online). Các script cũng tự tạo bảng nếu DB đã có từ trước.
CREATE TABLE IF NOT EXISTS detector_evaluations (
    run_id     TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    split      TEXT NOT NULL,          -- validation | test | online
    detector   TEXT NOT NULL,          -- d1 … d8, rules, ensemble, pipeline
    label      TEXT NOT NULL,
    metrics    JSONB NOT NULL,         -- precision, recall, f1, event_*, delay_h, fp_per_station_day, recall_by_type…
    meta       JSONB,
    PRIMARY KEY (run_id, split, detector)
);
CREATE INDEX IF NOT EXISTS detector_evaluations_created_idx ON detector_evaluations (created_at DESC);
