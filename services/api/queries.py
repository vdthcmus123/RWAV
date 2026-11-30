"""Truy vấn SQL cho API (không phụ thuộc FastAPI để test riêng được).

Quy ước tên biến ở API = tên chuẩn của hệ thống (theo Open-Meteo): temperature_2m, relative_humidity_2m, ...
Ánh xạ sang cột của bảng / continuous aggregate nằm trong các dict bên dưới.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from rwav_common.schemas import METRIC_TO_COLUMN

METRICS = list(METRIC_TO_COLUMN)  # tên chuẩn
COLUMN_TO_METRIC = {v: k for k, v in METRIC_TO_COLUMN.items()}
WEATHER_COLS = ["temperature_2m", "relative_humidity", "precipitation", "wind_speed_10m", "wind_gusts_10m",
                "wind_direction", "surface_pressure"]
AQ_COLS = ["pm2_5", "pm10", "aqi"]

HOURLY_COL = {  # obs_hourly
    "temperature_2m": "temp_avg", "relative_humidity_2m": "rh_avg", "precipitation": "precip_sum",
    "wind_speed_10m": "wind_avg", "wind_gusts_10m": "gust_max", "surface_pressure": "pressure_avg",
    "pm2_5": "pm25_avg", "pm10": "pm10_avg", "aqi": "aqi_max",
}
DAILY_COL = {  # obs_daily
    "temperature_2m": "temp_avg", "relative_humidity_2m": "rh_avg", "precipitation": "precip_sum",
    "wind_gusts_10m": "gust_max", "pm2_5": "pm25_avg", "aqi": "aqi_max",
}
BUCKETS = ("raw", "hour", "day")
MAX_RAW_POINTS = 5000

SQL_STATIONS = """
SELECT station_id, name, province, region, region_code, lat, lon, elevation_m, kind
FROM stations WHERE active ORDER BY region_code, lat DESC
"""

# Thời tiết và bụi thường ở các dòng khác nhau (mốc 15 phút vs 1 giờ) -> lấy bản mới nhất của từng loại
SQL_LATEST = f"""
WITH w AS (
    SELECT DISTINCT ON (station_id) station_id, event_time, qc_flag, {", ".join(WEATHER_COLS)}
    FROM observations
    WHERE source = $1 AND event_time > rwav_now($1) - make_interval(hours => $2) AND temperature_2m IS NOT NULL
    ORDER BY station_id, event_time DESC
), a AS (
    SELECT DISTINCT ON (station_id) station_id, event_time AS aq_time, {", ".join(AQ_COLS)}
    FROM observations
    WHERE source = $1 AND event_time > rwav_now($1) - make_interval(hours => $2)
      AND (pm2_5 IS NOT NULL OR pm10 IS NOT NULL)
    ORDER BY station_id, event_time DESC
), p AS (
    SELECT station_id, sum(precipitation) AS precip_1h
    FROM observations
    WHERE source = $1 AND event_time > rwav_now($1) - interval '1 hour'
    GROUP BY station_id
)
SELECT s.station_id, w.event_time, w.qc_flag, a.aq_time, p.precip_1h,
       {", ".join(f"w.{c}" for c in WEATHER_COLS)}, {", ".join(f"a.{c}" for c in AQ_COLS)}
FROM stations s
LEFT JOIN w ON w.station_id = s.station_id
LEFT JOIN a ON a.station_id = s.station_id
LEFT JOIN p ON p.station_id = s.station_id
WHERE s.active AND (w.station_id IS NOT NULL OR a.station_id IS NOT NULL)
"""

SQL_SUMMARY = """
SELECT source, count(*) AS n, count(DISTINCT station_id) AS stations, max(event_time) AS latest,
       count(*) FILTER (WHERE qc_flag = 'suspect') AS suspect
FROM observations WHERE source <> 'replay' AND event_time > now() - interval '1 hour'
GROUP BY source
UNION ALL
SELECT source, count(*), count(DISTINCT station_id), max(event_time),
       count(*) FILTER (WHERE qc_flag = 'suspect')
FROM observations WHERE source = 'replay' AND event_time > rwav_now('replay') - interval '1 hour'
GROUP BY source
ORDER BY source
"""


def _baseline_join(time_expr: str) -> str:
    """Ghép khí hậu nền theo (tháng, giờ) giờ Việt Nam của mỗi điểm."""
    return f"""
