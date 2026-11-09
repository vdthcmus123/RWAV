"""Ghi Observation vào bảng `observations` (TimescaleDB) theo lô, idempotent.

- Gộp các bản ghi cùng khóa (station_id, event_time, source) TRONG lô trước khi ghi, vì
  `INSERT ... ON CONFLICT DO UPDATE` báo lỗi nếu một lệnh chạm cùng một dòng hai lần.
- Thời tiết và bụi của cùng nguồn/mốc giờ nằm chung một dòng: khi trùng khóa, cột nào có giá trị
  mới thì cập nhật, cột NULL giữ giá trị cũ (COALESCE). Ghi lại một bản ghi hai lần cho kết quả như nhau.
- COPY vào bảng tạm rồi upsert: nhanh hơn nhiều so với executemany khi lô lớn.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from rwav_common.schemas import METRIC_TO_COLUMN, Observation

METRIC_COLS = list(dict.fromkeys(METRIC_TO_COLUMN.values()))
KEY_COLS = ["station_id", "event_time", "source"]
COLUMNS = [*KEY_COLS, *METRIC_COLS, "qc_flag", "qc_reasons", "ingest_time"]

QC_RANK = {None: 0, "ok": 1, "suspect": 2, "bad": 3}

UPSERT_SQL = f"""
INSERT INTO observations ({", ".join(COLUMNS)})
SELECT {", ".join(COLUMNS)} FROM _obs_stage
ON CONFLICT (station_id, event_time, source) DO UPDATE SET
    {", ".join(f"{c} = COALESCE(EXCLUDED.{c}, observations.{c})" for c in METRIC_COLS)},
    qc_flag = COALESCE(EXCLUDED.qc_flag, observations.qc_flag),
    qc_reasons = COALESCE(EXCLUDED.qc_reasons, observations.qc_reasons),
    ingest_time = GREATEST(EXCLUDED.ingest_time, observations.ingest_time)
"""


def merge_batch(observations: Iterable[Observation]) -> list[dict[str, Any]]:
    """Observation -> dòng DB, gộp các bản ghi trùng khóa (giá trị không-NULL đến sau thắng;
    qc_flag lấy mức nghiêm trọng nhất)."""
    rows: dict[tuple, dict[str, Any]] = {}
    for obs in observations:
        row = obs.to_db_row()
        key = tuple(row[k] for k in KEY_COLS)
        cur = rows.get(key)
        if cur is None:
            rows[key] = row
            continue
        for c in METRIC_COLS:
            if row[c] is not None:
                cur[c] = row[c]
        if QC_RANK.get(row["qc_flag"], 0) > QC_RANK.get(cur["qc_flag"], 0):
            cur["qc_flag"] = row["qc_flag"]
        if row["qc_reasons"]:
            cur["qc_reasons"] = sorted(set(cur["qc_reasons"] or []) | set(row["qc_reasons"]))
        cur["ingest_time"] = max(cur["ingest_time"], row["ingest_time"])
    return list(rows.values())


def to_records(rows: list[dict[str, Any]]) -> list[tuple]:
    return [tuple(r[c] for c in COLUMNS) for r in rows]


class ObservationWriter:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self.conn = None
        self.known_stations: set[str] = set()

    async def connect(self) -> None:
        import asyncpg

        self.conn = await asyncpg.connect(self.dsn)
        rows = await self.conn.fetch("SELECT station_id FROM stations")
        self.known_stations = {r["station_id"] for r in rows}

    async def close(self) -> None:
        if self.conn is not None:
            await self.conn.close()
            self.conn = None

    async def write(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        if self.conn is None or self.conn.is_closed():
            await self.connect()
        async with self.conn.transaction():
            await self.conn.execute(
                "CREATE TEMP TABLE IF NOT EXISTS _obs_stage (LIKE observations INCLUDING DEFAULTS) "
                "ON COMMIT DELETE ROWS")
            await self.conn.copy_records_to_table("_obs_stage", records=to_records(rows), columns=COLUMNS)
            await self.conn.execute(UPSERT_SQL)
        return len(rows)
