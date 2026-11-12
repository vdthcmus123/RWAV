"""Client tối giản cho các API của Open-Meteo (archive, air-quality, forecast).

- `call_weight()`: ước tính trọng số lượt gọi theo công thức Open-Meteo công bố:
      weight = n_locations × (n_days / 14) × (n_variables / 10), tối thiểu 1.
- `parse_hourly()`: chuyển response JSON (1 điểm hoặc mảng nhiều điểm) thành DataFrame.
- `OpenMeteoError` / `RateLimited`: phân loại lỗi để caller quyết định retry hay dừng.

Giấy phép dữ liệu: CC BY 4.0 — cần ghi nguồn "Weather data by Open-Meteo.com" (và CAMS cho AQ).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    import pandas as pd

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Biến thời tiết lấy từ ERA5 (trùng tên với METRICS trong schemas.py)
ERA5_HOURLY = (
    "temperature_2m",
    "relative_humidity_2m",
    "precipitation",
    "wind_speed_10m",
    "wind_gusts_10m",
    "wind_direction_10m",
    "surface_pressure",
)
# Bụi từ CAMS Global (Open-Meteo có lịch sử từ 08/2022, độ phân giải ~45 km)
CAMS_HOURLY = ("pm2_5", "pm10")
CAMS_START = date(2022, 8, 1)


def call_weight(n_locations: int, n_days: int, n_variables: int) -> float:
    w = n_locations * (n_days / 14) * (n_variables / 10)
    return max(1.0, w)


class OpenMeteoError(RuntimeError):
    """Lỗi do request (400) hoặc server (5xx)."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(f"HTTP {status}: {reason}")
        self.status = status
        self.reason = reason


