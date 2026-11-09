"""Tuần 5: VN_AQI (NowCast) và qc-processor."""

from datetime import UTC, datetime, timedelta

import pytest

from rwav_common.schemas import Observation
from rwav_common.stations import load_stations
from rwav_common.vn_aqi import HourlyBuckets, aqi_hour, level, nowcast, sub_index
from services.qc_processor.rules import QualityControl, haversine_km, neighbor_map
from services.simulator.model import Simulator

STATIONS = load_stations()
T0 = datetime(2026, 11, 9, 6, 0, tzinfo=UTC)


# ================================================================== VN_AQI
def test_sub_index_example_from_decision_1459():
    assert sub_index(20.3, "pm2_5") == 41          # ví dụ trong QĐ 1459: NowCast 20,3 -> AQI 41
    assert sub_index(50, "pm2_5") == 100 and sub_index(600, "pm2_5") == 500
    assert sub_index(150, "pm10") == 100 and sub_index(None, "pm10") is None


def test_nowcast_constant_and_rules():
    assert nowcast([30.0] * 12) == pytest.approx(30.0)
    assert nowcast([30.0, None, None] + [30.0] * 9) is None   # cần ≥ 2/3 trong c1..c3
    assert nowcast([30.0, None, 30.0]) == pytest.approx(30.0)


def test_nowcast_weights_recent_hours_more():
    rising = [100, 80, 60, 40, 20, 10, 10, 10, 10, 10, 10, 10]   # w* = 0,1 -> w = 0,5
    nc = nowcast(rising)
    expected = sum(0.5 ** i * c for i, c in enumerate(rising)) / sum(0.5 ** i for i in range(12))
    assert nc == pytest.approx(expected) and nc > sum(rising) / 12
    mild = [30, 28, 26] + [25] * 9                               # w* = 25/30 > 0,5 -> w = w*
    w = 25 / 30
    assert nowcast(mild) == pytest.approx(sum(w ** i * c for i, c in enumerate(mild)) / sum(w ** i for i in range(12)))


def test_aqi_hour_max_of_pollutants_and_levels():
    assert aqi_hour([20.3] * 12, [40.0] * 12) == 41
    assert aqi_hour([20.0] * 12, [200.0] * 12) == 125
    assert level(41)[0] == "Tốt" and level(151)[0] == "Xấu" and level(450)[0] == "Nguy hại"


def test_hourly_buckets_average_and_window():
    b = HourlyBuckets()
    base = T0.timestamp()
    for k in range(6):                       # 6 mẫu trong cùng một giờ
        b.add(base + k * 600, 10.0 * k)
    b.add(base - 3600, 99.0)                 # giờ trước
    s = b.series(base + 1800)
    assert s[0] == pytest.approx(25.0) and s[1] == 99.0 and s[2] is None and len(s) == 12


# ================================================================== QC
def obs(sid="VN-HN-001", t=T0, src="open_meteo", **m):
    st = next(s for s in STATIONS if s.station_id == sid)
    return Observation(station_id=sid, source=src, event_time=t, lat=st.lat, lon=st.lon, metrics=m)


def test_neighbors_are_close():
    nb = neighbor_map(STATIONS)
    hn = next(s for s in STATIONS if s.station_id == "VN-HN-001")
    assert 3 <= len(nb["VN-HN-001"]) <= 6
    for sid in nb["VN-HN-001"]:
        o = next(s for s in STATIONS if s.station_id == sid)
        assert haversine_km(hn.lat, hn.lon, o.lat, o.lon) <= 150


def test_ok_record():
    r = QualityControl(STATIONS).check(obs(temperature_2m=25.0, relative_humidity_2m=70.0), T0)
    assert r.flag == "ok" and r.obs.qc_flag == "ok" and r.reasons == []


def test_range_nulls_value_and_flags():
    r = QualityControl(STATIONS).check(obs(temperature_2m=85.0, relative_humidity_2m=70.0), T0)
    assert r.flag == "suspect" and "range:temperature_2m" in r.reasons
    assert r.obs.metrics["temperature_2m"] is None and r.obs.metrics["relative_humidity_2m"] == 70.0


def test_all_invalid_is_bad_and_future_is_bad():
    qc = QualityControl(STATIONS)
    assert qc.check(obs(temperature_2m=-40.0), T0).flag == "bad"
    assert qc.check(obs(t=T0 + timedelta(hours=1), temperature_2m=20.0), T0).flag == "bad"


def test_duplicate_skipped_but_weather_and_aq_same_time_are_not_duplicates():
    qc = QualityControl(STATIONS)
    assert qc.check(obs(temperature_2m=25.0), T0).flag == "ok"
    assert qc.check(obs(pm2_5=30.0), T0).flag == "ok"
    assert qc.check(obs(temperature_2m=25.0), T0).duplicate


