"""Đồng hồ theo nguồn dữ liệu (tuần 12).

Dữ liệu phát lại (source = "replay") giữ NGUYÊN thời gian lịch sử (VD bão Yagi 07/09/2024) để so đúng khí hậu nền
và hiển thị đúng ngày. Vì vậy "bây giờ" của nguồn replay là thời điểm mà replayer đã phát tới, không phải giờ máy.
Mọi truy vấn "N giờ qua" dùng `rwav_now(source)` thay cho `now()`:
  - nguồn có dòng trong bảng `source_clock` (replay) -> đồng hồ đó (replayer cập nhật mỗi giờ phát);
  - nguồn khác -> now().
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

CLOCK_DDL = [
    """CREATE TABLE IF NOT EXISTS source_clock (
           source     TEXT PRIMARY KEY,
           clock      TIMESTAMPTZ NOT NULL,
           updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
           meta       JSONB NOT NULL DEFAULT '{}'::jsonb)""",
    """CREATE OR REPLACE FUNCTION rwav_now(src TEXT) RETURNS TIMESTAMPTZ
       LANGUAGE sql STABLE AS
       $$ SELECT coalesce((SELECT clock FROM source_clock WHERE source = src), now()) $$""",
]


async def ensure_clock(conn) -> None:
    """Tạo bảng/hàm nếu chưa có (DB cũ không chạy lại thư mục migrations). Nhiều service gọi cùng lúc: bỏ qua lỗi."""
    exists = await conn.fetchval("SELECT to_regprocedure('rwav_now(text)') IS NOT NULL")
    if exists:
        return
    for ddl in CLOCK_DDL:
        try:
            await conn.execute(ddl)
        except Exception as e:  # noqa: BLE001
            log.warning("Không tạo được đồng hồ nguồn (có thể service khác đang tạo): %s", e)


def drop_source_keys(d: dict, source: str) -> int:
    """Xoá các khoá (tuple) có chứa tên nguồn — dùng khi reset trạng thái trong bộ nhớ của một nguồn."""
    keys = [k for k in d if isinstance(k, tuple) and source in k]
    for k in keys:
        del d[k]
    return len(keys)


def reset_request(raw: bytes | str) -> str | None:
    """Message topic control {"type": "source.reset", "source": "replay"} -> "replay"; lệnh khác -> None."""
    import json

    try:
        msg = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if isinstance(msg, dict) and msg.get("type") == "source.reset" and msg.get("source"):
        return str(msg["source"])
    return None
