-- Tuần 12: đồng hồ theo nguồn cho dữ liệu phát lại (xem libs/common/rwav_common/clock.py)
CREATE TABLE IF NOT EXISTS source_clock (
    source     TEXT PRIMARY KEY,
    clock      TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    meta       JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE OR REPLACE FUNCTION rwav_now(src TEXT) RETURNS TIMESTAMPTZ
LANGUAGE sql STABLE AS
$$ SELECT coalesce((SELECT clock FROM source_clock WHERE source = src), now()) $$;
