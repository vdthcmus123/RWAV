"""Lấp khoảng trống dữ liệu khi hệ thống bị tắt (sau tuần 13).

Hệ thống chỉ nhận dữ liệu khi đang chạy; tắt máy qua đêm -> biểu đồ có những đoạn trống nhiều giờ. Open-Meteo vẫn
cho lấy lại số liệu theo giờ của các ngày vừa qua (`past_days`), nên khi ingestor khởi động sẽ:
  1. tìm các giờ trong N giờ gần nhất mà điểm đo chưa có số liệu thời tiết / bụi trong DB;
  2. lấy chuỗi theo giờ từ Open-Meteo (forecast + air-quality, vài request cho cả 66 điểm);
  3. ghi THẲNG vào bảng observations (source = open_meteo, qc_flag = ok) — không qua Kafka, nên không bật lại
     cảnh báo/thông báo cho chuyện đã qua; VN_AQI tính bằng NowCast trên chuỗi giờ;
  4. làm mới obs_hourly / obs_daily cho khoảng vừa lấp.
Giờ đã có số liệu không bị ghi đè (chỉ điền cột đang trống).

  python scripts/fill_gaps.py --hours 72      # chạy tay
  INGEST_GAPFILL_HOURS=72 (mặc định)          # ingestor tự chạy khi khởi động; 0 = tắt
"""

from __future__ import annotations

import logging
import math
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta

from rwav_common.openmeteo import AIR_QUALITY_URL, CAMS_HOURLY, ERA5_HOURLY, FORECAST_URL, raise_for_response
from rwav_common.schemas import METRIC_TO_COLUMN
from rwav_common.stations import Station
from rwav_common.vn_aqi import aqi_hour

log = logging.getLogger("ingestor.gapfill")
MAX_HOURS = 92 * 24          # Open-Meteo cho lấy lại tối đa 92 ngày (past_days)
Fetch = Callable[[str, dict], Awaitable[tuple[int, object]]]

SQL_HAVE = """
SELECT station_id, extract(epoch FROM date_trunc('hour', event_time))::bigint AS h,
       bool_or(temperature_2m IS NOT NULL) AS w, bool_or(pm2_5 IS NOT NULL OR pm10 IS NOT NULL) AS a
FROM observations WHERE source = 'open_meteo' AND event_time >= $1 GROUP BY 1, 2
"""


async def auto_hours(pool, min_hours: int = 72, now: datetime | None = None) -> int:
    """Số giờ cần lấp: từ số liệu Open-Meteo mới nhất trong DB tới bây giờ (tối thiểu `min_hours` để vá cả các lỗ
    nhỏ ở giữa, tối đa 92 ngày)."""
    now = now or datetime.now(UTC)
    async with pool.acquire() as conn:
        last = await conn.fetchval("SELECT max(event_time) FROM observations WHERE source = 'open_meteo' "
                                   "AND event_time > now() - interval '92 days'")
    if last is None:
        return min_hours
    gap = math.ceil((now - last).total_seconds() / 3600) + 2
    return int(min(MAX_HOURS, max(min_hours, gap)))


def _coords(batch: Sequence[Station]) -> dict[str, str]:
    return {"latitude": ",".join(f"{s.lat:.4f}" for s in batch), "longitude": ",".join(f"{s.lon:.4f}" for s in batch)}


def weather_params(batch: Sequence[Station], days: int) -> dict[str, str]:
    return {**_coords(batch), "hourly": ",".join(ERA5_HOURLY), "past_days": str(days), "forecast_days": "1",
            "timezone": "GMT", "timeformat": "unixtime", "wind_speed_unit": "kmh"}


def aq_params(batch: Sequence[Station], days: int) -> dict[str, str]:
    return {**_coords(batch), "hourly": ",".join(CAMS_HOURLY), "past_days": str(days), "forecast_days": "1",
            "domains": "cams_global", "timezone": "GMT", "timeformat": "unixtime"}


def hourly_rows(body, variables: Sequence[str]) -> list[dict[int, dict[str, float | None]]]:
    """Response nhiều điểm -> [{giờ unix: {biến: giá trị}}] theo thứ tự điểm."""
    out = []
    for item in body if isinstance(body, list) else [body]:
        h = item.get("hourly") or {}
        series: dict[int, dict[str, float | None]] = {}
        for i, t in enumerate(h.get("time") or []):
            vals = {}
            for v in variables:
                x = (h.get(v) or [None] * (i + 1))[i]
                vals[v] = None if x is None or (isinstance(x, float) and math.isnan(x)) else float(x)
            series[int(t)] = vals
        out.append(series)
    return out


