"""Tuần 7: detector D1, D2, D3, D8 và AnomalyEngine (không cần Kafka/DB)."""

from datetime import UTC, datetime, timedelta

import pytest

from rwav_common.schemas import AnomalyEvent, Observation
from services.anomaly_processor.detectors import (
    AnomalyEngine,
    Climatology,
    ClimStats,
    Config,
    evaluate,
)

T0 = datetime(2026, 6, 10, 7, 0, tzinfo=UTC)  # 14:00 giờ VN, tháng 6
SID = "VN-HN-001"


def clim_for(metric="temperature_2m", mean=32.0, std=1.5, p01=28.5, p50=32.0, p99=35.5, n=900, hours=range(24)):
    table = {}
    for h in hours:
        table[(SID, metric, 6, h)] = ClimStats(mean, std, p01, p50, p99, n)
    return Climatology(table)


def obs(t, source="simulator", qc_reasons=(), **metrics):
    return Observation(station_id=SID, source=source, event_time=t, lat=21.03, lon=105.85, metrics=metrics,
                       qc_flag="suspect" if qc_reasons else "ok", qc_reasons=list(qc_reasons))


# ------------------------------------------------------------------ từng detector
def test_d2_d3_values():
    c = ClimStats(32.0, 1.5, 28.5, 32.0, 35.5, 900)
    d = evaluate("temperature_2m", 37.0, c, Config())
    assert d.z == pytest.approx(10 / 3)
    assert d.d3 == pytest.approx((37.0 - 35.5) / 3.5)
    assert d.d1 is None
    cold = evaluate("temperature_2m", 27.0, c, Config())
    assert cold.z == pytest.approx(-10 / 3) and cold.d3 > 0


def test_d1_without_climatology():
    d = evaluate("wind_gusts_10m", 75.0, None, Config())
    assert d.d1 == pytest.approx(75 / 62) and d.z is None
    assert evaluate("temperature_2m", 2.0, None, Config()).d1 > 1  # lạnh dưới ngưỡng 4 °C


def test_std_floor_and_min_samples():
    tiny = ClimStats(25.0, 0.05, 24.9, 25.0, 25.1, 900)
    assert evaluate("temperature_2m", 26.0, tiny, Config()).z == pytest.approx(1.0 / 0.8)  # sàn 0,8 °C
    few = ClimStats(25.0, 1.0, 23.0, 25.0, 27.0, 5)
    assert evaluate("temperature_2m", 40.0, few, Config()).z is None  # ô khí hậu nền quá ít mẫu


def test_high_side_only_metrics():
    c = ClimStats(30.0, 10.0, 5.0, 25.0, 80.0, 900)
    assert evaluate("pm2_5", 0.0, c, Config()).z == 0.0  # bụi thấp bất thường không phải "bất thường xấu"


# ------------------------------------------------------------------ engine
def test_normal_value_no_event():
    eng = AnomalyEngine(clim_for())
    assert eng.process(obs(T0, temperature_2m=33.0)) == []


def test_spike_event_fields_and_idempotent_id():
    eng = AnomalyEngine(clim_for())
    [ev] = eng.process(obs(T0, temperature_2m=38.5))
    assert isinstance(ev, AnomalyEvent)
    assert ev.anomaly_type == "spike" and ev.source == "simulator" and ev.metric == "temperature_2m"
    assert ev.expected == 32.0 and ev.deviation == pytest.approx(4.333, abs=1e-3)
    assert {"d2_z", "d3_excess"} <= set(ev.detectors)
    again = AnomalyEngine(clim_for()).process(obs(T0, temperature_2m=38.5))[0]
    assert again.anomaly_id == ev.anomaly_id  # cùng bản ghi -> cùng id -> DB không trùng


def test_d2_alone_below_strong_is_not_enough():
    # z = 3.2 nhưng chưa vượt p99 (p99 đặt cao) -> D2 không có D3 đồng ý, |z| < 4 -> không phát
    eng = AnomalyEngine(clim_for(p99=40.0))
    assert eng.process(obs(T0, temperature_2m=36.8)) == []


def test_qc_suspect_metric_is_skipped():
    eng = AnomalyEngine(clim_for())
    assert eng.process(obs(T0, qc_reasons=["spike:temperature_2m"], temperature_2m=45.0)) == []


