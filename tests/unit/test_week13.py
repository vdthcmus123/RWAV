"""Tuần 13: load test, migration, cache."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

from rwav_common.schemas import Observation
from scripts import db_migrate
from scripts.load_test import StageResult, batch_sizes, fake_metrics, pct, stage_time


def test_batch_sizes_hit_total_rate():
    for rate in (100, 1000, 5000, 333):
        s = batch_sizes(rate, 0.1, 60)
        assert len(s) == 600 and abs(sum(s) - rate * 60) <= 1 and max(s) - min(s) <= 1


def test_stage_times_unique_past_and_separated():
    base = datetime(2026, 11, 11, 10, tzinfo=UTC)
    last_s1 = stage_time(base, 1, 5000 * 60 - 1)
    assert last_s1 < stage_time(base, 2, 0) and last_s1 - stage_time(base, 1, 0) < timedelta(seconds=3)
    assert len({stage_time(base, 1, n) for n in range(1000)}) == 1000


def test_fake_metrics_valid_observation_without_hazard():
    rng = random.Random(1)
    for i in range(500):
        m = fake_metrics(rng, i)
        assert 20 < m["temperature_2m"] < 33 and m["wind_gusts_10m"] < 40
    Observation(station_id="VN-HN-001", source="loadtest", event_time=datetime.now(UTC), lat=21, lon=105,
                metrics=fake_metrics(rng, 1))


def test_pct_and_stage_summary():
    assert pct([3, 1, 2], 0.5) == 2 and pct([], 0.9) is None
    r = StageResult(100, 60)
    r.summarize_latency([0.1, 0.2, 0.3, 0.4, 5.0])
    assert r.clean_received == 5 and r.latency_p50 == 0.3 and r.latency_max == 5.0


def test_migration_baseline_and_pending():
    files = ["010_schema.sql", "070_insights.sql", "080_replay.sql", "090_performance.sql"]
    assert db_migrate.baseline(files) == {"010_schema.sql", "070_insights.sql"}
    assert db_migrate.pending(files, db_migrate.baseline(files)) == ["080_replay.sql", "090_performance.sql"]
    assert db_migrate.pending(files, set(files)) == []
    assert sorted(p.name for p in db_migrate.MIGRATIONS.glob("*.sql"))[-1] == "090_performance.sql"
