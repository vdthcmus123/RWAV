"""Sự kiện phát lại và dữ liệu lịch sử của chúng (tuần 12).

Đọc config/replay_events.yaml và các file data/history/{era5,cams}/<station>/<year>.parquet (do
scripts/backfill_history.py tải). Chỉ cần pyarrow (không cần pandas) để image Docker gọn.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

VN = timedelta(hours=7)
WEATHER = ("temperature_2m", "relative_humidity_2m", "precipitation", "wind_speed_10m", "wind_gusts_10m",
           "wind_direction_10m", "surface_pressure")
AIR = ("pm2_5", "pm10")


def parse_vn(s: str) -> datetime:
    """'2024-09-06T07:00' (giờ VN) -> datetime UTC."""
    return datetime.fromisoformat(str(s)).replace(tzinfo=UTC) - VN


@dataclass
class ReplayEvent:
    id: str
    name: str
    start: datetime                 # UTC, giờ đầu cửa sổ chính
    end: datetime                   # UTC (không gồm)
    warmup_hours: int = 24
    speed: float = 360
    metric: str = "temperature_2m"
    period: str = ""
    focus: list[str] = field(default_factory=list)
    description: str = ""
    highlights: list[str] = field(default_factory=list)

    @property
    def first_hour(self) -> datetime:
        return self.start - timedelta(hours=self.warmup_hours)

    @property
    def hours(self) -> int:
        return int((self.end - self.start).total_seconds() // 3600)

    def years(self) -> list[int]:
        return sorted({self.first_hour.year, (self.end - timedelta(hours=1)).year})

    def to_json(self) -> dict:
        return {"id": self.id, "name": self.name, "period": self.period, "start": self.start.isoformat(),
                "end": self.end.isoformat(), "hours": self.hours, "warmup_hours": self.warmup_hours,
                "speed": self.speed, "metric": self.metric, "focus": self.focus, "description": self.description,
                "highlights": self.highlights}


def load_events(path: str | Path) -> dict[str, ReplayEvent]:
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    out = {}
    for eid, e in (cfg.get("events") or {}).items():
        out[eid] = ReplayEvent(
            id=eid, name=e["name"], start=parse_vn(e["start"]), end=parse_vn(e["end"]),
            warmup_hours=int(e.get("warmup_hours", 24)), speed=float(e.get("speed", 360)),
            metric=e.get("metric", "temperature_2m"), period=e.get("period", ""), focus=list(e.get("focus") or []),
            description=" ".join(str(e.get("description", "")).split()), highlights=list(e.get("highlights") or []))
    return out


def available_stations(ev: ReplayEvent, data_dir: Path, station_ids: list[str]) -> list[str]:
    """Các điểm đã có đủ file ERA5 cho mọi năm của sự kiện."""
    return [sid for sid in station_ids
            if all((data_dir / "era5" / sid / f"{y}.parquet").exists() for y in ev.years())]


def _clean(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else round(f, 2)


def _utc(t: datetime) -> datetime:
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


def read_hours(path: Path, cols: tuple[str, ...], t0: datetime, t1: datetime) -> dict[datetime, dict]:
    """{giờ UTC: {biến: giá trị}} trong [t0, t1) từ một file parquet (cột/index 'time', đã sắp theo thời gian)."""
    import bisect

    import pyarrow.parquet as pq

    if not path.exists():
        return {}
    tab = pq.read_table(path)
    if "time" not in tab.column_names:
        return {}
    times = [_utc(t) for t in tab.column("time").to_pylist()]
    i, j = bisect.bisect_left(times, t0), bisect.bisect_left(times, t1)
    if i >= j:
        return {}
    part = tab.slice(i, j - i)
    data = {c: part.column(c).to_pylist() for c in cols if c in part.column_names}
    return {times[i + k]: {c: _clean(v[k]) for c, v in data.items()} for k in range(j - i)}


def load_frames(ev: ReplayEvent, data_dir: Path, stations: list[str]) -> list[tuple[datetime, dict[str, tuple]]]:
    """Danh sách theo giờ: (giờ UTC, {station_id: (thời tiết, không khí)}) từ first_hour tới end."""
    t0, t1 = ev.first_hour, ev.end
    per: dict[str, tuple[dict, dict]] = {}
    for sid in stations:
        w: dict[datetime, dict] = {}
        a: dict[datetime, dict] = {}
        for y in ev.years():
            w.update(read_hours(data_dir / "era5" / sid / f"{y}.parquet", WEATHER, t0, t1))
            a.update(read_hours(data_dir / "cams" / sid / f"{y}.parquet", AIR, t0, t1))
        per[sid] = (w, a)
    frames = []
    t = t0
    while t < t1:
        frames.append((t, {sid: (w.get(t) or {}, a.get(t) or {}) for sid, (w, a) in per.items()}))
        t += timedelta(hours=1)
    return frames