LEFT JOIN climatology c ON c.station_id = $1 AND c.metric = $2
     AND c.month = extract(month FROM {time_expr} AT TIME ZONE 'Asia/Ho_Chi_Minh')::int
     AND c.hour = extract(hour FROM {time_expr} AT TIME ZONE 'Asia/Ho_Chi_Minh')::int"""


def timeseries_sql(metric: str, bucket: str) -> tuple[str, bool]:
    """SQL chuỗi thời gian. Tham số: $1 station_id, $2 metric, $3 source, $4 from, $5 to.
    Trả về (sql, có_baseline)."""
    if metric not in METRIC_TO_COLUMN:
        raise ValueError(f"metric không hợp lệ: {metric}")
    if bucket not in BUCKETS:
        raise ValueError(f"bucket không hợp lệ: {bucket}")
    if bucket == "day":
        col = DAILY_COL.get(metric)
        if col is None:
            raise ValueError(f"{metric} không có trong obs_daily")
        return (f"""SELECT o.bucket AS t, o.{col} AS v, NULL::real AS mean, NULL::real AS std,
                          NULL::real AS p05, NULL::real AS p95, o.n_obs AS n
                   FROM obs_daily o
                   WHERE o.station_id = $1 AND $2::text IS NOT NULL AND o.source = $3
                     AND o.bucket >= $4 AND o.bucket < $5
                   ORDER BY o.bucket""", False)
    has_base = metric not in ("aqi", "wind_direction_10m")
    base_cols = "c.mean, c.std, c.p05, c.p95" if has_base else \
        "NULL::real AS mean, NULL::real AS std, NULL::real AS p05, NULL::real AS p95"
    join = _baseline_join("o.t") if has_base else ""
    if bucket == "hour":
        col = HOURLY_COL.get(metric)
        if col is None:
            raise ValueError(f"{metric} không có trong obs_hourly")
        inner = f"""SELECT bucket AS t, {col} AS v, n_obs AS n FROM obs_hourly
                    WHERE station_id = $1 AND source = $3 AND bucket >= $4 AND bucket < $5"""
    else:
        col = METRIC_TO_COLUMN[metric]
        inner = f"""SELECT event_time AS t, {col} AS v, 1 AS n FROM observations
                    WHERE station_id = $1 AND source = $3 AND event_time >= $4 AND event_time < $5
                      AND {col} IS NOT NULL
                    ORDER BY event_time DESC LIMIT {MAX_RAW_POINTS}"""
    sql = f"""SELECT o.t, o.v, {base_cols}, o.n
              FROM ({inner}) o {join}
              WHERE $2::text IS NOT NULL
              ORDER BY o.t"""
    return sql, has_base


def latest_row_to_json(r: Any) -> dict:
    """Dòng SQL_LATEST -> JSON với tên biến chuẩn."""
    metrics = {}
    for c in WEATHER_COLS + AQ_COLS:
        v = r[c]
        metrics[COLUMN_TO_METRIC[c]] = None if v is None else round(float(v), 2)
    metrics["precip_1h"] = None if r["precip_1h"] is None else round(float(r["precip_1h"]), 2)
    return {
        "station_id": r["station_id"],
        "event_time": _iso(r["event_time"]),
        "aq_time": _iso(r["aq_time"]),
        "qc_flag": r["qc_flag"],
        "metrics": metrics,
    }


def point_to_json(r: Any) -> dict:
    def f(x):
        return None if x is None else round(float(x), 3)

    return {"t": _iso(r["t"]), "v": f(r["v"]), "mean": f(r["mean"]), "std": f(r["std"]), "p05": f(r["p05"]),
            "p95": f(r["p95"]), "n": r["n"]}


def _iso(t: datetime | None) -> str | None:
    return None if t is None else t.isoformat().replace("+00:00", "Z")


# ------------------------------------------------------------------ Tổng quan toàn quốc (Dashboard)
# Một dòng / giờ: thống kê qua mọi điểm của nguồn (từ obs_hourly) cho biểu đồ diễn biến 48 giờ.
SQL_NATIONAL_HOURLY = """
SELECT bucket AS t,
       count(DISTINCT station_id)                    AS stations,
       avg(temp_avg) AS temp_mean, min(temp_min) AS temp_min, max(temp_max) AS temp_max,
       avg(rh_avg)   AS rh_mean,   min(rh_avg)   AS rh_min,   max(rh_avg)   AS rh_max,
       avg(precip_sum) AS precip_mean, max(precip_sum) AS precip_max,
       count(*) FILTER (WHERE precip_sum >= 0.1)     AS precip_stations,
       avg(gust_max) AS gust_mean, max(gust_max) AS gust_max,
       avg(wind_avg) AS wind_mean, max(wind_avg) AS wind_max,
       avg(pressure_avg) AS pres_mean, min(pressure_avg) AS pres_min, max(pressure_avg) AS pres_max,
       avg(pm25_avg) AS pm25_mean, max(pm25_avg) AS pm25_max,
       avg(aqi_max)  AS aqi_mean,  max(aqi_max)  AS aqi_max
