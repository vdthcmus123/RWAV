"""Dự báo 7 ngày cho một điểm: proxy Open-Meteo Forecast + Air Quality (CAMS) — không lưu DB.

- Thời tiết: hourly 7 ngày + daily (max/min, mưa, xác suất mưa, gió giật, UV), múi giờ Asia/Ho_Chi_Minh.
- Không khí: PM2.5/PM10 hourly 5 ngày (+1 ngày quá khứ để có đủ 12 giờ cho NowCast) -> VN_AQI giờ.
Một lần gọi tốn ~1–2 "call" của Open-Meteo; API cache kết quả 30 phút trong Redis nên không ảnh hưởng ngân sách.
"""

from __future__ import annotations

from typing import Any

from rwav_common.openmeteo import AIR_QUALITY_URL, FORECAST_URL, raise_for_response
from rwav_common.vn_aqi import aqi_hour, level

TZ = "Asia/Ho_Chi_Minh"
HOURLY = ("temperature_2m", "apparent_temperature", "relative_humidity_2m", "precipitation",
          "precipitation_probability", "weather_code", "wind_speed_10m", "wind_gusts_10m", "wind_direction_10m",
          "uv_index")
DAILY = ("weather_code", "temperature_2m_max", "temperature_2m_min", "precipitation_sum",
         "precipitation_probability_max", "wind_gusts_10m_max", "uv_index_max")


def weather_params(lat: float, lon: float, days: int = 7) -> dict[str, str]:
    return {"latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "hourly": ",".join(HOURLY),
            "daily": ",".join(DAILY), "timezone": TZ, "forecast_days": str(days), "wind_speed_unit": "kmh"}


def air_params(lat: float, lon: float, days: int = 5) -> dict[str, str]:
    return {"latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "hourly": "pm2_5,pm10",
            "timezone": TZ, "forecast_days": str(days), "past_days": "1", "domains": "cams_global"}


def _col(block: dict, name: str, n: int) -> list:
    v = block.get(name)
    return list(v) if isinstance(v, list) and len(v) == n else [None] * n


def shape_weather(body: dict) -> dict:
    """JSON Open-Meteo -> {hourly: [...], daily: [...]} (giờ địa phương dạng 'YYYY-MM-DDTHH:MM')."""
    h = body.get("hourly") or {}
    times = h.get("time") or []
    cols = {k: _col(h, k, len(times)) for k in HOURLY}
    hourly = [{"t": t, **{k: cols[k][i] for k in HOURLY}} for i, t in enumerate(times)]
    d = body.get("daily") or {}
    dtimes = d.get("time") or []
    dcols = {k: _col(d, k, len(dtimes)) for k in DAILY}
    daily = [{"date": t, **{k: dcols[k][i] for k in DAILY}} for i, t in enumerate(dtimes)]
    return {"hourly": hourly, "daily": daily}


def shape_air(body: dict, from_time: str | None = None) -> list[dict]:
    """PM2.5/PM10 hourly -> kèm VN_AQI giờ (NowCast 12 giờ). Bỏ các giờ trước `from_time` (chuỗi giờ địa phương)."""
    h = body.get("hourly") or {}
    times = h.get("time") or []
    pm25 = _col(h, "pm2_5", len(times))
    pm10 = _col(h, "pm10", len(times))
    out = []
    for i, t in enumerate(times):
        lo = max(0, i - 11)
        a = aqi_hour(pm25[lo:i + 1][::-1], pm10[lo:i + 1][::-1])
        if from_time and t < from_time:
            continue
        lv = level(a)
        out.append({"t": t, "pm2_5": pm25[i], "pm10": pm10[i], "aqi": a, "level": lv[0] if lv else None})
    return out


def daily_aqi(air: list[dict]) -> dict[str, dict]:
    """AQI cao nhất và PM2.5 trung bình theo ngày (để ghép vào thẻ ngày)."""
    days: dict[str, dict[str, Any]] = {}
    for p in air:
        d = days.setdefault(p["t"][:10], {"aqi_max": None, "pm25": []})
        if p["aqi"] is not None:
            d["aqi_max"] = max(d["aqi_max"] or 0, p["aqi"])
        if p["pm2_5"] is not None:
            d["pm25"].append(p["pm2_5"])
    return {k: {"aqi_max": v["aqi_max"], "pm25_mean": round(sum(v["pm25"]) / len(v["pm25"]), 1) if v["pm25"] else None}
            for k, v in days.items()}


async def fetch_forecast(client, lat: float, lon: float) -> dict:
    """Gọi 2 API Open-Meteo (httpx.AsyncClient) và gộp kết quả."""
    rw = await client.get(FORECAST_URL, params=weather_params(lat, lon))
    body_w = rw.json()
    raise_for_response(rw.status_code, body_w)
    weather = shape_weather(body_w)
    now_local = body_w.get("current", {}).get("time")  # không yêu cầu current -> None
    first = weather["hourly"][0]["t"] if weather["hourly"] else None
    air: list[dict] = []
    air_error = None
    try:
        ra = await client.get(AIR_QUALITY_URL, params=air_params(lat, lon))
        body_a = ra.json()
        raise_for_response(ra.status_code, body_a)
        air = shape_air(body_a, from_time=now_local or first)
    except Exception as e:  # noqa: BLE001 — thiếu AQ không làm hỏng dự báo thời tiết
        air_error = str(e)
    per_day = daily_aqi(air)
    for d in weather["daily"]:
        d.update(per_day.get(d["date"], {"aqi_max": None, "pm25_mean": None}))
    return {"timezone": TZ, "elevation": body_w.get("elevation"), **weather, "air": air, "air_error": air_error}