class RateLimited(OpenMeteoError):
    """HTTP 429. `scope` cho biết hạn mức nào bị vượt."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(status, reason)
        low = reason.lower()
        self.scope: Literal["minute", "hour", "day", "unknown"] = (
            "minute" if "minut" in low else "hour" if "hour" in low else "day" if "daily" in low or "day" in low
            else "unknown"
        )


def raise_for_response(status: int, body: Any) -> None:
    if status == 200 and not (isinstance(body, dict) and body.get("error")):
        return
    reason = body.get("reason", str(body)) if isinstance(body, dict) else str(body)
    if status == 429:
        raise RateLimited(status, reason)
    raise OpenMeteoError(status, reason)


@dataclass(frozen=True)
class GridPoint:
    """Ô lưới thực tế mà Open-Meteo trả về cho một tọa độ yêu cầu."""

    latitude: float
    longitude: float
    elevation: float | None


def parse_hourly(body: dict | list, variables: tuple[str, ...]) -> list[tuple[GridPoint, pd.DataFrame]]:
    """Response (đã request với `timeformat=unixtime`) -> [(GridPoint, DataFrame)], giữ thứ tự điểm.

    DataFrame có index `time` (UTC, tz-aware) và một cột float32 cho mỗi biến.
    """
    import numpy as np
    import pandas as pd

    items = body if isinstance(body, list) else [body]
    out = []
    for item in items:
        hourly = item.get("hourly") or {}
        times = hourly.get("time")
        if times is None:
            raise OpenMeteoError(200, "response thiếu hourly.time")
        index = pd.DatetimeIndex(pd.to_datetime(np.asarray(times, dtype="int64"), unit="s", utc=True), name="time")
        data = {}
        for var in variables:
            values = hourly.get(var)
            if values is None:
                raise OpenMeteoError(200, f"response thiếu biến {var}")
            data[var] = pd.array(values, dtype="Float64").to_numpy(dtype="float32", na_value=np.nan)
        df = pd.DataFrame(data, index=index)
        point = GridPoint(item.get("latitude"), item.get("longitude"), item.get("elevation"))
        out.append((point, df))
    return out


def archive_params(lat: float, lon: float, start: date, end: date) -> dict[str, str]:
    return {
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "hourly": ",".join(ERA5_HOURLY),
        "models": "era5",          # một nguồn duy nhất, nhất quán qua 30 năm
        "timezone": "GMT",
        "timeformat": "unixtime",
        "wind_speed_unit": "kmh",
    }


def air_quality_params(lat: float, lon: float, start: date, end: date) -> dict[str, str]:
    return {
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "hourly": ",".join(CAMS_HOURLY),
        "domains": "cams_global",
        "timezone": "GMT",
        "timeformat": "unixtime",
    }


# ============================================================================ realtime
# Biến tức thời lấy từ `current` (dựng từ dữ liệu 15 phút); mưa lấy từ `minutely_15` vì giá trị mưa
# là TỔNG của bước thời gian liền trước -> cộng 4 bước 15 phút = mưa 1 giờ, khớp quy ước ERA5 theo giờ.
CURRENT_WEATHER = tuple(v for v in ERA5_HOURLY if v != "precipitation")
CURRENT_AQ = CAMS_HOURLY
CURRENT_INTERVAL_S = 900


def _coords(lats, lons) -> dict[str, str]:
    return {"latitude": ",".join(f"{x:.4f}" for x in lats), "longitude": ",".join(f"{x:.4f}" for x in lons)}


def forecast_current_params(lats, lons) -> dict[str, str]:
    return {
        **_coords(lats, lons),
        "current": ",".join(CURRENT_WEATHER),
        "minutely_15": "precipitation",
        "past_minutely_15": "2",
        "forecast_minutely_15": "1",
        "timezone": "GMT",
        "timeformat": "unixtime",
        "wind_speed_unit": "kmh",
    }


def air_quality_current_params(lats, lons, past_hours: int = 0) -> dict[str, str]:
    extra = {"hourly": ",".join(CURRENT_AQ), "past_hours": str(past_hours), "forecast_hours": "0"} if past_hours else {}
    return {
        **_coords(lats, lons),
        **extra,
        "current": ",".join(CURRENT_AQ),
        "domains": "cams_global",
        "timezone": "GMT",
        "timeformat": "unixtime",
    }


@dataclass(frozen=True)
class CurrentReading:
    point: GridPoint
    time: int                      # unixtime (UTC) của giá trị hiện tại
    interval_s: int                # độ dài bước (900 với weather, 3600 với AQ)
    values: dict[str, float | None]


def _num(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def parse_past_hours(body: dict | list, variables: tuple[str, ...], before: int) -> list[list[tuple[int, dict]]]:
    """Các giờ quá khứ (< `before`, unixtime) trong khối `hourly` của từng điểm — không cần pandas."""
    items = body if isinstance(body, list) else [body]
    out = []
    for item in items:
        h = item.get("hourly") or {}
        rows = []
        for i, t in enumerate(h.get("time") or []):
            if t >= before:
                continue
            vals = {v: (None if (h.get(v) or [None] * (i + 1))[i] is None else float(h[v][i])) for v in variables}
            if any(x is not None for x in vals.values()):
                rows.append((int(t), vals))
        out.append(rows)
    return out


def parse_current(body: dict | list, variables: tuple[str, ...], with_minutely_precip: bool = False
                  ) -> list[CurrentReading]:
    """Response (timeformat=unixtime) -> một CurrentReading cho mỗi tọa độ, giữ thứ tự gửi đi.

    Nếu `with_minutely_precip`, lấy `precipitation` từ minutely_15 tại đúng mốc `current.time`
    (tổng mưa 15 phút kết thúc ở mốc đó)."""
    items = body if isinstance(body, list) else [body]
    out = []
    for item in items:
        cur = item.get("current")
        if not cur or "time" not in cur:
            raise OpenMeteoError(200, "response thiếu current.time")
        t = int(cur["time"])
        values = {v: _num(cur.get(v)) for v in variables}
        if with_minutely_precip:
            m15 = item.get("minutely_15") or {}
            times = m15.get("time") or []
            precs = m15.get("precipitation") or []
            values["precipitation"] = next((_num(p) for tt, p in zip(times, precs, strict=False) if int(tt) == t),
                                           None)
        point = GridPoint(item.get("latitude"), item.get("longitude"), item.get("elevation"))
        out.append(CurrentReading(point, t, int(cur.get("interval") or CURRENT_INTERVAL_S), values))
    return out