FROM obs_hourly
WHERE source = $1 AND bucket >= rwav_now($1) - make_interval(hours => $2)
GROUP BY bucket
ORDER BY bucket
"""


def national_row_to_json(r: Any) -> dict:
    out: dict[str, Any] = {"t": _iso(r["t"]), "stations": r["stations"], "precip_stations": r["precip_stations"]}
    for k in ("temp_mean", "temp_min", "temp_max", "rh_mean", "rh_min", "rh_max", "precip_mean", "precip_max",
              "gust_mean", "gust_max", "wind_mean", "wind_max", "pres_mean", "pres_min", "pres_max", "pm25_mean", "pm25_max", "aqi_mean", "aqi_max"):
        v = r[k]
        out[k] = None if v is None else round(float(v), 2)
    return out


# ------------------------------------------------------------------ Bất thường (tuần 7)
ANOMALY_TYPES = ("spike", "drift", "level_shift", "persistent", "stuck", "unknown")


def anomalies_sql(station: bool, metric: bool, atype: bool) -> str:
    """Danh sách bất thường mới nhất. Tham số: $1 source, $2 hours, $3 limit, rồi tuỳ chọn station/metric/type."""
    where = ["source = $1", "event_time > rwav_now($1) - make_interval(hours => $2)"]
    i = 4
    for flag, col in ((station, "station_id"), (metric, "metric"), (atype, "anomaly_type")):
        if flag:
            where.append(f"{col} = ${i}")
            i += 1
    return f"""SELECT anomaly_id, station_id, source, event_time, metric, value, expected, deviation, score,
                      anomaly_type, detectors
               FROM anomaly_events WHERE {" AND ".join(where)}
               ORDER BY event_time DESC LIMIT $3"""


# Ma trận trạm × giờ cho heatmap: số sự kiện và |độ lệch| lớn nhất
SQL_ANOMALY_HEATMAP = """
SELECT station_id, time_bucket(INTERVAL '1 hour', event_time) AS t,
       count(*) AS n, max(abs(deviation)) AS max_dev, max(score) AS max_score
