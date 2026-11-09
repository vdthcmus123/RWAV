from datetime import date

import backfill_history as bf
import pytest

from rwav_common.openmeteo import RateLimited
from rwav_common.ratelimit import BudgetExhausted, WeightedRateLimiter
from rwav_common.stations import load_stations

STATIONS = load_stations()
TODAY = date(2026, 11, 9)


def test_plan_order_and_size():
    plan = bf.build_plan(STATIONS, {"era5", "cams"}, 1995, 2024, TODAY)
    era5 = [t for t in plan if t.dataset == "era5"]
    cams = [t for t in plan if t.dataset == "cams"]
    assert len(era5) == 66 * 30
    assert len(cams) == 66 * 4                       # 2022 (từ T8), 2023, 2024, 2025
    assert plan[0].dataset == "cams"
    first_era5 = era5[:66]
    assert {t.year for t in first_era5} == {2024}    # năm gần nhất cho mọi điểm trước
    assert first_era5[0].station.kind == "province_center"
    assert era5[-1].station.kind == "grid" and era5[-1].year == 1995
    assert len({(t.dataset, t.station.station_id, t.year) for t in plan}) == len(plan)


def test_cams_first_year_starts_august():
    plan = bf.build_plan(STATIONS[:1], {"cams"}, 1995, 2024, TODAY)
    t2022 = [t for t in plan if t.year == 2022][0]
    assert t2022.start == date(2022, 8, 1) and t2022.n_days == 153


def test_total_weight_estimate():
    plan = bf.build_plan(STATIONS, {"era5"}, 1995, 2024, TODAY)
    total = sum(t.weight for t in plan)
    assert 35_000 < total < 37_000                   # ≈ 4,5 ngày với 8.000 lượt/ngày


class FakeFetch:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def __call__(self, url, params):
        self.calls += 1
        return self.responses.pop(0)


def era5_body(task):
    n = task.n_days * 24
    t0 = int(__import__("datetime").datetime(task.year, 1, 1, tzinfo=__import__("datetime").UTC).timestamp())
    hourly = {"time": [t0 + 3600 * i for i in range(n)]}
    for v in task.variables:
        hourly[v] = [1.0] * n
    return {"latitude": 21.0, "longitude": 105.75, "elevation": 10.0, "hourly": hourly}


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(bf, "DATA_DIR", tmp_path)
    saved = {}
    monkeypatch.setattr(bf, "save_chunk", lambda df, path: saved.setdefault(path, df))
    monkeypatch.setattr(bf.time, "sleep", lambda s: None)
    return saved


def limiter():
    return WeightedRateLimiter([(60, 500), (3600, 4500), (86400, 9000)])


def test_run_task_retries_after_minute_429(sandbox):
    task = bf.build_plan(STATIONS[:1], {"era5"}, 2024, 2024, TODAY)[0]
    fetch = FakeFetch([
        (429, {"error": True, "reason": "Minutely API request limit exceeded"}),
        (200, era5_body(task)),
    ])
    hours = bf.run_task(task, fetch, limiter(), log=lambda m: None)
    assert hours == 366 * 24 and fetch.calls == 2
    assert task.path in sandbox


def test_run_task_daily_429_stops(sandbox):
    task = bf.build_plan(STATIONS[:1], {"era5"}, 2024, 2024, TODAY)[0]
    fetch = FakeFetch([(429, {"error": True, "reason": "Daily API request limit exceeded"})])
    with pytest.raises(BudgetExhausted):
        bf.run_task(task, fetch, limiter(), log=lambda m: None)


def test_run_task_rejects_short_response(sandbox):
    task = bf.build_plan(STATIONS[:1], {"era5"}, 2024, 2024, TODAY)[0]
    body = era5_body(task)
    for k in body["hourly"]:
        body["hourly"][k] = body["hourly"][k][:-24]
    with pytest.raises(bf.OpenMeteoError, match="cần"):
        bf.run_task(task, FakeFetch([(200, body)]), limiter(), log=lambda m: None)
    assert not sandbox


def test_rate_limited_is_openmeteo_error():
    assert issubclass(RateLimited, bf.OpenMeteoError)
