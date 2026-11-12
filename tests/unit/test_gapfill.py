"""Lấp khoảng trống dữ liệu khi hệ thống bị tắt."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from rwav_common.stations import load_stations
from services.ingestor.gapfill import fill_gaps, hourly_rows, plan_rows, upsert_sql, with_aqi

ST = load_stations()[:2]
NOW = datetime(2026, 11, 12, 8, 30, tzinfo=UTC)
END = int(NOW.timestamp() // 3600 * 3600)


def body(vars_, hours, value):
    times = [END - 3600 * k for k in range(hours, -1, -1)]
    item = {"hourly": {"time": times, **{v: [value] * len(times) for v in vars_}}}
    return [item for _ in ST]


def test_hourly_rows_and_aqi():
    rows = hourly_rows([{"hourly": {"time": [0, 3600], "pm2_5": [50.0, None], "pm10": [70.0, float("nan")]}}],
                       ["pm2_5", "pm10"])
    assert rows == [{0: {"pm2_5": 50.0, "pm10": 70.0}, 3600: {"pm2_5": None, "pm10": None}}]
    aq = {h * 3600: {"pm2_5": 60.0, "pm10": 80.0} for h in range(5)}
    a = with_aqi(aq)
    assert a[0] is None and a[3600] is not None and a[4 * 3600] == a[3600]   # cần ≥ 2/3 giờ gần nhất


def test_plan_only_fills_missing_parts():
    w = [{END - 3600: {"temperature_2m": 25.0}, END - 7200: {"temperature_2m": 24.0}} for _ in ST]
    a = [{END - 3600: {"pm2_5": 30.0, "pm10": 40.0}, END - 7200: {"pm2_5": 30.0, "pm10": 40.0}} for _ in ST]
    have = {(ST[0].station_id, END - 3600): (True, True), (ST[0].station_id, END - 7200): (False, True)}
    rows = plan_rows(ST, w, a, have, END - 7200, END)
    got = {(r["station_id"], r["h"]): r["metrics"] for r in rows}
    assert (ST[0].station_id, END - 3600) not in got                       # đủ cả hai -> bỏ
    assert got[(ST[0].station_id, END - 7200)] == {"temperature_2m": 24.0}   # chỉ thiếu thời tiết
    assert "pm2_5" in got[(ST[1].station_id, END - 3600)] and "aqi" in got[(ST[1].station_id, END - 3600)]
    sql, cols = upsert_sql()
    assert "COALESCE(observations.aqi, EXCLUDED.aqi)" in sql and "relative_humidity" in cols


class FakeConn:
    def __init__(self, store):
        self.store = store

    async def fetch(self, sql, *a):
        return [{"station_id": ST[0].station_id, "h": END - 3600, "w": True, "a": True}]

    async def executemany(self, sql, args):
        self.store["rows"] = list(args)

    async def execute(self, sql, *a):
        self.store.setdefault("refresh", []).append(sql)


class FakePool:
    def __init__(self):
        self.store = {}

    def acquire(self):
        pool = self

        class Ctx:
            async def __aenter__(self):
                return FakeConn(pool.store)

            async def __aexit__(self, *e):
                return False
        return Ctx()


def test_fill_gaps_end_to_end_with_fake_api():
    calls = []

    async def fetch(url, params):
        calls.append((url, params))
        if "air-quality" in url:
            return 200, body(["pm2_5", "pm10"], 80, 20.0)
        return 200, body(["temperature_2m", "relative_humidity_2m", "precipitation", "wind_speed_10m",
                          "wind_gusts_10m", "wind_direction_10m", "surface_pressure"], 80, 26.0)

    pool = FakePool()
    res = asyncio.run(fill_gaps(fetch, pool, ST, hours=3, now=NOW))
    assert res["missing_hours"] == 5 and res["written"] == 5                  # 2 điểm × 3 giờ − 1 giờ đã đủ
    assert calls[0][1]["past_days"] == "2" and len(calls) == 2
    assert all(r[1] < NOW for r in pool.store["rows"]) and len(pool.store["refresh"]) == 2


def test_auto_hours_from_last_data():
    from datetime import timedelta

    from services.ingestor.gapfill import MAX_HOURS, auto_hours

    class Conn:
        def __init__(self, last):
            self.last = last

        async def fetchval(self, sql):
            return self.last

    class Pool:
        def __init__(self, last):
            self.last = last

        def acquire(self):
            last = self.last

            class Ctx:
                async def __aenter__(self):
                    return Conn(last)

                async def __aexit__(self, *e):
                    return False
            return Ctx()

    assert asyncio.run(auto_hours(Pool(None), 72, NOW)) == 72
    assert asyncio.run(auto_hours(Pool(NOW - timedelta(hours=5)), 72, NOW)) == 72          # lỗ nhỏ: vẫn quét 72 giờ
    assert asyncio.run(auto_hours(Pool(NOW - timedelta(days=10)), 72, NOW)) == 242          # tắt 10 ngày
    assert asyncio.run(auto_hours(Pool(NOW - timedelta(days=200)), 72, NOW)) == MAX_HOURS   # tối đa 92 ngày
