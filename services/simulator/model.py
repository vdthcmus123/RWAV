"""Mô hình sinh dữ liệu giả lập "bình thường" theo khí hậu nền.

value(t) = mean[trạm, biến, tháng, giờ VN] + z(t) · std[...]
z(t)     = φ·z(t−1) + √(1−φ²)·ε,   ε ~ N(0, 1)      (AR(1): chuỗi trơn, phân phối biên chuẩn tắc)

φ được chọn theo bước thời gian để độ "nhớ" ~ vài giờ bất kể chu kỳ phát (5 s hay 15 phút).
Mưa: xác suất có mưa và lượng mưa suy từ trung bình mưa giờ của climatology, quy đổi về độ dài bước.
Chưa có climatology -> dùng mô hình tham số đơn giản theo vĩ độ/độ cao (đủ để chạy thử pipeline).

Tuần 9 sẽ bổ sung "kịch bản" chèn bất thường có nhãn (spike, drift, stuck, heatwave...).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

from rwav_common.schemas import Observation
from rwav_common.stations import Station

WEATHER = ["temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_gusts_10m", "surface_pressure"]
AQ = ["pm2_5", "pm10"]
VN = timedelta(hours=7)
MEMORY_S = 3 * 3600  # thang thời gian tự tương quan của z


@dataclass
class ClimLookup:
    """(station, metric, month, hour) -> (mean, std)."""

    table: dict[tuple[str, str, int, int], tuple[float, float]] = field(default_factory=dict)

    @classmethod
    def from_rows(cls, rows) -> ClimLookup:
        return cls({(r["station_id"], r["metric"], int(r["month"]), int(r["hour"])): (float(r["mean"]),
                    float(r["std"] or 0.0)) for r in rows if r["mean"] is not None})

    def get(self, sid: str, metric: str, month: int, hour: int) -> tuple[float, float] | None:
        return self.table.get((sid, metric, month, hour))


def fallback(st: Station, metric: str, month: int, hour: int) -> tuple[float, float]:
    """Khí hậu nền thô khi chưa có bảng climatology."""
    elev = st.elevation_m or 0.0
    season = math.cos(2 * math.pi * (month - 7) / 12)  # +1 tháng 7, −1 tháng 1
    day = math.cos(2 * math.pi * (hour - 14) / 24)
    amp_year = max(1.0, 0.75 * (st.lat - 8))
    if metric == "temperature_2m":
        return 27.5 - 0.3 * (st.lat - 10) - 6.0 * elev / 1000 + amp_year / 2 * season + 3.5 * day, 1.5
    if metric == "relative_humidity_2m":
        return 80 - 12 * day, 7
    if metric == "wind_speed_10m":
        return 9 + 3 * day, 4
    if metric == "wind_gusts_10m":
        return 20 + 6 * day, 7
    if metric == "surface_pressure":
        return 1010 - 0.115 * elev - 4 * season, 2.5
    if metric == "precipitation":
        return 0.25 + 0.2 * season, 1.0
    if metric == "pm2_5":
        return (35 if st.lat > 19 else 20) - (15 if st.lat > 19 else 5) * season, 12
    if metric == "pm10":
        return (50 if st.lat > 19 else 30) - (20 if st.lat > 19 else 7) * season, 18
    raise KeyError(metric)


class Simulator:
    def __init__(self, stations: list[Station], clim: ClimLookup | None = None, interval_s: float = 10.0,
                 seed: int | None = None) -> None:
        self.stations = stations
        self.clim = clim or ClimLookup()
        self.interval_s = interval_s
        self.rng = np.random.default_rng(seed)
        self.phi = math.exp(-interval_s / MEMORY_S)
        self.z = {(s.station_id, m): float(self.rng.normal()) for s in stations
                  for m in [*WEATHER, *AQ, "precipitation"]}
        self.wdir = {s.station_id: float(self.rng.uniform(0, 360)) for s in stations}

    def _base(self, st: Station, metric: str, month: int, hour: int) -> tuple[float, float]:
        got = self.clim.get(st.station_id, metric, month, hour)
        return got if got is not None else fallback(st, metric, month, hour)

    def _next_z(self, key) -> float:
        z = self.phi * self.z[key] + math.sqrt(1 - self.phi**2) * float(self.rng.normal())
        self.z[key] = z
        return z

    def step(self, now: datetime) -> tuple[list[Observation], list[Observation]]:
        """Sinh một bước cho mọi trạm. `now` phải có múi giờ (UTC)."""
        local = now + VN
        month, hour = local.month, local.hour
        weather, aq = [], []
        for st in self.stations:
            vals: dict[str, float | None] = {}
            for m in WEATHER:
                mean, std = self._base(st, m, month, hour)
                vals[m] = mean + self._next_z((st.station_id, m)) * std
            vals["relative_humidity_2m"] = float(np.clip(vals["relative_humidity_2m"], 5, 100))
            vals["wind_speed_10m"] = max(0.0, vals["wind_speed_10m"])
            vals["wind_gusts_10m"] = max(vals["wind_gusts_10m"], vals["wind_speed_10m"] * 1.2)
            self.wdir[st.station_id] = (self.wdir[st.station_id] + float(self.rng.normal(0, 8))) % 360
            vals["wind_direction_10m"] = self.wdir[st.station_id]
            # Mưa: trạng thái "đang mưa" khi Φ(z) vượt 1 − p_wet (z là AR(1) nên mưa kéo dài liên tục);
            # lượng mưa khi mưa = p_mean / p_wet · frac · G, E[G] = 1  =>  E[mưa/bước] = p_mean · frac.
            p_mean, _ = self._base(st, "precipitation", month, hour)  # mm/giờ trung bình
            p_mean = max(p_mean, 0.0)
            p_wet = float(np.clip(p_mean / 1.5, 0.03, 0.4))
            frac = self.interval_s / 3600
            zp = self._next_z((st.station_id, "precipitation"))
            wet = 0.5 * (1 + math.erf(zp / math.sqrt(2))) > 1 - p_wet
            vals["precipitation"] = (round(p_mean / p_wet * frac * float(self.rng.gamma(2.0, 0.5)), 3)
                                     if wet and p_mean > 0 else 0.0)
            vals = {k: (v if k == "precipitation" else round(v, 2)) for k, v in vals.items()}
            weather.append(Observation(station_id=st.station_id, source="simulator", event_time=now, lat=st.lat,
                                       lon=st.lon, metrics=vals))
            # Bụi phân phối log-chuẩn (lệch phải, luôn dương) với cùng trung bình và độ lệch chuẩn
            pm = {}
            for m in AQ:
                mean, std = self._base(st, m, month, hour)
                mean = max(mean, 1.0)
                sigma = math.sqrt(math.log(1 + (std / mean) ** 2))
                mu = math.log(mean) - sigma**2 / 2
                pm[m] = round(max(1.0, math.exp(mu + sigma * self._next_z((st.station_id, m)))), 1)
            pm["pm10"] = max(pm["pm10"], pm["pm2_5"])
            aq.append(Observation(station_id=st.station_id, source="simulator", event_time=now, lat=st.lat,
                                  lon=st.lon, metrics=pm))
        return weather, aq
