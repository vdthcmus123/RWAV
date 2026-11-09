import math

import pytest
from rwav_common.openmeteo import (
    ERA5_HOURLY,
    OpenMeteoError,
    RateLimited,
    archive_params,
    call_weight,
    parse_hourly,
    raise_for_response,
)


def test_weight_formula_matches_published_example():
    # 10 điểm, 1 biến, 10 năm -> 260,7 (ví dụ trên blog Open-Meteo)
    assert call_weight(10, 3650, 1) == pytest.approx(260.7, abs=0.05)


def test_weight_minimum_one():
    assert call_weight(1, 1, 3) == 1.0


def test_era5_station_year_weight():
    assert call_weight(1, 365, len(ERA5_HOURLY)) == pytest.approx(18.25)


def body(n=3, lat=21.0, t0=1704067200):
    return {
        "latitude": lat, "longitude": 105.75, "elevation": 12.0,
        "hourly": {
            "time": [t0 + 3600 * i for i in range(n)],
            "temperature_2m": [20.5, None, 21.0][:n],
            "pm2_5": [1.0, 2.0, 3.0][:n],
        },
    }


def test_parse_single_utc_and_nan():
    [(pt, df)] = parse_hourly(body(), ("temperature_2m",))
    assert pt.latitude == 21.0 and pt.elevation == 12.0
    assert str(df.index.tz) == "UTC"
    assert df.index[0].isoformat() == "2024-01-01T00:00:00+00:00"
    assert df["temperature_2m"].dtype == "float32"
    assert math.isnan(df["temperature_2m"].iloc[1])


def test_parse_multi_location_keeps_order():
    res = parse_hourly([body(lat=10.0), body(lat=20.0)], ("pm2_5",))
    assert [p.latitude for p, _ in res] == [10.0, 20.0]


def test_parse_missing_variable():
    with pytest.raises(OpenMeteoError, match="thiếu biến"):
        parse_hourly(body(), ("wind_speed_10m",))


@pytest.mark.parametrize(
    "reason,scope",
    [
        ("Minutely API request limit exceeded. Please try again in one minute.", "minute"),
        ("Hourly API request limit exceeded. Please try again in the next hour.", "hour"),
        ("Daily API request limit exceeded. Please try again tomorrow.", "day"),
    ],
)
def test_rate_limit_scope(reason, scope):
    with pytest.raises(RateLimited) as e:
        raise_for_response(429, {"error": True, "reason": reason})
    assert e.value.scope == scope


def test_400_raises_error_with_reason():
    with pytest.raises(OpenMeteoError, match="Parameter"):
        raise_for_response(400, {"error": True, "reason": "Parameter 'hourly' is invalid"})
    raise_for_response(200, {"hourly": {}})


def test_archive_params():
    from datetime import date

    p = archive_params(21.0285, 105.8542, date(2024, 1, 1), date(2024, 12, 31))
    assert p["models"] == "era5" and p["timeformat"] == "unixtime" and p["timezone"] == "GMT"
    assert p["hourly"].split(",") == list(ERA5_HOURLY)
