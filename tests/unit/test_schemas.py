from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from rwav_common import Alert, AnomalyEvent, DeadLetter, Observation

VN_TZ = timezone(timedelta(hours=7))


def make_obs(**kw):
    base = dict(
        station_id="VN-HN-001",
        source="open_meteo",
        event_time=datetime(2026, 6, 12, 14, 0, tzinfo=VN_TZ),
        lat=21.0285,
        lon=105.8542,
        metrics={"temperature_2m": 39.2, "pm2_5": 85.0},
    )
    base.update(kw)
    return Observation(**base)


def test_observation_roundtrip_and_utc():
    obs = make_obs()
    assert obs.event_time == datetime(2026, 6, 12, 7, 0, tzinfo=UTC)
    assert obs.event_time.tzinfo == UTC
    again = Observation.from_bytes(obs.to_bytes())
    assert again == obs


def test_naive_datetime_rejected():
    with pytest.raises(ValidationError, match="múi giờ"):
        make_obs(event_time=datetime(2026, 6, 12, 7, 0))


@pytest.mark.parametrize("sid", ["HN-001", "VN-hn-001", "VN-HN-1", "VN-ABCDE-001"])
def test_bad_station_id(sid):
    with pytest.raises(ValidationError):
        make_obs(station_id=sid)


def test_unknown_metric_rejected():
    with pytest.raises(ValidationError, match="metric không hợp lệ"):
        make_obs(metrics={"temp": 30.0})


def test_nan_becomes_none():
    obs = make_obs(metrics={"temperature_2m": float("nan"), "aqi": float("inf"), "pm10": None})
    assert obs.metrics == {"temperature_2m": None, "aqi": None, "pm10": None}


def test_extra_field_forbidden():
    with pytest.raises(ValidationError):
        Observation.model_validate({**make_obs().model_dump(), "foo": 1})


def test_to_db_row_maps_columns():
    obs = make_obs(metrics={"relative_humidity_2m": 55.0, "wind_direction_10m": 180.0})
    row = obs.to_db_row()
    assert row["relative_humidity"] == 55.0
    assert row["wind_direction"] == 180.0
    assert row["temperature_2m"] is None
    assert row["station_id"] == "VN-HN-001"
    assert "relative_humidity_2m" not in row


def test_anomaly_event_defaults():
    ev = AnomalyEvent(
        station_id="VN-HN-001",
        event_time=datetime.now(UTC),
        metric="temperature_2m",
        value=39.2,
        expected=33.1,
        deviation=3.4,
        detectors={"zscore": 3.4},
    )
    assert ev.anomaly_type == "unknown"
    assert AnomalyEvent.from_bytes(ev.to_bytes()).anomaly_id == ev.anomaly_id


def test_alert_requires_station():
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        Alert(hazard_type="heat", severity="high", status="open", region="Đồng bằng Bắc Bộ",
              station_ids=[], started_at=now, updated_at=now, peak_value=39.2)


def test_dead_letter():
    d = DeadLetter(original_topic="raw.weather", error="ValueError: x", stage="qc-processor", payload="{}")
    assert DeadLetter.from_bytes(d.to_bytes()).original_topic == "raw.weather"
