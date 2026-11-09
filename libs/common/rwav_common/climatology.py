"""Tính khí hậu nền (climatology) theo (tháng, giờ địa phương) cho một trạm.

Quy ước:
- Giờ địa phương = UTC+7 (Việt Nam không dùng giờ mùa hè), nên `hour` trong bảng là giờ VN.
- Mỗi ô (tháng, giờ) gồm ~30 năm × ~30 ngày ≈ 900 mẫu.
- `precipitation_24h` = tổng mưa trượt 24 giờ kết thúc tại giờ đó (khớp ngưỡng "mưa 24h ≥ 50 mm").
- Hướng gió (biến vòng tròn) không tính mean/std, nên bị loại khỏi climatology.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pandas as pd

VN_UTC_OFFSET_HOURS = 7
QUANTILES = {"p01": 0.01, "p05": 0.05, "p50": 0.50, "p95": 0.95, "p99": 0.99}
STAT_COLUMNS = ["mean", "std", *QUANTILES, "n_samples"]
EXCLUDED = {"wind_direction_10m"}
DERIVED = {"precipitation_24h"}


def add_derived(df: pd.DataFrame) -> pd.DataFrame:
    """Thêm các biến dẫn xuất. `df` có DatetimeIndex UTC theo giờ."""
    import pandas as pd

    out = df.copy()
    if "precipitation" in out:
        # reindex để khoảng trống trong chuỗi không làm tổng trượt bị lệch thời gian
        full = pd.date_range(out.index.min(), out.index.max(), freq="h", name=out.index.name)
        p = out["precipitation"].reindex(full)
        p24 = p.rolling(24, min_periods=24).sum()
        out["precipitation_24h"] = p24.reindex(out.index).astype("float32")
    return out


def compute_climatology(
    df: pd.DataFrame,
    station_id: str,
    year_from: int | None = None,
    year_to: int | None = None,
    min_samples: int = 30,
) -> pd.DataFrame:
    """Trả về DataFrame dạng dài: station_id, metric, month, hour, mean, std, p01…p99, n_samples."""
    import pandas as pd

    df = add_derived(df.sort_index())
    local = df.index + pd.Timedelta(hours=VN_UTC_OFFSET_HOURS)
    years = local.year
    mask = pd.Series(True, index=df.index)
    if year_from is not None:
        mask &= years >= year_from
    if year_to is not None:
        mask &= years <= year_to
    df = df[mask.to_numpy()]
    local = local[mask.to_numpy()]

    metrics = [c for c in df.columns if c not in EXCLUDED]
    long = (
        df[metrics]
        .assign(month=local.month.astype("int16"), hour=local.hour.astype("int16"))
        .melt(id_vars=["month", "hour"], var_name="metric", value_name="value")
        .dropna(subset=["value"])
    )
    long["value"] = long["value"].astype("float64")
    g = long.groupby(["metric", "month", "hour"], sort=True)["value"]
    stats = g.agg(mean="mean", std="std", n_samples="count")
    q = g.quantile(list(QUANTILES.values())).unstack()
    q.columns = list(QUANTILES)
    res = stats.join(q).reset_index()
    res = res[res["n_samples"] >= min_samples]
    res.insert(0, "station_id", station_id)
    res["n_samples"] = res["n_samples"].astype("int32")
    return res[["station_id", "metric", "month", "hour", *STAT_COLUMNS]].reset_index(drop=True)
