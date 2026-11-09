"""Chỉ số chất lượng không khí Việt Nam (VN_AQI) theo Quyết định 1459/QĐ-TCMT (2019).

AQI ngày của bụi tính từ trung bình 24 giờ theo bảng BP_i và công thức nội suy tuyến tính:
    AQI_x = (I_{i+1} − I_i) / (BP_{i+1} − BP_i) · (C_x − BP_i) + I_i
VN_AQI = max(AQI_PM2.5, AQI_PM10) (bản EDA này chỉ có PM từ CAMS, không có O3/NO2/SO2/CO).

Ngưỡng quy chuẩn (QCVN 05:2023/BTNMT): PM2.5 24h 50 µg/m³ (45 từ 01/01/2026), năm 25;
PM10 24h 100, năm 50. Khuyến nghị WHO 2021: PM2.5 24h 15, năm 5.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from rwav_eda.theme import AQI_LEVELS

I_BREAKS = np.array([0, 50, 100, 150, 200, 300, 400, 500], dtype=float)
BP = {
    "pm2_5": np.array([0, 25, 50, 80, 150, 250, 350, 500], dtype=float),
    "pm10": np.array([0, 50, 150, 250, 350, 420, 500, 600], dtype=float),
}

QCVN_24H = {"pm2_5": 50.0, "pm10": 100.0}
QCVN_24H_2026 = {"pm2_5": 45.0, "pm10": 100.0}
QCVN_YEAR = {"pm2_5": 25.0, "pm10": 50.0}
WHO_24H = {"pm2_5": 15.0, "pm10": 45.0}
WHO_YEAR = {"pm2_5": 5.0, "pm10": 15.0}


def sub_index(conc, pollutant: str) -> np.ndarray:
    """AQI của một thông số (mảng). Nồng độ > BP cao nhất -> 500."""
    c = np.asarray(conc, dtype=float)
    bp = BP[pollutant]
    out = np.interp(c, bp, I_BREAKS)
    out[c > bp[-1]] = 500
    out[np.isnan(c)] = np.nan
    return np.round(out)


def vn_aqi(pm2_5=None, pm10=None) -> np.ndarray:
    parts = []
    if pm2_5 is not None:
        parts.append(sub_index(pm2_5, "pm2_5"))
    if pm10 is not None:
        parts.append(sub_index(pm10, "pm10"))
    if not parts:
        raise ValueError("Cần ít nhất PM2.5 hoặc PM10")
    stacked = np.vstack(parts)
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # cột toàn NaN -> NaN là đúng ý
        return np.where(np.all(np.isnan(stacked), axis=0), np.nan, np.nanmax(stacked, axis=0))


def category(aqi) -> pd.Categorical:
    """Mức VN_AQI (Tốt … Nguy hại) dạng Categorical có thứ tự."""
    labels = [lab for _, lab, _ in AQI_LEVELS]
    bins = [-0.1] + [u for u, _, _ in AQI_LEVELS]
    return pd.cut(np.asarray(aqi, dtype=float), bins=bins, labels=labels, right=True, ordered=True)


def level_index(aqi) -> np.ndarray:
    """0..5 tương ứng 6 mức, NaN giữ nguyên."""
    a = np.asarray(aqi, dtype=float)
    idx = np.searchsorted([u for u, _, _ in AQI_LEVELS], a, side="left").astype(float)
    idx = np.clip(idx, 0, len(AQI_LEVELS) - 1)
    idx[np.isnan(a)] = np.nan
    return idx
