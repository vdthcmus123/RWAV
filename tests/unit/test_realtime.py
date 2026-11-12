"""Tuần 4: parse realtime Open-Meteo, ingestor, db-sink (gộp lô), simulator. Không cần Kafka/DB."""

import asyncio
from datetime import UTC, datetime

import pytest

from rwav_common.openmeteo import CURRENT_AQ, CURRENT_WEATHER, OpenMeteoError, parse_current
from rwav_common.ratelimit import WeightedRateLimiter
from rwav_common.schemas import Observation
from rwav_common.stations import load_stations
from services.db_sink.writer import COLUMNS, METRIC_COLS, UPSERT_SQL, merge_batch, to_records
from services.ingestor.main import next_run
from services.ingestor.source import KIND_AQ, KIND_WEATHER, OpenMeteoRealtime, realtime_weight
from services.simulator.model import ClimLookup, Simulator

T0 = 1_762_000_200  # mốc 15 phút (UTC)
STATIONS = load_stations()


def weather_item(t=T0, lat=21.0, temp=25.0, precip=(0.0, 0.4, 1.2)):
    return {
        "latitude": lat, "longitude": 105.8, "elevation": 12,
        "current": {"time": t, "interval": 900, **{v: temp if v == "temperature_2m" else 1.0 for v in CURRENT_WEATHER}},
        "minutely_15": {"time": [t - 900, t, t + 900], "precipitation": list(precip)},
    }


def aq_item(t=T0, pm=40.0):
    return {"latitude": 21.0, "longitude": 105.8, "current": {"time": t, "interval": 3600, "pm2_5": pm, "pm10": None}}


# ------------------------------------------------------------------ parse
def test_parse_current_takes_precip_at_current_time():
    [r] = parse_current(weather_item(), CURRENT_WEATHER, with_minutely_precip=True)
    assert r.time == T0 and r.interval_s == 900
    assert r.values["precipitation"] == 0.4          # bước 15 phút kết thúc đúng tại current.time
    assert r.values["temperature_2m"] == 25.0


def test_parse_current_multi_and_nan():
    body = [aq_item(pm=float("nan")), aq_item(pm=12.5)]
    rs = parse_current(body, CURRENT_AQ)
    assert rs[0].values["pm2_5"] is None and rs[1].values["pm2_5"] == 12.5 and rs[1].values["pm10"] is None


def test_parse_current_missing_time():
    with pytest.raises(OpenMeteoError):
        parse_current({"current": {}}, CURRENT_AQ)


# ------------------------------------------------------------------ ingestor
class FakeAPI:
    def __init__(self):
        self.t = T0
        self.calls = []

    async def __call__(self, url, params):
        n = len(params["latitude"].split(","))
        self.calls.append((url, n))
        if "air-quality" in url:
            return 200, [aq_item(self.t) for _ in range(n)] if n > 1 else aq_item(self.t)
        return 200, [weather_item(self.t) for _ in range(n)] if n > 1 else weather_item(self.t)


def test_ingestor_batches_dedupes_and_converts():
    api = FakeAPI()
    lim = WeightedRateLimiter([(60, 1e6), (86400, 1e6)])
    src = OpenMeteoRealtime(api, lim, batch_size=30)
    st = STATIONS[:66]
    obs = asyncio.run(src.poll(KIND_WEATHER, st))
    assert len(obs) == 66 and [n for _, n in api.calls] == [30, 30, 6]
    o = obs[0]
    assert isinstance(o, Observation) and o.source == "open_meteo" and o.station_id == st[0].station_id
    assert o.event_time == datetime.fromtimestamp(T0, UTC) and o.metrics["precipitation"] == 0.4
    # API chưa cập nhật -> không phát lại
    assert asyncio.run(src.poll(KIND_WEATHER, st)) == []
    api.t += 900
    assert len(asyncio.run(src.poll(KIND_WEATHER, st))) == 66
    # AQ là luồng riêng, không bị chặn bởi mốc của weather
    src.aq_warm = True
    assert len(asyncio.run(src.poll(KIND_AQ, st))) == 66
    assert lim.used(86400) == pytest.approx(
        realtime_weight(30, 7) * 2 * 3 + realtime_weight(6, 7) * 3 + realtime_weight(30, 2) * 2 + realtime_weight(6, 2))


