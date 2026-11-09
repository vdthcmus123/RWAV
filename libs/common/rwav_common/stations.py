"""Đọc danh mục điểm từ config/stations.csv (dùng cho ingestor, simulator, script)."""

from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from pathlib import Path

# Ưu tiên biến môi trường (trong container), mặc định là config/ của repo (khi cài editable)
DEFAULT_PATH = Path(
    os.environ.get("RWAV_STATIONS_CSV")
    or Path(__file__).resolve().parents[3] / "config" / "stations.csv"
)


@dataclass(frozen=True)
class Station:
    station_id: str
    name: str
    province: str
    region: str
    region_code: str
    lat: float
    lon: float
    elevation_m: float | None
    kind: str


def load_stations(path: str | Path = DEFAULT_PATH) -> list[Station]:
    with open(path, encoding="utf-8", newline="") as f:
        return [
            Station(
                station_id=row["station_id"],
                name=row["name"],
                province=row["province"],
                region=row["region"],
                region_code=row["region_code"],
                lat=float(row["lat"]),
                lon=float(row["lon"]),
                elevation_m=float(row["elevation_m"]) if row["elevation_m"] else None,
                kind=row["kind"],
            )
            for row in csv.DictReader(f)
        ]
