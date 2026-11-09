"""Sinh dữ liệu lịch sử GIẢ LẬP (chỉ để test/chạy thử notebook, KHÔNG dùng cho phân tích).

Mô phỏng thô các đặc điểm khí hậu VN để biểu đồ có hình dạng hợp lý:
biên độ nhiệt năm tăng theo vĩ độ, giảm nhiệt theo độ cao, gió Lào ở Bắc Trung Bộ,
mùa mưa muộn ở Trung Bộ, gió mùa ĐB/TN, một cơn bão kiểu Yagi (9/2024), bụi mùa đông miền Bắc.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

ERA5_VARS = ["temperature_2m", "relative_humidity_2m", "precipitation", "wind_speed_10m", "wind_gusts_10m",
             "wind_direction_10m", "surface_pressure"]

# tỉ lệ mưa theo tháng (tổng = 1) cho 3 kiểu mùa mưa
RAIN_NORTH = np.array([1, 1.5, 2.5, 5, 11, 14, 16, 17, 13, 7, 3, 1.5])
RAIN_CENTRAL = np.array([4, 2, 1.5, 1.5, 3, 3, 3, 5, 14, 26, 24, 12])
RAIN_SOUTH = np.array([0.5, 0.3, 1, 3, 10, 13, 13, 13, 14, 14, 7, 2])


def _station_series(st: pd.Series, years: range, rng: np.random.Generator) -> pd.DataFrame:
    idx = pd.date_range(f"{years[0]}-01-01", f"{years[-1]}-12-31 23:00", freq="h", tz="UTC", name="time")
    loc = idx + pd.Timedelta(hours=7)
    n = len(idx)
    lat, lon, elev, reg = st.lat, st.lon, float(st.elevation_m or 0), st.region_code
    doy = loc.dayofyear.to_numpy()
    hour = loc.hour.to_numpy()
    month = loc.month.to_numpy()
    yrs = (loc.year.to_numpy() - 2000) + doy / 365

    # ---- nhiệt độ
    t_mean = 27.6 - 0.33 * (lat - 9) - 6.0 * elev / 1000
    amp = max(0.8, 0.85 * (lat - 8.5))
    peak = 115 + 6.5 * (lat - 8.5)
    seasonal = amp * np.cos(2 * np.pi * (doy - peak) / 365.25)
    diurnal = (3.2 + 0.08 * (lat - 8)) * np.cos(2 * np.pi * (hour - 14) / 24)
    n_days = n // 24 + 2
    synoptic_d = np.zeros(n_days)
    e = rng.normal(0, 1.1 + 0.08 * (lat - 8), n_days)
    for i in range(1, n_days):
        synoptic_d[i] = 0.75 * synoptic_d[i - 1] + e[i]
    synoptic = np.repeat(synoptic_d, 24)[:n]
    trend = 0.028 * yrs
    temp = t_mean + seasonal + diurnal + synoptic + trend + rng.normal(0, 0.5, n)

    rh = 82 - 3.0 * diurnal - 1.5 * synoptic + 4 * np.cos(2 * np.pi * (doy - 230) / 365) + rng.normal(0, 4, n)
    if reg == "btb":  # gió Lào: ngày nóng khô tháng 5–8
        lao_days = rng.random(n_days) < 0.28
        lao = np.repeat(lao_days, 24)[:n] & np.isin(month, [5, 6, 7, 8])
        temp = temp + lao * (3.0 + 1.2 * (diurnal > 0))
        rh = rh - lao * 25

    # ---- mưa
    pattern = RAIN_CENTRAL if reg in ("btb", "ttb") else RAIN_SOUTH if reg in ("nb", "tn", "ntb") else RAIN_NORTH
    annual = 1500 + 900 * (reg in ("ttb",)) + 400 * (elev > 800) + rng.normal(0, 100)
    month_mm = annual * pattern / pattern.sum()
    p_wet = np.clip(month_mm[month - 1] / 400, 0.01, 0.35)
    if reg in ("nb", "tn"):
        p_wet = p_wet * (1 + 1.4 * np.exp(-((hour - 16) ** 2) / 8))
    wet = rng.random(n) < p_wet
    amount = rng.gamma(0.6, 1, n) * month_mm[month - 1] / 160
    precip = np.where(wet, amount, 0.0)
    precip = np.round(np.clip(precip, 0, 150), 1)

    # ---- gió
    north = lat > 15
    winter = np.isin(month, [11, 12, 1, 2, 3])
    base_dir = np.where(winter, 40 if north else 70, 200 if north else 250)
    wdir = (base_dir + rng.normal(0, 40, n)) % 360
    speed = np.exp(rng.normal(np.log(9 + 4 * (elev < 50) * (lon > 108)), 0.45, n)) * (1 + 0.25 * (diurnal > 0))
    gust = speed * rng.uniform(1.5, 2.1, n)
    pres = 1011 - 0.115 * elev + 5 * np.cos(2 * np.pi * (doy - 15) / 365) + 1.2 * np.cos(2 * np.pi * (hour - 10) / 12)
    pres = pres + rng.normal(0, 1.0, n)

    # ---- bão kiểu Yagi 6–8/9/2024 (UTC)
    if 20.3 <= lat <= 22 and 105.3 <= lon <= 108.2:
        center = pd.Timestamp("2024-09-07 08:00", tz="UTC")
        dist = np.hypot(lat - 20.95, lon - 107.0)
        dt_h = (idx - center).total_seconds().to_numpy() / 3600
        s = np.exp(-(dt_h**2) / (2 * 9**2)) * np.exp(-dist / 0.9)
        speed = speed + 85 * s
        gust = gust + 150 * s
        precip = precip + np.where(np.abs(dt_h) < 30, 22 * np.exp(-(dt_h**2) / (2 * 14**2)) * np.exp(-dist / 1.5), 0)
        pres = pres - 50 * s
        wdir = np.where(s > 0.05, (wdir + 120 * np.sign(dt_h)) % 360, wdir)

    df = pd.DataFrame({
        "temperature_2m": temp, "relative_humidity_2m": np.clip(rh, 12, 100), "precipitation": precip,
        "wind_speed_10m": speed, "wind_gusts_10m": gust, "wind_direction_10m": wdir, "surface_pressure": pres,
    }, index=idx).astype("float32")
    return df


def _cams_series(st: pd.Series, met: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    met = met.loc["2022-08-01":"2025-12-31 23:00"]
    loc = met.index + pd.Timedelta(hours=7)
    month, hour = loc.month.to_numpy(), loc.hour.to_numpy()
    north = st.lat > 19
    urban = st.station_id.endswith("-001")
    winter_boost = (38 if north else 12) * np.clip(np.cos(2 * np.pi * (month - 1) / 12), 0, None) ** 1.5
    base = 14 + 10 * urban + winter_boost
    diurnal = 1 + 0.25 * np.exp(-((hour - 8) ** 2) / 4) + 0.35 * np.exp(-((hour - 21) ** 2) / 6)
    wind = met["wind_speed_10m"].to_numpy()
    rain = met["precipitation"].to_numpy()
    days = len(met) // 24 + 2
    ep = np.zeros(days)
    z = rng.normal(0, 0.35, days)
    for i in range(1, days):
        ep[i] = 0.8 * ep[i - 1] + z[i]
    episode = np.exp(np.repeat(ep, 24)[: len(met)])
    pm25 = base * diurnal * episode * (12 / (wind + 6)) * np.where(rain > 0.5, 0.6, 1.0)
    pm25 = pm25 * rng.lognormal(0, 0.12, len(met))
    pm10 = pm25 * (1.45 + 0.25 * np.isin(month, [3, 4]) + rng.normal(0, 0.05, len(met)))
    return pd.DataFrame({"pm2_5": pm25, "pm10": pm10}, index=met.index).astype("float32")


def generate(root: Path, stations: pd.DataFrame, years=range(2010, 2025), seed: int = 7,
             writer=None) -> None:
    """Ghi file theo đúng cấu trúc data/history/<dataset>/<trạm>/<năm>.parquet."""
    writer = writer or (lambda df, p: df.to_parquet(p))
    rng = np.random.default_rng(seed)
    grid = {}
    for sid, st in stations.iterrows():
        st = st.copy()
        st["station_id"] = sid
        met = _station_series(st, years, rng)
        for y, part in met.groupby(met.index.year):
            p = root / "era5" / sid / f"{y}.parquet"
            p.parent.mkdir(parents=True, exist_ok=True)
            writer(part, p)
        grid[sid] = {"lat": st.lat, "lon": st.lon, "elevation": float(st.elevation_m or 0)}
        if years[-1] >= 2024:
            met_ext = pd.concat([met, _station_series(st, range(2025, 2026), rng)])
            cams = _cams_series(st, met_ext, rng)
            for y, part in cams.groupby(cams.index.year):
                p = root / "cams" / sid / f"{y}.parquet"
                p.parent.mkdir(parents=True, exist_ok=True)
                writer(part, p)
    (root / "era5" / "_grid.json").write_text(json.dumps(grid))
