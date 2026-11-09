"""Nạp dữ liệu lịch sử và tổng hợp sẵn (cache) cho EDA.

Dữ liệu giờ gốc (~17 triệu dòng ERA5) quá nặng để mọi notebook đọc lại. `build_cache()`
đọc từng trạm MỘT lần và ghi các bảng tổng hợp nhỏ vào data/eda/<dataset>/:

  <trạm>_daily.parquet      một dòng / ngày (theo giờ VN): Tmean/Tmax/Tmin, RH, mưa, gió, áp suất
  <trạm>_monthhour.parquet  trung bình theo (năm, tháng, giờ VN) -> chu kỳ ngày theo mùa
  <trạm>_windrose.parquet   tần suất (mùa × 16 hướng × cấp tốc độ)       [chỉ ERA5]

Cache tự làm mới khi file nguồn của trạm thay đổi (so số file, kích thước, mtime).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from rwav_eda.theme import REGION_NAMES, REGION_TO_MACRO

REPO = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("RWAV_DATA_DIR") or REPO / "data")
HISTORY = DATA / "history"
CACHE = DATA / "eda"
VN_OFFSET = pd.Timedelta(hours=7)

# Trạm đại diện cho các vùng khí hậu (dùng trong small multiples)
REPRESENTATIVE = {
    "VN-LC-101": "Sa Pa",
    "VN-HN-001": "Hà Nội",
    "VN-NA-001": "Vinh",
    "VN-HUE-001": "Huế",
    "VN-DN-001": "Đà Nẵng",
    "VN-LD-001": "Đà Lạt",
    "VN-HCM-001": "TP. Hồ Chí Minh",
    "VN-CM-001": "Cà Mau",
}

WIND_SECTORS = 16
WIND_BINS = [0, 5, 10, 20, 30, 1000]  # km/h
WIND_BIN_LABELS = ["< 5", "5–10", "10–20", "20–30", "≥ 30"]


# ------------------------------------------------------------------ danh mục trạm
def stations() -> pd.DataFrame:
    df = pd.read_csv(REPO / "config" / "stations.csv")
    df["macro"] = df["region_code"].map(REGION_TO_MACRO)
    df["region_name"] = df["region_code"].map(REGION_NAMES)
    # Độ cao thực tế của ô lưới Open-Meteo (DEM 90 m) nếu đã tải dữ liệu
    meta_path = HISTORY / "era5" / "_grid.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        df["elev_model"] = df["station_id"].map(lambda s: (meta.get(s) or {}).get("elevation"))
    else:
        df["elev_model"] = np.nan
    df["elev"] = df["elev_model"].fillna(df["elevation_m"])
    return df.set_index("station_id")


def station_files(dataset: str, station_id: str) -> list[Path]:
    folder = HISTORY / dataset / station_id
    return sorted(folder.glob("*.parquet")) if folder.exists() else []


def load_hourly(dataset: str, station_id: str, years: list[int] | range | None = None) -> pd.DataFrame | None:
    """Dữ liệu giờ gốc, index UTC. Trả về None nếu chưa tải."""
    files = station_files(dataset, station_id)
    if years is not None:
        files = [f for f in files if f.stem.isdigit() and int(f.stem) in set(years)]
    if not files:
        return None
    return pd.concat([pd.read_parquet(f) for f in files]).sort_index()


def local_index(df: pd.DataFrame) -> pd.DatetimeIndex:
    """Giờ Việt Nam (naive) từ index UTC."""
    return (df.index + VN_OFFSET).tz_localize(None)


def coverage() -> pd.DataFrame:
    """Ma trận (trạm × năm) = số file đã tải cho từng bộ dữ liệu."""
    rows = []
    for dataset in ("era5", "cams"):
        root = HISTORY / dataset
        if not root.exists():
            continue
        for folder in root.iterdir():
            if folder.is_dir():
                for f in folder.glob("*.parquet"):
                    if f.stem.isdigit():
                        rows.append({"dataset": dataset, "station_id": folder.name, "year": int(f.stem)})
    return pd.DataFrame(rows, columns=["dataset", "station_id", "year"])


# ------------------------------------------------------------------ tổng hợp
def _daily(df: pd.DataFrame, dataset: str) -> pd.DataFrame:
    loc = local_index(df)
    d = df.assign(date=loc.normalize(), hour=loc.hour)
    g = d.groupby("date")
    if dataset == "era5":
        out = pd.DataFrame({
            "tmean": g["temperature_2m"].mean(),
            "tmax": g["temperature_2m"].max(),
            "tmin": g["temperature_2m"].min(),
            "rh_mean": g["relative_humidity_2m"].mean(),
            "rh_min": g["relative_humidity_2m"].min(),
            "precip": g["precipitation"].sum(min_count=1),
            "precip_max_1h": g["precipitation"].max(),
            "wind_mean": g["wind_speed_10m"].mean(),
            "gust_max": g["wind_gusts_10m"].max(),
            "pres_mean": g["surface_pressure"].mean(),
            "pres_min": g["surface_pressure"].min(),
            "n_hours": g["temperature_2m"].count(),
        })
        at14 = d[d["hour"] == 14].set_index("date")
        out["t_14"] = at14["temperature_2m"]
        out["rh_14"] = at14["relative_humidity_2m"]
        out = out[out["n_hours"] >= 20]
    else:
        out = pd.DataFrame({
            "pm2_5": g["pm2_5"].mean(),
            "pm10": g["pm10"].mean(),
            "pm2_5_max": g["pm2_5"].max(),
            "n_hours": g["pm2_5"].count(),
        })
        out = out[out["n_hours"] >= 18]  # QĐ 1459: cần ≥ 3/4 số giờ để tính trung bình 24h
    out.index.name = "date"
    return out.astype({c: "float32" for c in out.columns if c != "n_hours"})


def _monthhour(df: pd.DataFrame) -> pd.DataFrame:
    loc = local_index(df)
    d = df.assign(year=loc.year, month=loc.month, hour=loc.hour)
    if "precipitation" in d:
        d["wet_hour"] = (d["precipitation"] >= 0.1).astype("float32")
    cols = [c for c in d.columns if c not in ("year", "month", "hour", "wind_direction_10m")]
    return d.groupby(["year", "month", "hour"])[cols].mean().astype("float32").reset_index()


def _windrose(df: pd.DataFrame) -> pd.DataFrame:
    from rwav_eda.theme import SEASONS

    loc = local_index(df)
    month_to_season = {m: name for name, (_, months) in SEASONS.items() for m in months}
    width = 360 / WIND_SECTORS
    sector = (((df["wind_direction_10m"] + width / 2) % 360) // width).astype("Int64")
    speed_bin = pd.cut(df["wind_speed_10m"], WIND_BINS, right=False, labels=WIND_BIN_LABELS)
    t = pd.DataFrame({"season": loc.month.map(month_to_season), "sector": sector.to_numpy(),
                      "speed": speed_bin.to_numpy()}).dropna()
    counts = t.groupby(["season", "sector", "speed"], observed=True).size().rename("hours").reset_index()
    counts["sector"] = counts["sector"].astype(int)
    return counts


def _signature(files: list[Path]) -> list:
    return [[f.name, f.stat().st_size, int(f.stat().st_mtime)] for f in files]


def build_cache(dataset: str = "era5", force: bool = False, verbose: bool = True) -> int:
    """Tạo/làm mới cache cho mọi trạm có dữ liệu. Trả về số trạm được (tái) xử lý."""
    out_dir = CACHE / dataset
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "_manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    n = 0
    for sid in stations().index:
        files = station_files(dataset, sid)
        if not files:
            continue
        sig = _signature(files)
        if not force and manifest.get(sid) == sig:
            continue
        df = pd.concat([pd.read_parquet(f) for f in files]).sort_index()
        _daily(df, dataset).to_parquet(out_dir / f"{sid}_daily.parquet")
        _monthhour(df).to_parquet(out_dir / f"{sid}_monthhour.parquet", index=False)
        if dataset == "era5":
            _windrose(df).to_parquet(out_dir / f"{sid}_windrose.parquet", index=False)
        manifest[sid] = sig
        manifest_path.write_text(json.dumps(manifest))
        n += 1
        if verbose:
            print(f"  cache {dataset} {sid}: {len(files)} năm", flush=True)
    if verbose:
        print(f"Cache {dataset}: cập nhật {n} trạm.")
    return n


def _concat(dataset: str, kind: str) -> pd.DataFrame:
    parts = []
    for f in sorted((CACHE / dataset).glob(f"*_{kind}.parquet")):
        sid = f.name[: -len(f"_{kind}.parquet")]
        part = pd.read_parquet(f)
        if kind == "daily":
            part = part.reset_index()
        part.insert(0, "station_id", sid)
        parts.append(part)
    if not parts:
        raise FileNotFoundError(f"Chưa có cache {dataset}/{kind}. Chạy rwav_eda.data.build_cache('{dataset}').")
    return pd.concat(parts, ignore_index=True)


def load_daily(dataset: str = "era5") -> pd.DataFrame:
    df = _concat(dataset, "daily")
    df["date"] = pd.to_datetime(df["date"])
    df["year"] = df["date"].dt.year
    df["month"] = df["date"].dt.month
    df["doy"] = df["date"].dt.dayofyear
    return df


def load_monthhour(dataset: str = "era5") -> pd.DataFrame:
    return _concat(dataset, "monthhour")


def load_windrose() -> pd.DataFrame:
    return _concat("era5", "windrose")


def with_meta(df: pd.DataFrame, cols=("name", "province", "region_code", "region_name", "macro", "lat", "lon",
                                       "elev", "kind")) -> pd.DataFrame:
    meta = stations()[list(cols)]
    return df.join(meta, on="station_id")


def years_available(daily: pd.DataFrame, min_days: int = 330) -> pd.Series:
    """Số năm 'đủ' (≥ min_days ngày) của từng trạm."""
    per_year = daily.groupby(["station_id", "year"]).size()
    return (per_year >= min_days).groupby("station_id").sum()
