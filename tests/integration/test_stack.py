"""Test tích hợp trên hệ thống đang chạy (tuần 13).

  $env:RWAV_INTEGRATION = "1"; python -m pytest -q tests/integration --basetemp .pytest_tmp

1. Mọi endpoint GET mà web dùng trả 200 và đúng dạng, với cả 3 nguồn (bắt lỗi truy vấn như rwav_now, cache...).
2. Đi trọn pipeline: gửi bản ghi thô (source = "loadtest") -> qc-processor -> clean.observations -> db-sink ->
   bảng observations -> API /observations/latest; gửi chuỗi nắng nóng -> alert-manager mở cảnh báo.
Dữ liệu test được xoá khi xong.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def _env() -> None:
    from scripts.try_insight import load_dotenv

    load_dotenv()


def api_base() -> str:
    _env()
    from scripts.load_test import api_base as base

    return base()


SOURCES = ("open_meteo", "simulator", "replay")
GET_ENDPOINTS = [
    "/api/health", "/api/stations", "/api/alerts/rules", "/api/eval/detectors", "/api/system/summary",
    "/api/system/pipeline", "/api/replay", "/api/ai/status", "/api/system/metrics",
]
PER_SOURCE = [
    "/api/observations/latest?source={s}", "/api/national/hourly?source={s}&hours=48",
    "/api/stations/VN-HN-001/timeseries?metric=temperature_2m&source={s}&hours=72",
    "/api/stations/VN-HN-001/timeseries?metric=pm2_5&source={s}&hours=720&bucket=day",
    "/api/anomalies?source={s}&hours=72", "/api/anomalies/heatmap?source={s}&hours=72",
    "/api/anomalies/summary?source={s}&hours=24", "/api/alerts?source={s}&status=all",
    "/api/insights/bulletin/latest?source={s}", "/api/insights?source={s}",
]


def test_every_web_endpoint_answers():
    import httpx

    urls = GET_ENDPOINTS + [u.format(s=s) for u in PER_SOURCE for s in SOURCES]
    bad = []
    with httpx.Client(base_url=api_base(), timeout=30) as http:
        for u in urls:
            r = http.get(u)
            if r.status_code != 200:
                bad.append(f"{u} -> {r.status_code} {r.text[:120]}")
        assert http.get("/api/stations/VN-XX-999/timeseries").status_code == 404
        latest = http.get("/api/observations/latest?source=open_meteo").json()
        assert set(latest) >= {"source", "items"}
        pipe = http.get("/api/system/pipeline").json()
        assert "available" in pipe and "ai" in pipe
    assert not bad, "\n".join(bad)


async def _pipeline_roundtrip() -> None:
    import asyncpg
    import httpx

    from rwav_common.kafka import create_producer
    from rwav_common.schemas import Observation
    from rwav_common.settings import get_settings
    from scripts.load_test import CLEANUP_SQL

    _env()
    pool = await asyncpg.create_pool(get_settings().database_url, min_size=1, max_size=2)
    producer = await create_producer()
    t0 = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(hours=3)
    try:
        for sql in CLEANUP_SQL:
            await pool.execute(sql)
        # 3 giờ nắng nóng ở Hà Nội, mỗi 15 phút: 34 -> 38,5 °C (ngưỡng nắng nóng 35 / 37 °C)
        for i in range(13):
            o = Observation(station_id="VN-HN-001", source="loadtest", event_time=t0 + timedelta(minutes=15 * i),
                            lat=21.03, lon=105.85, metrics={"temperature_2m": 34.0 + i * 0.4,
                                                            "relative_humidity_2m": 55.0},
                            trace_id=f"itest-{i}")
            await producer.send_and_wait("raw.weather", o.to_bytes(), key=b"VN-HN-001")
            await asyncio.sleep(0.2)
        deadline = time.time() + 60
        n = alerts = 0
        while time.time() < deadline:
            n = await pool.fetchval("SELECT count(*) FROM observations WHERE source = 'loadtest'")
            alerts = await pool.fetchval("SELECT count(*) FROM alerts WHERE source = 'loadtest' "
                                         "AND hazard_type = 'heat'")
            if n >= 13 and alerts >= 1:
                break
            await asyncio.sleep(2)
        assert n == 13, f"db-sink mới ghi {n}/13 bản ghi sau 60 giây (xem docker compose logs qc-processor db-sink)"
        assert alerts >= 1, "alert-manager chưa mở cảnh báo nắng nóng (xem docker compose logs alert-manager)"
        async with httpx.AsyncClient(base_url=api_base(), timeout=20) as http:
            items = (await http.get("/api/observations/latest?source=loadtest&max_age_hours=6")).json()["items"]
        hn = next(x for x in items if x["station_id"] == "VN-HN-001")
        assert hn["metrics"]["temperature_2m"] == pytest.approx(38.8, abs=0.01)
    finally:
        await producer.stop()
        for sql in CLEANUP_SQL:
            await pool.execute(sql)
        await pool.close()


def test_pipeline_roundtrip_raw_to_db_api_and_alert():
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(_pipeline_roundtrip())


def test_metrics_exposition_has_core_series():
    import httpx

    text = httpx.get(api_base() + "/api/system/metrics", timeout=20).text
    for name in ("rwav_alerts_open", "rwav_llm_calls_total", "rwav_ws_clients"):
        assert f"# TYPE {name}" in text
    if os.environ.get("RWAV_EXPECT_KAFKA_METRICS", "1") == "1":
        assert "rwav_topic_rate" in text, "API chưa lấy được số liệu Kafka (monitor_loop)"