def with_aqi(aq: dict[int, dict[str, float | None]]) -> dict[int, float | None]:
    """VN_AQI giờ (NowCast 12 giờ) cho từng giờ của chuỗi bụi."""
    hours = sorted(aq)
    res = {}
    for h in hours:
        back = [aq.get(h - 3600 * k, {}) for k in range(12)]
        res[h] = aqi_hour([b.get("pm2_5") for b in back], [b.get("pm10") for b in back])
    return res


def plan_rows(stations: Sequence[Station], weather: list[dict], aq: list[dict], have: dict[tuple[str, int], tuple],
              start: int, end: int) -> list[dict]:
    """Dòng cần ghi: giờ trong [start, end) mà DB chưa có thời tiết hoặc chưa có bụi."""
    rows = []
    for st, w, a in zip(stations, weather, aq, strict=True):
        aqi = with_aqi(a)
        for h in range(start, end, 3600):
            has_w, has_a = have.get((st.station_id, h), (False, False))
            metrics: dict[str, float | None] = {}
            if not has_w and h in w:
                metrics.update(w[h])
            if not has_a and h in a:
                metrics.update(a[h])
                metrics["aqi"] = aqi.get(h)
            if any(v is not None for v in metrics.values()):
                rows.append({"station_id": st.station_id, "h": h, "metrics": metrics})
    return rows


def upsert_sql() -> tuple[str, list[str]]:
    cols = list(dict.fromkeys(METRIC_TO_COLUMN.values()))
    sql = (f"INSERT INTO observations (station_id, event_time, source, {', '.join(cols)}, qc_flag, ingest_time) "
           f"VALUES ($1, $2, 'open_meteo', {', '.join(f'${i + 3}' for i in range(len(cols)))}, 'ok', now()) "
           f"ON CONFLICT (station_id, event_time, source) DO UPDATE SET "
           + ", ".join(f"{c} = COALESCE(observations.{c}, EXCLUDED.{c})" for c in cols))
    return sql, cols


async def fill_gaps(fetch: Fetch, pool, stations: Sequence[Station], hours: int = 72, batch_size: int = 33,
                    limiter=None, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    end = int(now.timestamp() // 3600 * 3600)                 # không đụng giờ hiện tại (ingestor lấy live)
    start = end - hours * 3600
    hours = min(hours, MAX_HOURS)
    days = min(92, max(1, math.ceil(hours / 24) + 1))
    async with pool.acquire() as conn:
        have = {(r["station_id"], int(r["h"])): (r["w"], r["a"])
                for r in await conn.fetch(SQL_HAVE, datetime.fromtimestamp(start, UTC))}
    missing = sum(1 for st in stations for h in range(start, end, 3600)
                  if not all(have.get((st.station_id, h), (False, False))))
    if not missing:
        return {"missing_hours": 0, "written": 0}
    weather: list[dict] = []
    aq: list[dict] = []
    for i in range(0, len(stations), batch_size):
        batch = stations[i:i + batch_size]
        for url, params, sink, vars_ in ((FORECAST_URL, weather_params(batch, days), weather, ERA5_HOURLY),
                                         (AIR_QUALITY_URL, aq_params(batch, days), aq, CAMS_HOURLY)):
            if limiter:
                limiter.acquire(max(1.0, len(batch) * len(vars_) / 10 * days / 7))
            status, body = await fetch(url, params)
            raise_for_response(status, body)
            got = hourly_rows(body, vars_)
            if len(got) != len(batch):
                raise ValueError(f"API trả {len(got)} điểm, gửi {len(batch)}")
            sink += got
    rows = plan_rows(stations, weather, aq, have, start, end)
    sql, cols = upsert_sql()
    col_of = {m: c for m, c in METRIC_TO_COLUMN.items()}
    args = []
    for r in rows:
        vals = {col_of[m]: v for m, v in r["metrics"].items() if m in col_of}
        args.append((r["station_id"], datetime.fromtimestamp(r["h"], UTC), *[vals.get(c) for c in cols]))
    async with pool.acquire() as conn:
        if args:
            await conn.executemany(sql, args)
        a, b = datetime.fromtimestamp(start - 3600, UTC), datetime.fromtimestamp(end + 3600, UTC)
        for view, pad in (("obs_hourly", timedelta(0)), ("obs_daily", timedelta(days=1))):
            try:
                await conn.execute(f"CALL refresh_continuous_aggregate('{view}', "
                                   f"'{(a - pad).isoformat()}'::timestamptz, '{(b + pad).isoformat()}'::timestamptz)")
            except Exception as e:  # noqa: BLE001
                log.debug("Làm mới %s lỗi: %s", view, e)
    return {"missing_hours": missing, "written": len(args)}