def test_spike_depends_on_time_gap():
    qc = QualityControl(STATIONS)
    later = T0 + timedelta(hours=2)
    qc.check(obs(temperature_2m=25.0), T0)
    assert "spike:temperature_2m" in qc.check(obs(t=T0 + timedelta(minutes=10), temperature_2m=33.0), later).reasons
    qc2 = QualityControl(STATIONS)
    qc2.check(obs(temperature_2m=25.0), T0)
    # 6°C trong 1 giờ: cho phép 3 + 4·1 = 7 -> không phải spike
    assert qc2.check(obs(t=T0 + timedelta(hours=1), temperature_2m=31.0), later).reasons == []


def test_stuck_after_six_hours():
    qc = QualityControl(STATIONS)
    flagged = []
    for k in range(30):  # 15 phút/lần, độ ẩm y hệt
        r = qc.check(obs(t=T0 + timedelta(minutes=15 * k), relative_humidity_2m=81.2), T0 + timedelta(days=1))
        flagged.append("stuck:relative_humidity_2m" in r.reasons)
    assert not any(flagged[:24]) and all(flagged[24:])   # ≥ 6 giờ kể từ lần đầu


def test_spatial_temperature_with_elevation_adjustment():
    qc = QualityControl(STATIONS)
    nb = qc.neighbors["VN-HN-001"]
    me = qc.meta["VN-HN-001"]
    for sid in nb:  # lân cận: 25°C quy về mực của Hà Nội
        e = qc.meta[sid].elevation_m or 0
        qc.check(obs(sid, temperature_2m=25.0 - 0.0065 * (e - (me.elevation_m or 0))), T0)
    assert qc.check(obs(temperature_2m=27.0), T0).reasons == []
    qc.seen.clear()
    assert "spatial:temperature_2m" in qc.check(obs(t=T0 + timedelta(minutes=1), temperature_2m=38.0), T0).reasons


def test_spatial_pm_only_flags_high_side():
    qc = QualityControl(STATIONS)
    for sid in qc.neighbors["VN-HN-001"]:
        qc.check(obs(sid, pm2_5=60.0), T0)
    assert qc.check(obs(pm2_5=8.0), T0).reasons == []                       # sạch hơn lân cận: bình thường
    qc.seen.clear()
    assert "spatial:pm2_5" in qc.check(obs(t=T0 + timedelta(minutes=1), pm2_5=400.0), T0).reasons


def test_aqi_attached_after_two_hours():
    qc = QualityControl(STATIONS)
    r1 = qc.check(obs(pm2_5=20.3, pm10=30.0), T0)
    assert "aqi" not in r1.obs.metrics                       # mới 1 giờ -> chưa đủ 2/3
    r2 = qc.check(obs(t=T0 + timedelta(hours=1), pm2_5=20.3, pm10=30.0), T0 + timedelta(hours=1))
    assert r2.obs.metrics["aqi"] == 41.0


def test_seed_from_history_gives_aqi_immediately():
    qc = QualityControl(STATIONS)
    h = int(T0.timestamp() // 3600)
    qc.seed_pm_hour("VN-HN-001", "open_meteo", "pm2_5", h - 1, 20.3, 1)
    r = qc.check(obs(pm2_5=20.3), T0)
    assert r.obs.metrics["aqi"] == 41.0


# ================================================================== mô phỏng end-to-end
def test_simulator_stream_low_false_positive_and_catches_injected_faults():
    sim = Simulator(STATIONS, interval_s=60, seed=11)
    qc = QualityControl(STATIONS)
    flags = {"ok": 0, "suspect": 0}
    caught = {}
    for k in range(120):  # 2 giờ dữ liệu, mỗi phút
        now = T0 + timedelta(minutes=k)
        weather, aq = sim.step(now)
        for o in weather + aq:
            m = dict(o.metrics)
            fault = None
            if o.station_id == "VN-DN-001" and "temperature_2m" in m and k == 60:
                m["temperature_2m"] += 15; fault = "spike"                       # noqa: E702
            if o.station_id == "VN-HUE-001" and "relative_humidity_2m" in m and k == 70:
                m["relative_humidity_2m"] = 140; fault = "range"                 # noqa: E702
            if o.station_id == "VN-HCM-001" and "pm2_5" in m and k == 80:
                m["pm2_5"] = m["pm2_5"] * 12; m["pm10"] = m["pm2_5"] * 1.2; fault = "spatial"  # noqa: E702
            r = qc.check(o.model_copy(update={"metrics": m}), now)
            if fault:
                caught[fault] = r.reasons
            else:
                flags[r.flag] += 1
    fp = flags["suspect"] / (flags["ok"] + flags["suspect"])
    assert fp < 0.005, f"tỉ lệ báo nhầm {fp:.2%}"
    assert any(x.startswith("spike") for x in caught["spike"])
    assert "range:relative_humidity_2m" in caught["range"]
    assert any(x.startswith("spatial:pm2_5") or x.startswith("spike:pm2_5") for x in caught["spatial"])
