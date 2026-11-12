"""Tuần 8: luật hazard và máy trạng thái cảnh báo (không cần Kafka/DB)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from services.alert_manager.engine import AlertEngine, load_rules
from services.alert_manager.notify import format_message

ROOT = Path(__file__).resolve().parents[2]
RULES = load_rules(ROOT / "config" / "hazard_rules.yaml")
REGION = {"VN-HN-001": "dbbb", "VN-HN-101": "dbbb", "VN-HP-001": "dbbb", "VN-BN-001": "dbbb", "VN-HY-001": "dbbb",
          "VN-HCM-001": "nb"}
T0 = datetime(2026, 6, 10, 5, 0, tzinfo=UTC)


def eng():
    return AlertEngine(RULES, REGION, {"VN-HN-001": "Hà Nội"}, {"dbbb": "Đồng bằng Bắc Bộ", "nb": "Nam Bộ"})


def temp(e, sid, v, minutes, src="open_meteo"):
    return e.update(src, "temperature_2m", sid, v, T0 + timedelta(minutes=minutes))


def test_rules_file_loads_all_hazards():
    assert set(RULES.hazards) == {"heat", "cold", "heavy_rain", "strong_wind", "air_quality", "anomaly"}
    heat = RULES.hazards["heat"]
    assert [lv.threshold for lv in heat.levels] == [35, 37, 39]
    assert heat.level_of(34.9) is None and heat.level_of(37) == 1 and heat.level_of(41) == 2
    cold = RULES.hazards["cold"]
    assert cold.level_of(14) == 0 and cold.level_of(12.5) == 1 and cold.level_of(15.5) is None
    assert RULES.hazards["air_quality"].level_of(301) == 2


def test_full_lifecycle_open_escalate_resolve_with_hysteresis():
    e = eng()
    assert temp(e, "VN-HN-001", 33.0, 0) == ([], [])
    alerts, notes = temp(e, "VN-HN-001", 35.4, 15)
    assert alerts[0].status == "open" and alerts[0].severity == "low" and alerts[0].title == "Nắng nóng"
    assert notes[0].reason == "open"
    alerts, notes = temp(e, "VN-HN-001", 37.2, 30)
    assert alerts[0].status == "escalated" and alerts[0].severity == "medium" and notes[0].reason == "escalated"
    aid = alerts[0].alert_id
    # trong biên hysteresis (34–35 °C) -> vẫn mở; dưới 34 °C nhưng chưa đủ 2 giờ -> vẫn mở
    temp(e, "VN-HN-001", 34.5, 60)
    assert e.groups
    for m in range(90, 200, 15):
        alerts, notes = temp(e, "VN-HN-001", 33.0, m)
        assert all(a.status != "resolved" for a in alerts)
    alerts, notes = temp(e, "VN-HN-001", 33.0, 210)  # 90 -> 210 phút: đủ 2 giờ liên tục dưới 34 °C
    assert alerts[0].status == "resolved" and alerts[0].alert_id == aid and notes[0].reason == "resolved"
    assert alerts[0].severity == "medium"  # mức không giảm trong vòng đời
    assert alerts[0].resolved_at == T0 + timedelta(minutes=210)


def test_hysteresis_band_resets_clear_timer():
    e = eng()
    temp(e, "VN-HN-001", 36.0, 0)
    temp(e, "VN-HN-001", 33.0, 10)
    temp(e, "VN-HN-001", 34.5, 100)            # quay lại biên -> đếm lại
    alerts, _ = temp(e, "VN-HN-001", 33.0, 140)   # mới 40 phút dưới 34 °C kể từ lần đếm lại
    assert all(a.status != "resolved" for a in alerts)
    assert e.groups  # vẫn mở


def test_grouping_by_region_and_spread_escalation():
    e = eng()
    a, _ = temp(e, "VN-HN-001", 35.5, 0)
    gid = a[0].alert_id
    a, n = temp(e, "VN-HCM-001", 35.5, 1)       # vùng khác -> cảnh báo khác
    assert a[0].alert_id != gid and a[0].region == "nb"
    a, _ = temp(e, "VN-HP-001", 35.2, 2)        # cùng vùng, chưa đủ min_update (5 phút) -> chưa phát
    assert a == []
    a, n = temp(e, "VN-BN-001", 35.1, 3)        # 3 điểm >= 2 × 1 điểm lúc mở -> leo thang do lan rộng
    assert a[0].alert_id == gid and a[0].status == "escalated" and a[0].severity == "low"
    assert sorted(a[0].station_ids) == ["VN-BN-001", "VN-HN-001", "VN-HP-001"]
    a, _ = temp(e, "VN-HY-001", 35.0, 20)       # thêm điểm sau min_update -> cập nhật, không thông báo
    assert a[0].status == "escalated" and len(a[0].station_ids) == 4


def test_sources_are_independent():
    e = eng()
    temp(e, "VN-HN-001", 36.0, 0, src="simulator")
    assert temp(e, "VN-HN-001", 30.0, 1, src="open_meteo") == ([], [])
    assert ("simulator", "heat", "dbbb") in e.groups and ("open_meteo", "heat", "dbbb") not in e.groups


def test_cooldown_suppresses_repeat_notice_not_alert():
    e = eng()
    temp(e, "VN-HN-001", 35.5, 0)
    temp(e, "VN-HN-001", 33.0, 10)
    a, n = temp(e, "VN-HN-001", 33.0, 140)
    assert a[0].status == "resolved"
    a, n = temp(e, "VN-HN-001", 35.5, 180)      # mở lại cùng mức trong 3 giờ -> phát Alert, không thông báo
    assert a[0].status == "open" and n == []
    a, n = temp(e, "VN-HN-001", 37.5, 190)      # mức cao hơn -> vẫn thông báo
    assert n and n[0].reason == "escalated"


def test_low_direction_cold_and_24h_inputs():
    e = eng()
    a, n = e.update("open_meteo", "temp_mean_24h", "VN-HN-001", 14.2, T0)
    assert a[0].hazard_type == "cold" and a[0].severity == "medium" and a[0].title == "Rét đậm"
    a, n = e.update("open_meteo", "temp_mean_24h", "VN-HN-001", 12.0, T0 + timedelta(minutes=5))
    assert a[0].severity == "high" and a[0].peak_value == 12.0
    a, n = e.update("open_meteo", "precip_sum_24h", "VN-HN-001", 120.0, T0)
    assert a[0].hazard_type == "heavy_rain" and a[0].severity == "high"


def test_air_quality_extreme_and_wind():
    e = eng()
    a, _ = e.update("open_meteo", "aqi", "VN-HN-001", 320, T0)
    assert a[0].severity == "extreme" and a[0].hazard_type == "air_quality"
    a, _ = e.update("open_meteo", "wind_gusts_10m", "VN-HCM-001", 70, T0)
    assert a[0].hazard_type == "strong_wind" and a[0].severity == "medium"


def test_anomaly_hazard_needs_hours_and_expires():
    e = eng()
    assert e.update("open_meteo", "anomaly_persistent", "VN-HN-001", 3.5, T0, extra={"hours": 12}) == ([], [])
    a, _ = e.update("open_meteo", "anomaly_persistent", "VN-HN-001", 3.5, T0, extra={"hours": 24})
    assert a[0].hazard_type == "anomaly" and a[0].severity == "low"
    assert e.tick("open_meteo", T0 + timedelta(hours=6)) == ([], [])
    a, n = e.tick("open_meteo", T0 + timedelta(hours=8))
    assert a[0].status == "resolved" and n[0].reason == "resolved"


def test_restore_continues_lifecycle():
    e1 = eng()
    a, _ = temp(e1, "VN-HN-001", 37.5, 0)
    e2 = eng()
    e2.restore(a[0])
    a2, n = temp(e2, "VN-HN-001", 39.5, 10)
    assert a2[0].alert_id == a[0].alert_id and a2[0].status == "escalated" and a2[0].severity == "high"


def test_unknown_station_and_none_are_ignored():
    e = eng()
    assert e.update("open_meteo", "temperature_2m", "VN-XX-999", 45, T0) == ([], [])
    assert e.update("open_meteo", "temperature_2m", "VN-HN-001", None, T0) == ([], [])


def test_telegram_message_format():
    e = eng()
    _, n = temp(e, "VN-HN-001", 39.4, 0)
    msg = format_message(n[0], "Đồng bằng Bắc Bộ")
    assert "CẢNH BÁO MỚI" in msg and "Nắng nóng đặc biệt gay gắt" in msg and "39,4 °C" in msg
    assert "<b>" in msg


@pytest.mark.parametrize("v,expected", [(150, None), (151, 0), (200, 0), (201, 1), (300, 1), (301, 2)])
def test_aqi_levels(v, expected):
    assert RULES.hazards["air_quality"].level_of(v) == expected


def test_value_hazard_resolves_when_station_goes_silent():
    from datetime import timedelta as td

    e = AlertEngine(RULES, {"VN-HN-001": "dbbb"})
    t = datetime(2026, 11, 11, 15, tzinfo=UTC)
    a, _ = e.update("open_meteo", "aqi", "VN-HN-001", 160.0, t)
    assert a and a[-1].status == "open"
    assert e.tick("open_meteo", t + td(hours=5)) == ([], [])         # còn trong hạn
    out, notes = e.tick("open_meteo", t + td(hours=7))                # 7 giờ không có AQI -> kết thúc
    assert out[-1].status == "resolved" and notes[-1].reason == "resolved"
