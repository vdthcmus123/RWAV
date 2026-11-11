"""Kiểm soát chất lượng (QC) từng bản ghi — mục 5.3 của RWAV.md.

| Kiểm tra   | Ý tưởng                                                         | Kết quả            |
|------------|-----------------------------------------------------------------|--------------------|
| schema     | Pydantic validate (làm ở main.py, trước khi vào đây)            | lỗi -> DLQ          |
| time       | event_time ở tương lai > 10 phút                                | bad                |
| range      | giá trị ngoài miền vật lý hợp lệ ở Việt Nam                     | xoá biến, suspect  |
| spike      | thay đổi quá nhanh so với bản ghi trước (ngưỡng theo Δt)        | suspect            |
| stuck      | giá trị y hệt kéo dài ≥ 6 giờ                                   | suspect            |
| spatial    | lệch mạnh so với trung vị ≥ 3 trạm lân cận trong 150 km         | suspect            |
|            | (nhiệt độ: hiệu chỉnh độ cao, ±max(6°C, 4·MAD); PM2.5: chỉ xét CAO >4× và >50 µg/m³) |    |
| duplicate  | trùng (trạm, nguồn, thời điểm, loại bản ghi) đã xử lý            | bỏ qua             |

Một bản ghi là `bad` nếu thời điểm sai hoặc sau khi xoá biến lỗi không còn biến nào; `bad` -> DLQ.
QC KHÔNG sửa số liệu (trừ xoá giá trị phi vật lý): bất thường thật (bão, nắng nóng) phải được giữ lại
cho anomaly-processor, chỉ gắn cờ `suspect` để tầng sau cân nhắc.

Trạng thái (giá trị trước, chuỗi kẹt, giá trị lân cận) giữ trong bộ nhớ theo (trạm, nguồn, biến).
"""

from __future__ import annotations

import math
import statistics
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from rwav_common.schemas import Observation
from rwav_common.stations import Station
from rwav_common.vn_aqi import HourlyBuckets, aqi_hour

# ------------------------------------------------------------------ cấu hình
RANGE = {  # miền hợp lệ (đơn vị chuẩn của hệ thống)
    "temperature_2m": (-10.0, 50.0),
    "relative_humidity_2m": (0.0, 100.0),
    "precipitation": (0.0, 200.0),           # mm trong một bước quan trắc
    "wind_speed_10m": (0.0, 250.0),
    "wind_gusts_10m": (0.0, 350.0),
    "wind_direction_10m": (0.0, 360.0),
    "surface_pressure": (700.0, 1080.0),     # hPa tại độ cao trạm (Sa Pa ~850 hPa)
    "pm2_5": (0.0, 1000.0),
    "pm10": (0.0, 1500.0),
    "aqi": (0.0, 500.0),
}
SPIKE = {  # Δ cho phép = min(cap, base + rate·Δt_giờ); Δt > 3 giờ thì không xét
    "temperature_2m": (3.0, 4.0, 12.0),
    "relative_humidity_2m": (20.0, 25.0, 60.0),
    "surface_pressure": (2.0, 3.0, 8.0),
    "pm2_5": (80.0, 80.0, 300.0),
    "pm10": (120.0, 120.0, 450.0),
}
SPIKE_MAX_GAP_H = 3.0
STUCK_METRICS = ("temperature_2m", "relative_humidity_2m", "surface_pressure", "pm2_5", "pm10")
STUCK_MIN_HOURS = 6.0
STUCK_MIN_COUNT = 4
SPATIAL_RADIUS_KM = 150.0
SPATIAL_MAX_NEIGHBORS = 6
SPATIAL_MIN_NEIGHBORS = 3
SPATIAL_WINDOW = timedelta(minutes=90)
LAPSE_C_PER_M = 0.0065
SPATIAL_TEMP_MIN_C = 6.0          # ngưỡng tối thiểu (°C) sau hiệu chỉnh độ cao
SPATIAL_PM_RATIO = 4.0            # cao gấp > 4 lần trung vị lân cận ...
SPATIAL_PM_MIN_DIFF = 50.0        # ... và chênh > 50 µg/m³ (thấp hơn lân cận: không xét, đảo/núi sạch là bình thường)
FUTURE_TOLERANCE = timedelta(minutes=10)
DUP_CACHE = 300_000
AQ_METRICS = {"pm2_5", "pm10", "aqi"}


