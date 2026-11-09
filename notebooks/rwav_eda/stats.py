"""Thống kê dùng trong EDA: xu hướng (Sen + Mann–Kendall), cực trị (GEV), tiện ích khác."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats


@dataclass(frozen=True)
class Trend:
    slope: float          # đơn vị / năm (Theil–Sen)
    lo: float             # khoảng tin cậy 95% của slope
    hi: float
    p_value: float        # Mann–Kendall (2 phía)
    n: int

    @property
    def per_decade(self) -> float:
        return self.slope * 10

    @property
    def significant(self) -> bool:
        return self.p_value < 0.05


def mann_kendall(y: np.ndarray) -> tuple[float, float]:
    """Kiểm định Mann–Kendall (có hiệu chỉnh giá trị trùng). Trả về (S, p)."""
    y = np.asarray(y, dtype=float)
    y = y[~np.isnan(y)]
    n = len(y)
    if n < 4:
        return np.nan, np.nan
    s = np.sign(y[None, :] - y[:, None])[np.triu_indices(n, 1)].sum()
    _, counts = np.unique(y, return_counts=True)
    var = (n * (n - 1) * (2 * n + 5) - np.sum(counts * (counts - 1) * (2 * counts + 5))) / 18
    if var <= 0:
        return float(s), 1.0
    z = (s - np.sign(s)) / np.sqrt(var)
    return float(s), float(2 * stats.norm.sf(abs(z)))


def sen_trend(x: np.ndarray, y: np.ndarray) -> Trend:
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    ok = ~(np.isnan(x) | np.isnan(y))
    x, y = x[ok], y[ok]
    if len(x) < 4:
        return Trend(np.nan, np.nan, np.nan, np.nan, len(x))
    res = stats.theilslopes(y, x, alpha=0.95)
    _, p = mann_kendall(y[np.argsort(x)])
    return Trend(float(res.slope), float(res.low_slope), float(res.high_slope), p, len(x))


def gev_fit(annual_max: np.ndarray) -> tuple[float, float, float]:
    """Ước lượng GEV (shape c theo quy ước scipy, loc, scale)."""
    x = np.asarray(annual_max, dtype=float)
    x = x[~np.isnan(x)]
    return stats.genextreme.fit(x)


def return_level(params: tuple[float, float, float], periods) -> np.ndarray:
    c, loc, scale = params
    p = 1 - 1 / np.asarray(periods, dtype=float)
    return stats.genextreme.ppf(p, c, loc=loc, scale=scale)


def return_level_ci(annual_max: np.ndarray, periods, n_boot: int = 300, seed: int = 0) -> np.ndarray:
    """Khoảng tin cậy 90% của mức lặp lại bằng bootstrap tham số. Shape (2, len(periods))."""
    rng = np.random.default_rng(seed)
    x = np.asarray(annual_max, dtype=float)
    x = x[~np.isnan(x)]
    params = gev_fit(x)
    sims = []
    for _ in range(n_boot):
        sample = stats.genextreme.rvs(*params, size=len(x), random_state=rng)
        try:
            sims.append(return_level(stats.genextreme.fit(sample), periods))
        except Exception:  # noqa: BLE001
            continue
    sims = np.asarray(sims)
    return np.nanpercentile(sims, [5, 95], axis=0)


def plotting_positions(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Chu kỳ lặp lại thực nghiệm (Gringorten) cho chuỗi cực đại năm."""
    x = np.sort(np.asarray(x, dtype=float)[~np.isnan(x)])
    n = len(x)
    rank = np.arange(1, n + 1)
    p_exceed = 1 - (rank - 0.44) / (n + 0.12)
    return 1 / p_exceed, x


def circular_mean_deg(deg: np.ndarray, weights: np.ndarray | None = None) -> float:
    r = np.deg2rad(np.asarray(deg, dtype=float))
    w = np.ones_like(r) if weights is None else np.asarray(weights, dtype=float)
    return float(np.rad2deg(np.arctan2((w * np.sin(r)).sum(), (w * np.cos(r)).sum())) % 360)


COMPASS_16 = ["B", "BĐB", "ĐB", "ĐĐB", "Đ", "ĐĐN", "ĐN", "NĐN", "N", "NTN", "TN", "TTN", "T", "TTB", "TB", "BTB"]


def compass(deg: float) -> str:
    """Hướng gió tiếng Việt (B = Bắc, Đ = Đông, N = Nam, T = Tây)."""
    return COMPASS_16[int(((deg % 360) + 11.25) // 22.5) % 16]


def winter_year(dates: pd.Series) -> pd.Series:
    """Mùa đông 11/Y–3/Y+1 được gán nhãn năm Y (VD 'đông 2023–24' = 2023)."""
    return dates.dt.year.where(dates.dt.month >= 11, dates.dt.year - 1)
