"""Test cho package notebooks/rwav_eda (phần tính toán, không test hình)."""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "notebooks"))

from rwav_eda import aqi, stats  # noqa: E402
from rwav_eda.facts import FactBook  # noqa: E402


# ------------------------------------------------------------------ VN_AQI (QĐ 1459/QĐ-TCMT)
@pytest.mark.parametrize(
    "pm25,expected",
    [(0, 0), (25, 50), (50, 100), (80, 150), (150, 200), (250, 300), (350, 400), (500, 500), (37.5, 75), (600, 500)],
)
def test_pm25_breakpoints(pm25, expected):
    assert aqi.sub_index([pm25], "pm2_5")[0] == expected


def test_pm10_breakpoints():
    assert list(aqi.sub_index([50, 150, 420], "pm10")) == [50, 100, 300]


def test_vn_aqi_is_max_and_handles_nan():
    out = aqi.vn_aqi(pm2_5=[30, np.nan, np.nan], pm10=[200, 40, np.nan])
    assert out[0] == 125  # PM10 200 -> 125 > PM2.5 30 -> 60
    assert out[1] == 40
    assert np.isnan(out[2])


def test_category_and_level():
    cats = aqi.category([0, 50, 51, 151, 301])
    assert list(cats) == ["Tốt", "Tốt", "Trung bình", "Xấu", "Nguy hại"]
    assert list(aqi.level_index([10, 100, 101, 450])) == [0, 1, 2, 5]


# ------------------------------------------------------------------ thống kê
def test_sen_trend_detects_slope():
    rng = np.random.default_rng(0)
    x = np.arange(1995, 2025)
    y = 0.03 * x + rng.normal(0, 0.1, len(x))
    t = stats.sen_trend(x, y)
    assert t.per_decade == pytest.approx(0.3, abs=0.06)
    assert t.significant and t.lo < t.slope < t.hi


def test_mann_kendall_no_trend():
    rng = np.random.default_rng(1)
    _, p = stats.mann_kendall(rng.normal(size=30))
    assert p > 0.05


def test_gev_return_levels_monotonic():
    rng = np.random.default_rng(2)
    amax = 80 + 25 * rng.gumbel(size=40)
    lv = stats.return_level(stats.gev_fit(amax), [2, 10, 50, 100])
    assert np.all(np.diff(lv) > 0)
    T, x = stats.plotting_positions(amax)
    assert np.all(np.diff(T) > 0) and np.all(np.diff(x) >= 0)


def test_compass_and_winter_year():
    assert stats.compass(0) == "B" and stats.compass(225) == "TN" and stats.compass(359) == "B"
    d = pd.Series(pd.to_datetime(["2023-11-15", "2024-02-01", "2024-03-31", "2024-11-01"]))
    assert list(stats.winter_year(d)) == [2023, 2023, 2023, 2024]


def test_circular_mean():
    assert stats.circular_mean_deg([350, 10]) == pytest.approx(0, abs=1e-6) or \
        stats.circular_mean_deg([350, 10]) == pytest.approx(360, abs=1e-6)


# ------------------------------------------------------------------ facts
def test_factbook_roundtrip(tmp_path, monkeypatch):
    import rwav_eda.facts as fm

    monkeypatch.setattr(fm, "FACTS_DIR", tmp_path)
    fb = FactBook("99_test")
    fb.add("trend", "national", "Câu A", value=np.float32(1.23456), n=np.int64(3), when=pd.Timestamp("2024-09-07"))
    fb.add("trend", "national", "Câu A", value=2.0)  # chạy lại cell -> thay, không nhân bản
    with pytest.raises(ValueError):
        fb.add("khong_hop_le", "national", "x")
    path = fb.save()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data["facts"]) == 1 and data["facts"][0]["metrics"] == {"value": 2.0}


def test_load_insight_facts_reader(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import load_insight_facts as lif

    (tmp_path / "a.json").write_text(json.dumps({"source_notebook": "01_x", "facts": [
        {"topic": "trend", "scope": "national", "statement": "s", "metrics": {}}]}), encoding="utf-8")
    groups = lif.read_all(tmp_path)
    assert list(groups) == ["01_x"] and len(groups["01_x"]) == 1
    (tmp_path / "b.json").write_text(json.dumps({"facts": [{"topic": "x"}]}), encoding="utf-8")
    with pytest.raises(ValueError):
        lif.read_all(tmp_path)


# ------------------------------------------------------------------ tổng hợp ngày (không cần parquet)
def test_daily_aggregation_local_day():
    from rwav_eda.data import _daily

    idx = pd.date_range("2024-01-01 00:00", periods=48, freq="h", tz="UTC")
    df = pd.DataFrame({
        "temperature_2m": np.arange(48, dtype=float), "relative_humidity_2m": 80.0, "precipitation": 1.0,
        "wind_speed_10m": 5.0, "wind_gusts_10m": 10.0, "surface_pressure": 1010.0,
    }, index=idx)
    d = _daily(df, "era5")
    # ngày VN 01/01 = 17h UTC 31/12 .. 16h UTC 01/01 -> chỉ có 17 giờ (0..16) -> bị loại vì < 20 giờ
    assert pd.Timestamp("2024-01-01") not in d.index
    day2 = d.loc[pd.Timestamp("2024-01-02")]
    assert day2.n_hours == 24 and day2.tmin == 17 and day2.tmax == 40 and day2.precip == 24
    assert day2.t_14 == 14 + 24 - 7  # 14h VN ngày 02/01 = 07h UTC ngày 02/01 = phần tử 31
