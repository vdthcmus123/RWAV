"""Tuần 6: phần thuần của API (SQL, định dạng JSON, message realtime). Không cần FastAPI/DB."""

import ast
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from rwav_common.schemas import METRICS
from services.api import queries as q
from services.api.live import compact

APP = Path(__file__).resolve().parents[2] / "services" / "api" / "app.py"


def literal_values(name: str) -> list[str]:
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and node.targets[0].id == name:
            return [e.value for e in node.value.slice.elts]
    raise KeyError(name)


def test_api_metric_literal_matches_schema():
    assert set(literal_values("Metric")) == set(METRICS)


def test_api_source_literal_matches_schema():
    from typing import get_args

    from rwav_common.schemas import Source

    assert set(literal_values("Source")) == set(get_args(Source))


@pytest.mark.parametrize("metric", sorted(METRICS))
@pytest.mark.parametrize("bucket", ["raw", "hour"])
def test_timeseries_sql_all_metrics(metric, bucket):
    if bucket == "hour" and metric not in q.HOURLY_COL:
        with pytest.raises(ValueError):
            q.timeseries_sql(metric, bucket)
        return
    sql, base = q.timeseries_sql(metric, bucket)
    for p in ("$1", "$2", "$3", "$4", "$5"):
        assert p in sql
    assert base == (metric not in ("aqi", "wind_direction_10m"))
    if base:
        assert "Asia/Ho_Chi_Minh" in sql


def test_timeseries_sql_rejects_bad_input():
    with pytest.raises(ValueError):
        q.timeseries_sql("temp; DROP TABLE x", "hour")
    with pytest.raises(ValueError):
        q.timeseries_sql("temperature_2m", "week")
    assert q.timeseries_sql("temperature_2m", "day")[1] is False


def test_latest_row_to_json_maps_columns():
    row = {c: None for c in q.WEATHER_COLS + q.AQ_COLS}
    row.update(station_id="VN-HN-001", event_time=datetime(2026, 11, 9, 14, tzinfo=UTC), aq_time=None, qc_flag="ok",
               precip_1h=0.6, temperature_2m=20.123, relative_humidity=70.0, aqi=90.0)
    j = q.latest_row_to_json(row)
    assert j["event_time"] == "2026-11-09T14:00:00Z" and j["aq_time"] is None
    assert j["metrics"]["temperature_2m"] == 20.12 and j["metrics"]["relative_humidity_2m"] == 70.0
    assert j["metrics"]["precip_1h"] == 0.6 and j["metrics"]["aqi"] == 90.0 and j["metrics"]["pm2_5"] is None
    json.dumps(j)


def test_compact_observation_message():
    payload = {"station_id": "VN-HN-001", "source": "simulator", "event_time": "2026-11-09T14:00:00Z",
               "metrics": {"temperature_2m": 20.0, "pm2_5": None}, "qc_flag": "suspect",
               "qc_reasons": ["spike:temperature_2m"], "lat": 21.0, "ingest_time": "x"}
    m = compact("clean.observations", payload)
    assert m["type"] == "observation" and m["ts"].endswith("Z")
    assert m["data"]["metrics"] == {"temperature_2m": 20.0}
    assert m["data"]["qc_reasons"] == ["spike:temperature_2m"] and "lat" not in m["data"]


# ------------------------------------------------------------------ tuần 7: bất thường
def test_anomalies_sql_params_numbering():
    sql = q.anomalies_sql(True, False, True)
    assert "station_id = $4" in sql and "anomaly_type = $5" in sql and "metric =" not in sql
    assert "LIMIT $3" in sql
    assert "$4" not in q.anomalies_sql(False, False, False)


def test_anomaly_row_to_json_parses_detectors():
    import uuid

    row = {"anomaly_id": uuid.uuid4(), "station_id": "VN-HN-001", "source": "simulator",
           "event_time": datetime(2026, 11, 10, 1, 0, tzinfo=UTC), "metric": "temperature_2m", "value": 38.5,
           "expected": 32.0, "deviation": 4.333333, "score": 4.333333, "anomaly_type": "spike",
           "detectors": '{"d2_z": 4.333}'}
    out = q.anomaly_row_to_json(row)
    assert out["detectors"] == {"d2_z": 4.333} and out["deviation"] == 4.333
    assert out["event_time"] == "2026-11-10T01:00:00Z"


def test_compact_anomaly_message():
    msg = compact("anomalies", {"anomaly_id": "x", "station_id": "VN-HN-001", "source": "simulator", "metric": "pm2_5",
                                "value": 160, "trace_id": "t"})
    assert msg["type"] == "anomaly" and msg["data"]["source"] == "simulator" and "trace_id" not in msg["data"]


def test_api_anomaly_type_literal_matches_schema():
    from typing import get_args

    from rwav_common.schemas import AnomalyType

    assert set(literal_values("AnomalyType")) == set(get_args(AnomalyType))


# ------------------------------------------------------------------ tuần 8: cảnh báo
def test_alerts_sql_status_filters():
    assert "status <> 'resolved'" in q.alerts_sql("active", False)
    # mọi tham số $1..$3 phải xuất hiện: asyncpg/PG báo lỗi khi không suy ra được kiểu của tham số không dùng
    for st in ("active", "resolved", "all"):
        assert all(f"${i}" in q.alerts_sql(st, False) for i in (1, 2, 3)), st
    assert "status = 'resolved' AND updated_at > rwav_now($1)" in q.alerts_sql("resolved", False)
    assert "region = $4" in q.alerts_sql("all", True)


def test_alert_row_to_json():
    import uuid

    r = {"alert_id": uuid.uuid4(), "source": "replay", "hazard_type": "heat", "severity": "medium",
         "status": "escalated", "region": "dbbb", "title": "Nắng nóng gay gắt", "station_ids": ["VN-HN-001"],
         "started_at": datetime(2026, 11, 10, 5, tzinfo=UTC), "updated_at": datetime(2026, 11, 10, 6, tzinfo=UTC),
         "resolved_at": None, "peak_value": 37.2000007, "peak_station_id": "VN-HN-001", "summary": "x"}
    out = q.alert_row_to_json(r)
    assert out["peak_value"] == 37.2 and out["resolved_at"] is None and out["station_ids"] == ["VN-HN-001"]


def test_compact_alert_drops_trace():
    msg = compact("alerts", {"alert_id": "a", "status": "open", "trace_id": "t"})
    assert msg["type"] == "alert" and msg["data"] == {"alert_id": "a", "status": "open"}
