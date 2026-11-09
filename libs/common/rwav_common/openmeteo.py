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
