"""Tuần 6b: định dạng dự báo Open-Meteo + VN_AQI giờ (không gọi mạng)."""

from services.api import forecast as fc
from services.api import queries as q


def _air_body(values):
    times = [f"2026-11-09T{h:02d}:00" for h in range(len(values))]
    return {"hourly": {"time": times, "pm2_5": values, "pm10": [None] * len(values)}}


def test_shape_weather_columns_and_daily():
    body = {"hourly": {"time": ["2026-11-10T00:00", "2026-11-10T01:00"], "temperature_2m": [20.1, 19.8]},
            "daily": {"time": ["2026-11-10"], "temperature_2m_max": [27.0], "weather_code": [61]}}
    out = fc.shape_weather(body)
    assert out["hourly"][1]["temperature_2m"] == 19.8
    assert out["hourly"][0]["precipitation"] is None  # cột thiếu -> None, không lỗi
    assert out["daily"][0]["weather_code"] == 61 and out["daily"][0]["temperature_2m_max"] == 27.0


def test_shape_air_nowcast_and_filter():
    vals = [20.3] * 14
    out = fc.shape_air(_air_body(vals), from_time="2026-11-09T12:00")
    assert [p["t"][-5:] for p in out] == ["12:00", "13:00"]
    assert out[0]["aqi"] == 41 and out[0]["level"] == "Tốt"  # ví dụ trong QĐ 1459: 20,3 µg/m³ -> 41


def test_shape_air_needs_two_of_first_three_hours():
    out = fc.shape_air(_air_body([None, None, 30.0]))
    assert out[0]["aqi"] is None and out[1]["aqi"] is None and out[2]["aqi"] is None


def test_daily_aqi():
    air = [{"t": "2026-11-10T01:00", "pm2_5": 10.0, "aqi": 40}, {"t": "2026-11-10T02:00", "pm2_5": 30.0, "aqi": 90},
           {"t": "2026-11-11T00:00", "pm2_5": None, "aqi": None}]
    d = fc.daily_aqi(air)
    assert d["2026-11-10"] == {"aqi_max": 90, "pm25_mean": 20.0}
    assert d["2026-11-11"] == {"aqi_max": None, "pm25_mean": None}


def test_params_timezone_and_units():
    p = fc.weather_params(21.0285, 105.8542)
    assert p["timezone"] == "Asia/Ho_Chi_Minh" and p["wind_speed_unit"] == "kmh" and "weather_code" in p["daily"]
    assert fc.air_params(21, 105)["past_days"] == "1"


def test_national_sql_uses_hourly_columns():
    for col in ("temp_avg", "temp_min", "temp_max", "rh_avg", "precip_sum", "gust_max", "pm25_avg", "aqi_max"):
        assert col in q.SQL_NATIONAL_HOURLY