FROM anomaly_events
WHERE source = $1 AND event_time > rwav_now($1) - make_interval(hours => $2)
GROUP BY 1, 2 ORDER BY 2
"""

SQL_ANOMALY_SUMMARY = """
SELECT metric, anomaly_type, count(*) AS n, count(DISTINCT station_id) AS stations, max(score) AS max_score
FROM anomaly_events
WHERE source = $1 AND event_time > rwav_now($1) - make_interval(hours => $2)
GROUP BY 1, 2 ORDER BY n DESC
"""


def anomaly_row_to_json(r: Any) -> dict:
    import json as _json

    det = r["detectors"]
    if isinstance(det, str):
        det = _json.loads(det)

    def f(x):
        return None if x is None else round(float(x), 3)

    return {"anomaly_id": str(r["anomaly_id"]), "station_id": r["station_id"], "source": r["source"],
            "event_time": _iso(r["event_time"]), "metric": r["metric"], "value": f(r["value"]),
            "expected": f(r["expected"]), "deviation": f(r["deviation"]), "score": f(r["score"]),
            "anomaly_type": r["anomaly_type"], "detectors": det or {}}


# ------------------------------------------------------------------ Cảnh báo (tuần 8)
def alerts_sql(status: str, region: bool) -> str:
    """$1 source, $2 hours (cảnh báo đã kết thúc trong N giờ), $3 limit, [$4 region]."""
    where = ["source = $1"]
    if status == "active":
        where.append("status <> 'resolved' AND $2::int >= 0")   # $2 phải xuất hiện, nếu không PG không suy ra kiểu
    elif status == "resolved":
        where.append("status = 'resolved' AND updated_at > rwav_now($1) - make_interval(hours => $2)")
    else:
        where.append("(status <> 'resolved' OR updated_at > rwav_now($1) - make_interval(hours => $2))")
    if region:
        where.append("region = $4")
    return f"""SELECT * FROM alerts WHERE {" AND ".join(where)}
               ORDER BY (status = 'resolved'), updated_at DESC LIMIT $3"""


SQL_ALERT_ONE = "SELECT * FROM alerts WHERE alert_id = $1"
SQL_ALERT_HISTORY = """SELECT changed_at, old_status, new_status, old_severity, new_severity
                       FROM alert_history WHERE alert_id = $1 ORDER BY changed_at, id"""


def alert_row_to_json(r: Any) -> dict:
    return {"alert_id": str(r["alert_id"]), "source": r["source"], "hazard_type": r["hazard_type"],
            "severity": r["severity"], "status": r["status"], "region": r["region"], "title": r["title"] or "",
            "station_ids": list(r["station_ids"] or []), "started_at": _iso(r["started_at"]),
            "updated_at": _iso(r["updated_at"]), "resolved_at": _iso(r["resolved_at"]),
            "peak_value": None if r["peak_value"] is None else round(float(r["peak_value"]), 2),
            "peak_station_id": r["peak_station_id"], "summary": r["summary"] or ""}


def history_row_to_json(r: Any) -> dict:
    return {"changed_at": _iso(r["changed_at"]), "old_status": r["old_status"], "new_status": r["new_status"],
            "old_severity": r["old_severity"], "new_severity": r["new_severity"]}


# ------------------------------------------------------------------ đánh giá detector (tuần 9)
DETECTOR_ORDER = "array_position(ARRAY['d1','d2','d3','d4','d6','d7','d8','rules','ensemble']::text[], detector)"
SQL_EVAL_OFFLINE = f"""
WITH last AS (
    SELECT run_id FROM detector_evaluations WHERE split IN ('validation', 'test')
    ORDER BY created_at DESC LIMIT 1
)
SELECT run_id, created_at, split, detector, label, metrics::text AS metrics, meta::text AS meta
FROM detector_evaluations WHERE run_id = (SELECT run_id FROM last) ORDER BY split, {DETECTOR_ORDER}
"""
SQL_EVAL_ONLINE = """
SELECT run_id, created_at, detector, label, metrics::text AS metrics, meta::text AS meta
FROM detector_evaluations WHERE split = 'online' ORDER BY created_at DESC LIMIT 1
"""


# ------------------------------------------------------------------ Insight Card (tuần 10)
SQL_INSIGHT_LATEST = """SELECT * FROM insights WHERE alert_id = $1 AND kind = 'alert_card'
                        ORDER BY created_at DESC LIMIT 1"""
SQL_BULLETIN_LATEST = """SELECT * FROM insights WHERE kind = 'daily_bulletin' AND source = $1
                         ORDER BY created_at DESC LIMIT 1"""
SQL_INSIGHTS = """SELECT i.*, a.title AS alert_title_now, a.status AS alert_status_now FROM insights i
                  LEFT JOIN alerts a USING (alert_id)
                  WHERE i.kind = 'alert_card' AND ($1::text IS NULL OR i.source = $1)
                    AND ($2::uuid IS NULL OR i.alert_id = $2)
                  ORDER BY i.created_at DESC LIMIT $3"""


def _js(v: Any) -> Any:
    if v is None or isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return v


def insight_row_to_json(r: Any, with_evidence: bool = True) -> dict:
    keys = set(r.keys())
    out = {"insight_id": str(r["insight_id"]), "alert_id": str(r["alert_id"]) if r["alert_id"] else None,
           "created_at": _iso(r["created_at"]), "content": _js(r["content"]) or {}, "model": r["model"],
           "prompt_version": r["prompt_version"],
           "source": r["source"] if "source" in keys else None,
           "severity": r["severity"] if "severity" in keys else None,
           "mode": r["mode"] if "mode" in keys else None,
           "verified": r["verified"] if "verified" in keys else None,
           "meta": _js(r["meta"]) if "meta" in keys else None}
    if with_evidence:
        ev = _js(r["evidence"]) or []
        for e in ev:                       # chuỗi điểm dài chỉ cần cho LLM, giao diện không hiển thị
            if isinstance(e.get("result"), dict):
                e["result"].pop("points", None)
        out["evidence"] = ev
    return out