@dataclass
class QcResult:
    flag: str | None                 # "ok" | "suspect" | "bad" | None (trùng lặp -> bỏ qua)
    obs: Observation | None
    reasons: list[str] = field(default_factory=list)

    @property
    def duplicate(self) -> bool:
        return self.flag is None


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def neighbor_map(stations: list[Station], radius_km=SPATIAL_RADIUS_KM, k=SPATIAL_MAX_NEIGHBORS):
    out = {}
    for s in stations:
        d = sorted((haversine_km(s.lat, s.lon, o.lat, o.lon), o.station_id) for o in stations
                   if o.station_id != s.station_id)
        out[s.station_id] = [sid for dist, sid in d if dist <= radius_km][:k]
    return out


def record_kind(obs: Observation) -> str:
    return "aq" if set(obs.metrics) <= AQ_METRICS else "weather"


@dataclass
class _Track:
    t: datetime
    v: float
    stuck_since: datetime
    stuck_n: int = 1


class QualityControl:
    def __init__(self, stations: list[Station], compute_aqi: bool = True) -> None:
        self.meta = {s.station_id: s for s in stations}
        self.neighbors = neighbor_map(stations)
        self.track: dict[tuple[str, str, str], _Track] = {}
        self.latest: dict[tuple[str, str, str], tuple[datetime, float]] = {}  # cho kiểm tra không gian
        self.seen: OrderedDict[tuple, None] = OrderedDict()
        self.compute_aqi = compute_aqi
        self.pm_buckets: dict[tuple[str, str, str], HourlyBuckets] = {}

    def reset_source(self, source: str) -> int:
        """Quên trạng thái của một nguồn (replay bắt đầu lại: các thời điểm cũ không bị coi là trùng)."""
        from rwav_common.clock import drop_source_keys

        return sum(drop_source_keys(d, source) for d in (self.track, self.latest, self.seen, self.pm_buckets))

    # ---------------------------------------------------------------- từng kiểm tra
    def _range(self, metrics: dict, reasons: list[str]) -> dict:
        clean = {}
        for m, v in metrics.items():
            lo, hi = RANGE.get(m, (-math.inf, math.inf))
            if v is not None and not (lo <= v <= hi):
                reasons.append(f"range:{m}")
                clean[m] = None
            else:
                clean[m] = v
        g, w = clean.get("wind_gusts_10m"), clean.get("wind_speed_10m")
        if g is not None and w is not None and g < w * 0.9:
            reasons.append("range:gust<wind")
        return clean

    def _spike_stuck(self, obs: Observation, metrics: dict, reasons: list[str]) -> None:
        for m, v in metrics.items():
            if v is None:
                continue
            key = (obs.station_id, obs.source, m)
            prev = self.track.get(key)
            if prev is not None and obs.event_time > prev.t:
                dt_h = (obs.event_time - prev.t).total_seconds() / 3600
                if m in SPIKE and dt_h <= SPIKE_MAX_GAP_H:
                    base, rate, cap = SPIKE[m]
                    if abs(v - prev.v) > min(cap, base + rate * dt_h):
                        reasons.append(f"spike:{m}")
                if m in STUCK_METRICS:
                    if round(v, 3) == round(prev.v, 3):
                        prev.stuck_n += 1
                        if (prev.stuck_n >= STUCK_MIN_COUNT
                                and (obs.event_time - prev.stuck_since).total_seconds() / 3600 >= STUCK_MIN_HOURS):
                            reasons.append(f"stuck:{m}")
                    else:
                        prev.stuck_since, prev.stuck_n = obs.event_time, 1
                prev.t, prev.v = obs.event_time, v
            elif prev is None:
                self.track[key] = _Track(obs.event_time, v, obs.event_time)

    def _spatial(self, obs: Observation, metrics: dict, reasons: list[str]) -> None:
        me = self.meta.get(obs.station_id)
        if me is None:
            return
        for m in ("temperature_2m", "pm2_5"):
            v = metrics.get(m)
            if v is None:
                continue
            vals = []
            for nid in self.neighbors.get(obs.station_id, []):
                got = self.latest.get((obs.source, nid, m))
                if got and abs(got[0] - obs.event_time) <= SPATIAL_WINDOW:
                    nv = got[1]
                    if m == "temperature_2m":  # đưa về độ cao của trạm đang xét
                        nv -= LAPSE_C_PER_M * ((me.elevation_m or 0) - (self.meta[nid].elevation_m or 0))
                    vals.append(nv)
            if len(vals) < SPATIAL_MIN_NEIGHBORS:
                continue
            med = statistics.median(vals)
            if m == "temperature_2m":
                mad = statistics.median(abs(x - med) for x in vals) * 1.4826
                if abs(v - med) > max(SPATIAL_TEMP_MIN_C, 4 * mad):
                    reasons.append(f"spatial:{m}")
            elif (v + 5) / (med + 5) > SPATIAL_PM_RATIO and v - med > SPATIAL_PM_MIN_DIFF:
                reasons.append(f"spatial:{m}")

    def _duplicate(self, obs: Observation) -> bool:
        key = (obs.station_id, obs.source, obs.event_time, record_kind(obs))
        if key in self.seen:
            return True
        self.seen[key] = None
        if len(self.seen) > DUP_CACHE:
            self.seen.popitem(last=False)
        return False

    def _aqi(self, obs: Observation, metrics: dict) -> None:
        if not self.compute_aqi or not ({"pm2_5", "pm10"} & set(metrics)):
            return
        ts = obs.event_time.timestamp()
        series = {}
        for p in ("pm2_5", "pm10"):
            b = self.pm_buckets.setdefault((obs.station_id, obs.source, p), HourlyBuckets())
            b.add(ts, metrics.get(p))
            series[p] = b.series(ts)
        aqi = aqi_hour(series["pm2_5"], series["pm10"])
        if aqi is not None:
            metrics["aqi"] = float(aqi)

    def seed_pm_hour(self, station_id: str, source: str, pollutant: str, hour_epoch: int, mean: float, n: int):
        """Nạp trung bình giờ quá khứ (từ DB) để có AQI ngay khi khởi động."""
        self.pm_buckets.setdefault((station_id, source, pollutant), HourlyBuckets()).set_hour(hour_epoch, mean, n)

    # ---------------------------------------------------------------- tổng hợp
    def check(self, obs: Observation, now: datetime) -> QcResult:
        if self._duplicate(obs):
            return QcResult(None, None, ["duplicate"])
        reasons: list[str] = []
        if obs.event_time > now + FUTURE_TOLERANCE:
            return QcResult("bad", obs, ["time:future"])
        metrics = self._range(dict(obs.metrics), reasons)
        if all(v is None for v in metrics.values()):
            return QcResult("bad", obs, reasons + ["no_valid_metric"])
        self._spike_stuck(obs, metrics, reasons)
        self._spatial(obs, metrics, reasons)
        for m, v in metrics.items():
            if v is not None and m in ("temperature_2m", "pm2_5"):
                self.latest[(obs.source, obs.station_id, m)] = (obs.event_time, v)
        self._aqi(obs, metrics)
        reasons = list(dict.fromkeys(obs.qc_reasons + reasons))
        flag = "suspect" if reasons else "ok"
        clean = obs.model_copy(update={"metrics": metrics, "qc_flag": flag, "qc_reasons": reasons})
        return QcResult(flag, clean, reasons)