def test_ingestor_first_aq_poll_backfills_past_hours():
    def item(t):
        return {**aq_item(t), "hourly": {"time": [t - 10800, t - 7200, t - 3600, t], "pm2_5": [40.0, None, 50.0, 55.0],
                                        "pm10": [60.0, None, 70.0, 75.0]}}

    calls = []

    async def api(url, params):
        calls.append(params)
        n = len(params["latitude"].split(","))
        return 200, [item(T0) for _ in range(n)] if n > 1 else item(T0)

    src = OpenMeteoRealtime(api, None, batch_size=33)
    obs = asyncio.run(src.poll(KIND_AQ, STATIONS[:2]))
    assert calls[0]["past_hours"] == "3" and calls[0]["forecast_hours"] == "0"
    hn = [o for o in obs if o.station_id == STATIONS[0].station_id]
    assert [int(o.event_time.timestamp()) for o in hn] == [T0 - 10800, T0 - 3600, T0]   # giờ toàn None bị bỏ
    assert src.aq_warm
    asyncio.run(src.poll(KIND_AQ, STATIONS[:2]))
    assert "past_hours" not in calls[-1]


def test_ingestor_rejects_count_mismatch():
    async def bad(url, params):
        return 200, [weather_item()]

    with pytest.raises(ValueError):
        asyncio.run(OpenMeteoRealtime(bad, batch_size=10).poll(KIND_WEATHER, STATIONS[:3]))


@pytest.mark.parametrize("now,interval,expected", [
    (1000, 900, 1860), (960, 900, 1860), (959, 900, 960), (3700, 3600, 7260), (3600, 3600, 3660),
])
def test_next_run_alignment(now, interval, expected):
    assert next_run(interval, now, delay=60) == expected


# ------------------------------------------------------------------ db-sink
def obs(metrics, src="open_meteo", t=T0, qc=None, ingest=None):
    return Observation(station_id="VN-HN-001", source=src, event_time=datetime.fromtimestamp(t, UTC), lat=21, lon=105,
                       metrics=metrics, qc_flag=qc,
                       ingest_time=ingest or datetime.fromtimestamp(t + 60, UTC))


def test_merge_batch_combines_weather_and_aq_same_key():
    rows = merge_batch([
        obs({"temperature_2m": 25.0, "precipitation": 0.4}),
        obs({"pm2_5": 40.0}, ingest=datetime.fromtimestamp(T0 + 120, UTC)),
        obs({"temperature_2m": 26.0}, qc="suspect"),
        obs({"temperature_2m": 20.0}, src="simulator"),
    ])
    assert len(rows) == 2
    om = next(r for r in rows if r["source"] == "open_meteo")
    assert om["temperature_2m"] == 26.0 and om["pm2_5"] == 40.0 and om["precipitation"] == 0.4
    assert om["qc_flag"] == "suspect" and om["ingest_time"] == datetime.fromtimestamp(T0 + 120, UTC)


def test_records_and_sql_cover_all_columns():
    rec = to_records(merge_batch([obs({"relative_humidity_2m": 70.0})]))[0]
    assert len(rec) == len(COLUMNS) and rec[COLUMNS.index("relative_humidity")] == 70.0
    for c in METRIC_COLS:
        assert f"{c} = COALESCE(EXCLUDED.{c}, observations.{c})" in UPSERT_SQL


# ------------------------------------------------------------------ simulator
def test_simulator_ranges_and_determinism():
    now = datetime(2026, 7, 1, 7, 0, tzinfo=UTC)
    a = Simulator(STATIONS, interval_s=10, seed=1).step(now)
    b = Simulator(STATIONS, interval_s=10, seed=1).step(now)
    assert [o.metrics for o in a[0]] == [o.metrics for o in b[0]]
    w, aq = a
    assert len(w) == len(aq) == len(STATIONS)
    for o in w:
        m = o.metrics
        assert 5 <= m["relative_humidity_2m"] <= 100 and m["wind_speed_10m"] >= 0
        assert m["wind_gusts_10m"] >= m["wind_speed_10m"] and 0 <= m["wind_direction_10m"] < 360
        assert m["precipitation"] >= 0 and o.source == "simulator"
    assert all(o.metrics["pm10"] >= o.metrics["pm2_5"] >= 1 for o in aq)


def test_simulator_uses_climatology_and_precip_expectation():
    st = [s for s in STATIONS if s.station_id == "VN-HN-001"]
    rows = [{"station_id": "VN-HN-001", "metric": m, "month": 7, "hour": h, "mean": mean, "std": sd}
            for h in range(24) for m, mean, sd in [("temperature_2m", 30.0, 0.0), ("precipitation", 0.6, 1.0)]]
    sim = Simulator(st, ClimLookup.from_rows(rows), interval_s=60, seed=3)
    now = datetime(2026, 7, 1, 5, 0, tzinfo=UTC)
    total = 0.0
    n = 20000
    for _ in range(n):
        w, _ = sim.step(now)
        assert w[0].metrics["temperature_2m"] == 30.0   # std = 0 -> đúng giá trị nền
        total += w[0].metrics["precipitation"]
    hours = n * 60 / 3600
    assert total / hours == pytest.approx(0.6, rel=0.25)  # mm/giờ trung bình khớp climatology