def test_cooldown_and_escalation():
    eng = AnomalyEngine(clim_for(), Config(cooldown=timedelta(hours=1)))
    assert len(eng.process(obs(T0, temperature_2m=38.5))) == 1
    assert eng.process(obs(T0 + timedelta(minutes=10), temperature_2m=38.6)) == []      # trong cooldown
    ev = eng.process(obs(T0 + timedelta(minutes=20), temperature_2m=40.5))               # mạnh hơn ≥ 1 z
    assert len(ev) == 1 and ev[0].anomaly_type == "level_shift"                          # bản ghi thứ 3 liên tiếp
    assert len(eng.process(obs(T0 + timedelta(minutes=90), temperature_2m=38.5))) == 1   # hết cooldown


def test_persistent_after_n_hours():
    cfg = Config(persist_hours=6)
    eng = AnomalyEngine(clim_for(p99=40.0), cfg)  # p99 cao: z ≈ 2,3 không thành điểm bất thường
    events = []
    for i in range(8 * 4):  # 8 giờ, 15 phút / bản ghi
        events += eng.process(obs(T0 + timedelta(minutes=15 * i), temperature_2m=35.5))
    pers = [e for e in events if e.anomaly_type == "persistent"]
    assert len(pers) == 1
    assert pers[0].detectors["d8_hours"] == 6
    assert pers[0].event_time == T0 + timedelta(hours=5)  # giờ thứ 6 (đang gom) đã vượt


def test_persistent_reset_by_normal_hour_and_sources_separate():
    eng = AnomalyEngine(clim_for(p99=40.0), Config(persist_hours=3))
    for i in range(2):
        assert eng.process(obs(T0 + timedelta(hours=i), temperature_2m=35.5)) == []
    eng.process(obs(T0 + timedelta(hours=2), temperature_2m=32.0))  # giờ bình thường cắt chuỗi
    out = []
    for i in range(3, 5):
        out += eng.process(obs(T0 + timedelta(hours=i), temperature_2m=35.5))
    assert out == []
    # nguồn khác giữ trạng thái riêng
    assert eng.process(obs(T0, source="open_meteo", temperature_2m=33.0)) == []


def test_persistent_needs_consecutive_hours_no_gap():
    eng = AnomalyEngine(clim_for(p99=40.0), Config(persist_hours=3))
    out = []
    for h in (0, 1, 3, 4):  # thiếu giờ 2
        out += eng.process(obs(T0 + timedelta(hours=h), temperature_2m=35.5))
    assert out == []


def test_d1_event_without_climatology():
    eng = AnomalyEngine(Climatology())
    [ev] = eng.process(obs(T0, wind_gusts_10m=80.0, temperature_2m=30.0))
    assert ev.metric == "wind_gusts_10m" and ev.detectors == {"d1_ratio": pytest.approx(80 / 62, abs=1e-3)}
    assert ev.deviation > 1


def test_climatology_from_rows_uses_vn_local_time():
    rows = [{"station_id": SID, "metric": "temperature_2m", "month": 6, "hour": 14, "mean": 32.0, "std": 1.5,
             "p01": 28.0, "p50": 32.0, "p99": 36.0, "n_samples": 900},
            {"station_id": SID, "metric": "wind_direction_10m", "month": 6, "hour": 14, "mean": 1, "std": 1,
             "p01": 0, "p50": 1, "p99": 2, "n_samples": 900}]
    c = Climatology.from_rows(rows)
    assert len(c) == 1
    assert c.get(SID, "temperature_2m", T0).mean == 32.0           # 07:00 UTC = 14:00 VN
    assert c.get(SID, "temperature_2m", T0 + timedelta(hours=1)) is None


def test_skewed_metric_needs_two_consecutive():
    c = clim_for(metric="pm2_5", mean=30.0, std=12.0, p01=8.0, p50=26.0, p99=75.0)
    eng = AnomalyEngine(c)
    assert eng.process(obs(T0, pm2_5=90.0)) == []                               # 1 lần: chưa đủ
    [ev] = eng.process(obs(T0 + timedelta(minutes=15), pm2_5=95.0))            # lặp lại: phát
    assert ev.metric == "pm2_5" and ev.anomaly_type == "spike"
    assert AnomalyEngine(c).process(obs(T0, pm2_5=160.0))[0].detectors["d1_ratio"] > 1  # vượt D1: phát ngay
