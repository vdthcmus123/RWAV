import numpy as np
import pandas as pd
import pytest
from rwav_common.climatology import add_derived, compute_climatology


def synthetic(years=(2020, 2021), seed=0):
    idx = pd.date_range(f"{years[0]}-01-01", f"{years[-1]}-12-31 23:00", freq="h", tz="UTC", name="time")
    local_hour = (idx.hour + 7) % 24
    rng = np.random.default_rng(seed)
    temp = 25 + 5 * np.sin(2 * np.pi * (local_hour - 9) / 24) + rng.normal(0, 1, len(idx))
    precip = np.zeros(len(idx))
    precip[::48] = 2.0  # cứ 48 giờ mưa 2 mm
    wd = rng.uniform(0, 360, len(idx))
    return pd.DataFrame(
        {"temperature_2m": temp, "precipitation": precip, "wind_direction_10m": wd}, index=idx
    ).astype("float32")


def test_shape_and_columns():
    clim = compute_climatology(synthetic(), "VN-HN-001")
    assert set(clim["metric"]) == {"temperature_2m", "precipitation", "precipitation_24h"}
    assert len(clim) == 3 * 12 * 24
    assert list(clim.columns[:4]) == ["station_id", "metric", "month", "hour"]


def test_local_hour_alignment():
    clim = compute_climatology(synthetic(), "VN-HN-001")
    t = clim[(clim.metric == "temperature_2m") & (clim.month == 6)].set_index("hour")["mean"]
    assert t.idxmax() == 15       # đỉnh sin tại 15h giờ VN (9 + 6)
    assert t.idxmin() == 3
    assert t[15] == pytest.approx(30, abs=0.3)


def test_quantiles_monotonic_and_std():
    clim = compute_climatology(synthetic(), "VN-HN-001")
    t = clim[clim.metric == "temperature_2m"]
    assert (t.p01 <= t.p05).all() and (t.p05 <= t.p50).all() and (t.p95 <= t.p99).all()
    assert t["std"].between(0.8, 1.3).all()


def test_precipitation_24h():
    df = add_derived(synthetic())
    p24 = df["precipitation_24h"].dropna()
    assert set(np.round(p24.unique(), 3)) <= {0.0, 2.0}
    assert df["precipitation_24h"].iloc[:23].isna().all()


def test_precip_24h_respects_gaps():
    df = synthetic()
    df = df.drop(df.index[100:110])           # thiếu 10 giờ
    out = add_derived(df)
    # các giờ ngay sau khoảng trống không đủ 24 giờ liên tục -> NaN chứ không cộng lệch
    assert out.loc[df.index[100]:, "precipitation_24h"].iloc[0:5].isna().all()


def test_year_filter_and_min_samples():
    clim = compute_climatology(synthetic((2020, 2021)), "VN-X", year_from=2021, year_to=2021)
    n = clim[(clim.metric == "temperature_2m") & (clim.month == 1) & (clim.hour == 12)]["n_samples"].item()
    assert n == 31
    none = compute_climatology(synthetic((2020, 2020)), "VN-X", min_samples=100)
    assert none.empty


def test_to_records_native_types():
    import build_climatology as bc

    clim = compute_climatology(synthetic(), "VN-HN-001")
    clim.loc[0, "std"] = np.nan
    cols = ["station_id", "metric", "month", "hour", "mean", "std", "n_samples"]
    rec = bc.to_records(clim, cols)
    assert rec[0][5] is None
    assert all(type(v) in (str, int, float, type(None)) for v in rec[0])
