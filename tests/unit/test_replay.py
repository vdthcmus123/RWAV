"""Tuần 12: replayer, đồng hồ nguồn, reset trạng thái, giám sát pipeline, bơm theo lệnh."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rwav_common.clock import CLOCK_DDL, drop_source_keys, reset_request
from rwav_common.schemas import Observation
from rwav_common.stations import load_stations
from services.api import monitor as mon
from services.replayer.events import ReplayEvent, available_stations, load_events, parse_vn

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------- sự kiện
def test_events_config_parses_vn_time_and_windows():
    evs = load_events(ROOT / "config" / "replay_events.yaml")
    assert {"yagi", "heat_2023", "cold_2016", "pm_2024"} <= set(evs)
    y = evs["yagi"]
    assert y.start == datetime(2024, 9, 6, 0, 0, tzinfo=UTC)          # 07:00 giờ VN
    assert y.hours == 72 and y.first_hour == y.start - timedelta(hours=24) and y.years() == [2024]
    ids = {s.station_id for s in load_stations()}
    for e in evs.values():
        assert e.focus and set(e.focus) <= ids, e.id
        assert e.metric in {"temperature_2m", "wind_gusts_10m", "pm2_5", "precipitation"}
    assert parse_vn("2016-01-01T03:00") == datetime(2015, 12, 31, 20, 0, tzinfo=UTC)
    cross = ReplayEvent("x", "x", parse_vn("2024-01-01T07:00"), parse_vn("2024-01-02T07:00"), warmup_hours=24)
    assert cross.years() == [2023, 2024]


def test_available_stations_needs_every_year(tmp_path):
    ev = ReplayEvent("x", "x", parse_vn("2024-01-01T07:00"), parse_vn("2024-01-02T07:00"), warmup_hours=24)
    for sid, years in {"VN-HN-001": (2023, 2024), "VN-HP-001": (2024,)}.items():
        for y in years:
            p = tmp_path / "era5" / sid / f"{y}.parquet"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"")
    assert available_stations(ev, tmp_path, ["VN-HN-001", "VN-HP-001", "VN-DN-001"]) == ["VN-HN-001"]


def test_load_frames_from_parquet(tmp_path):
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    from services.replayer.events import load_frames

    idx = pd.date_range("2024-09-05T00:00Z", "2024-09-09T23:00Z", freq="h", name="time")
    w = pd.DataFrame({"temperature_2m": 27.0, "wind_gusts_10m": range(len(idx)), "precipitation": float("nan")},
                     index=idx)
    a = pd.DataFrame({"pm2_5": 20.0, "pm10": 30.0}, index=idx)
    for kind, df in (("era5", w), ("cams", a)):
        p = tmp_path / kind / "VN-HN-001" / "2024.parquet"
        p.parent.mkdir(parents=True)
        df.to_parquet(p)
    ev = ReplayEvent("x", "x", parse_vn("2024-09-06T07:00"), parse_vn("2024-09-07T07:00"), warmup_hours=2)
    frames = load_frames(ev, tmp_path, ["VN-HN-001"])
    assert len(frames) == 26 and frames[0][0] == ev.first_hour
    wx, aq = frames[2][1]["VN-HN-001"]
    assert wx["temperature_2m"] == 27.0 and wx["precipitation"] is None and aq == {"pm2_5": 20.0, "pm10": 30.0}
    assert wx["wind_gusts_10m"] == float((ev.start - idx[0].to_pydatetime()).total_seconds() // 3600)


def test_replayer_observations_keep_historical_time():
    from services.replayer.main import Replayer, clamp_speed

    r = Replayer()
    ev = r.events["yagi"]
    t = ev.start
    out = list(r.observations(t, {"VN-QNH-001": ({"wind_gusts_10m": 108.0, "temperature_2m": None}, {}),
                                  "VN-HP-001": ({}, {"pm2_5": 12.0})}, ev))
    assert [str(tp) for tp, _ in out] == ["raw.weather", "raw.aqi"]
    o = out[0][1]
    assert isinstance(o, Observation) and o.source == "replay" and o.event_time == t
    assert o.trace_id.startswith("replay-yagi")
    assert clamp_speed(0) == 360 and clamp_speed(99999) == 7200


# ---------------------------------------------------------------- đồng hồ & reset
def test_clock_helpers():
    assert any("rwav_now" in d for d in CLOCK_DDL)
    assert reset_request(json.dumps({"type": "source.reset", "source": "replay"})) == "replay"
    assert reset_request(b'{"type": "bulletin.generate"}') is None and reset_request(b"not json") is None
    d = {("VN-HN-001", "replay", "t"): 1, ("VN-HN-001", "open_meteo", "t"): 2, "x": 3}
    assert drop_source_keys(d, "replay") == 1 and set(d) == {("VN-HN-001", "open_meteo", "t"), "x"}


def test_reset_source_qc_alert_anomaly():
    from services.alert_manager.engine import AlertEngine, load_rules
    from services.anomaly_processor.detectors import AnomalyEngine, Climatology
    from services.qc_processor.rules import QualityControl

    t = datetime(2024, 9, 7, 3, tzinfo=UTC)
    o = Observation(station_id="VN-HN-001", source="replay", event_time=t, lat=21.0, lon=105.8,
                    metrics={"temperature_2m": 30.0})
    qc = QualityControl(load_stations())
    assert qc.check(o, t).flag == "ok" and qc.check(o, t).duplicate
    assert qc.reset_source("replay") > 0
    assert not qc.check(o, t).duplicate                       # phát lại từ đầu: không bị coi là trùng

    e = AlertEngine(load_rules(ROOT / "config" / "hazard_rules.yaml"), {"VN-HN-001": "dbbb"})
    a, _ = e.update("replay", "temperature_2m", "VN-HN-001", 38.0, t)
    e.update("open_meteo", "temperature_2m", "VN-HN-001", 38.0, t)
    assert a and len(e.groups) == 2
    assert e.reset_source("replay") >= 2 and [k[0] for k in e.groups] == ["open_meteo"]

    ae = AnomalyEngine(Climatology())
    ae.process(o)
    assert ae.reset_source("replay") >= 0 and not any("replay" in k for k in ae.state)


# ---------------------------------------------------------------- giám sát
def test_monitor_rates_lag_quantiles_snapshot():
    prev = mon.Sample(100.0, {"raw.weather": 1000, "dlq": 5})
    cur = mon.Sample(110.0, {"raw.weather": 1132, "dlq": 6},
                     {"qc-processor": {"state": "Stable", "members": 1, "lag": {"raw.weather": 7}}})
    assert mon.rates(prev, cur) == {"raw.weather": 13.2, "dlq": 0.1}
    assert mon.rates(None, cur)["raw.weather"] is None
    end = {("raw.weather", 0): 50, ("raw.weather", 1): 40, ("raw.aqi", 0): 9}
    assert mon.group_lag(end, {("raw.weather", 0): 45, ("raw.weather", 1): -1, ("raw.aqi", 0): 9}) == \
        {"raw.weather": 5, "raw.aqi": 0}
    assert mon.group_lag(end, {("raw.weather", 0): 1, ("raw.aqi", 0): 2}, {"raw.aqi"}) == {"raw.aqi": 7}
    assert mon.quantile([1, 2, 3, 4], 0.5) == 2.5 and mon.quantile([], 0.5) is None
    mon.LATENCY.clear()
    now = datetime.now(UTC)
    for s in (0.2, 0.4, 3.0):
        mon.record_latency({"ingest_time": (now - timedelta(seconds=s)).isoformat(), "source": "replay"}, now)
    mon.record_latency({"source": "x"})                      # thiếu ingest_time: bỏ qua
    st = mon.latency_stats(now=time.time())
    assert st["n"] == 3 and st["p50"] == pytest.approx(0.4, abs=1e-3) and st["by_source"]["replay"]["n"] == 3
    hist: list = []
    snap = mon.snapshot(prev, cur, hist)
    assert snap["available"] and snap["groups"][0]["lag_total"] == 7 and len(hist) == 1
    assert snap["dlq_ratio"] == pytest.approx(0.1 / 13.2, abs=1e-4)
    text = mon.prometheus_text(snap, {"alerts_open": {"replay": 2}},
                               {"llm_calls": 3, "llm_tokens": 900, "ws_clients": 1})
    assert 'rwav_topic_rate{topic="raw.weather"} 13.2' in text
    assert 'rwav_consumer_lag{group="qc-processor",topic="raw.weather"} 7' in text
    assert 'rwav_alerts_open{source="replay"} 2' in text and "rwav_llm_calls_total 3" in text
    assert "# TYPE rwav_e2e_latency_seconds summary" in text
    assert "rwav_topic_rate" not in mon.prometheus_text({"available": False}, {}, {})


def test_simulator_inject_on_demand():
    from services.simulator.scenarios import Injector

    inj = Injector(["VN-HN-001"], 0, 10, seed=1)
    t = datetime(2026, 6, 10, tzinfo=UTC)
    a = inj.add("VN-HN-001", "pm2_5", "level_shift", t, magnitude=-4)
    assert a.magnitude == 4 and a.end == t + timedelta(minutes=60)          # PM2.5 chỉ bơm phía cao
    b = inj.add("VN-HN-001", "pm2_5", "stuck", t)
    assert b.magnitude == 0 and len(inj.active) == 1 and len(inj.take_created()) == 2
    with pytest.raises(ValueError):
        inj.add("VN-HN-001", "aqi", "spike", t)
