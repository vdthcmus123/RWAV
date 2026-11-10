"""Ghi Observation vào bảng `observations` và AnomalyEvent vào `anomaly_events` (TimescaleDB) theo lô, idempotent.

- Gộp các bản ghi cùng khóa (station_id, event_time, source) TRONG lô trước khi ghi, vì
  `INSERT ... ON CONFLICT DO UPDATE` báo lỗi nếu một lệnh chạm cùng một dòng hai lần.
- Thời tiết và bụi của cùng nguồn/mốc giờ nằm chung một dòng: khi trùng khóa, cột nào có giá trị
  mới thì cập nhật, cột NULL giữ giá trị cũ (COALESCE). Ghi lại một bản ghi hai lần cho kết quả như nhau.
- COPY vào bảng tạm rồi upsert: nhanh hơn nhiều so với executemany khi lô lớn.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from rwav_common.schemas import METRIC_TO_COLUMN, Alert, AnomalyEvent, Observation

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


# Cột mới của tuần 7 (giống db/migrations/040_anomalies.sql) — chạy khi kết nối để DB cũ tự cập nhật
ENSURE_SCHEMA = [
    "ALTER TABLE anomaly_events ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'open_meteo'",
    "ALTER TABLE anomaly_events ADD COLUMN IF NOT EXISTS score REAL",
    "CREATE INDEX IF NOT EXISTS anomaly_source_time_idx ON anomaly_events (source, event_time DESC)",
    # tuần 8 (giống db/migrations/050_alerts.sql)
    "ALTER TABLE alerts ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'open_meteo'",
    "ALTER TABLE alerts ADD COLUMN IF NOT EXISTS title TEXT",
    "ALTER TABLE alerts ADD COLUMN IF NOT EXISTS peak_station_id TEXT",
    "CREATE INDEX IF NOT EXISTS alerts_source_status_idx ON alerts (source, status, updated_at DESC)",
]

ALERT_COLS = ["alert_id", "source", "hazard_type", "severity", "status", "region", "title", "station_ids", "started_at",
              "updated_at", "resolved_at", "peak_value", "peak_station_id", "summary"]
# Chỉ ghi đè khi bản mới không cũ hơn (tránh message đến trễ làm lùi trạng thái)
UPSERT_ALERT_SQL = f"""
INSERT INTO alerts ({", ".join(ALERT_COLS)})
VALUES ({", ".join(f"${i}" for i in range(1, len(ALERT_COLS) + 1))})
ON CONFLICT (alert_id) DO UPDATE SET
  {", ".join(f"{c} = EXCLUDED.{c}" for c in ALERT_COLS[1:])}
WHERE alerts.updated_at <= EXCLUDED.updated_at
RETURNING alert_id
"""
INSERT_HISTORY_SQL = """
INSERT INTO alert_history (alert_id, changed_at, old_status, new_status, old_severity, new_severity)
VALUES ($1, $2, $3, $4, $5, $6)
"""


def alert_record(a: Alert) -> tuple:
    return (a.alert_id, a.source, a.hazard_type, a.severity, a.status, a.region, a.title, list(a.station_ids),
            a.started_at, a.updated_at, a.resolved_at, a.peak_value, a.peak_station_id, a.summary)

ANOMALY_COLS = ["anomaly_id", "station_id", "source", "event_time", "metric", "value", "expected", "deviation",
                "score", "anomaly_type", "detectors"]
INSERT_ANOMALY_SQL = f"""
INSERT INTO anomaly_events ({", ".join(ANOMALY_COLS)})
VALUES ({", ".join(f"${i}" for i in range(1, len(ANOMALY_COLS) + 1))})
ON CONFLICT (anomaly_id, event_time) DO NOTHING
"""


def anomaly_record(ev: AnomalyEvent) -> tuple:
    return (ev.anomaly_id, ev.station_id, ev.source, ev.event_time, ev.metric, ev.value, ev.expected,
            ev.deviation, ev.score, ev.anomaly_type, json.dumps(ev.detectors))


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
        for ddl in ENSURE_SCHEMA:
            await self.conn.execute(ddl)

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

    async def write_anomalies(self, events: list[AnomalyEvent]) -> int:
        """Ghi sự kiện bất thường; trùng anomaly_id (gửi lặp) thì bỏ qua."""
        if not events:
            return 0
        if self.conn is None or self.conn.is_closed():
            await self.connect()
        await self.conn.executemany(INSERT_ANOMALY_SQL, [anomaly_record(e) for e in events])
        return len(events)

    async def write_alerts(self, alerts: list[Alert]) -> int:
        """Upsert trạng thái cảnh báo; ghi alert_history khi trạng thái hoặc mức thay đổi."""
        if not alerts:
            return 0
        if self.conn is None or self.conn.is_closed():
            await self.connect()
        n = 0
        async with self.conn.transaction():
            for a in alerts:
                prev = await self.conn.fetchrow("SELECT status, severity FROM alerts WHERE alert_id = $1", a.alert_id)
                applied = await self.conn.fetchval(UPSERT_ALERT_SQL, *alert_record(a))
                if applied is None:
                    continue  # bản cũ hơn bản đã có
                n += 1
                if prev is None or prev["status"] != a.status or prev["severity"] != a.severity:
                    await self.conn.execute(INSERT_HISTORY_SQL, a.alert_id, a.updated_at,
                                            None if prev is None else prev["status"], a.status,
                                            None if prev is None else prev["severity"], a.severity)
        return n
