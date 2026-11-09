"""Ingestor: định kỳ lấy dữ liệu realtime Open-Meteo cho mọi điểm và đẩy vào Kafka.

  thời tiết (7 biến)  -> raw.weather   mỗi INGEST_WEATHER_INTERVAL_S (mặc định 3600 s)
  bụi PM2.5/PM10      -> raw.aqi       mỗi INGEST_AQ_INTERVAL_S      (mặc định 3600 s)

Lịch căn theo đồng hồ (VD 15 phút -> chạy ở :01, :16, :31, :46, trễ 60 s để API kịp cập nhật).
Ngân sách gọi API riêng (INGEST_DAILY_BUDGET) + sổ ghi riêng, để cùng backfill không vượt 10.000 lượt/ngày.

Chạy thử không cần Kafka:
  python -m services.ingestor --once --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import random
import sys
import time
from pathlib import Path

from rwav_common.kafka import create_producer, send_model
from rwav_common.logging import setup_logging
from rwav_common.openmeteo import OpenMeteoError, RateLimited
from rwav_common.ratelimit import BudgetExhausted, WeightedRateLimiter
from rwav_common.stations import load_stations
from rwav_common.topics import Topic
from services.ingestor.source import KIND_AQ, KIND_WEATHER, OpenMeteoRealtime

log = logging.getLogger("ingestor")

REPO = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("RWAV_DATA_DIR") or REPO / "data")


def env_int(name: str, default: int) -> int:
    return int(os.environ.get(name) or default)


CONFIG = {
    KIND_WEATHER: {"interval": env_int("INGEST_WEATHER_INTERVAL_S", 3600), "topic": Topic.RAW_WEATHER},
    KIND_AQ: {"interval": env_int("INGEST_AQ_INTERVAL_S", 3600), "topic": Topic.RAW_AQI},
}
DELAY_S = env_int("INGEST_DELAY_S", 60)  # trễ sau mốc tròn để API có số liệu mới


def next_run(interval: int, now: float, delay: int = DELAY_S) -> float:
    """Mốc chạy kế tiếp, căn theo bội số của `interval` + `delay` giây."""
    base = (now // interval) * interval + delay
    return base if base > now else base + interval


async def make_fetch():
    import httpx

    client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=15.0),
                               headers={"User-Agent": "RWAV-student-project/0.1"})

    async def fetch(url: str, params: dict):
        r = await client.get(url, params=params)
        try:
            body = r.json()
        except ValueError:
            body = r.text
        return r.status_code, body

    return fetch, client


async def poll_and_send(source: OpenMeteoRealtime, kind: str, stations, producer, dry_run: bool) -> int:
    t0 = time.perf_counter()
    for attempt in range(1, 5):
        try:
            obs = await source.poll(kind, stations)
            break
        except RateLimited as e:
            log.warning("Open-Meteo 429 (%s): %s", e.scope, e.reason)
            return 0
        except BudgetExhausted as e:
            log.warning("Hết ngân sách gọi API của ingestor: %s", e)
            return 0
        except (OpenMeteoError, OSError, ValueError) as e:
            wait = min(60, 2 ** attempt) + random.random()
            log.warning("Lỗi lấy %s (lần %d): %s — thử lại sau %.0fs", kind, attempt, e, wait)
            await asyncio.sleep(wait)
        except Exception as e:  # noqa: BLE001 — lỗi mạng của httpx
            wait = min(60, 2 ** attempt) + random.random()
            log.warning("Lỗi mạng khi lấy %s (lần %d): %s — thử lại sau %.0fs", kind, attempt, e, wait)
            await asyncio.sleep(wait)
    else:
        log.error("Bỏ qua chu kỳ %s sau 4 lần lỗi", kind)
        return 0

    topic = CONFIG[kind]["topic"]
    if dry_run:
        for o in obs[:5]:
            print(o.model_dump_json())
        if len(obs) > 5:
            print(f"... ({len(obs)} bản ghi)")
    else:
        for o in obs:
            await send_model(producer, topic, o, key=o.station_id)
        await producer.flush()
    log.info("%s: %d bản ghi mới -> %s (%.1fs)", kind, len(obs), topic, time.perf_counter() - t0,
             extra={"kind": kind, "n": len(obs)})
    return len(obs)


async def main_async(args) -> None:
    kinds = {k.strip() for k in os.environ.get("INGEST_KINDS", "province_center,grid").split(",")}
    stations = [s for s in load_stations() if s.kind in kinds]
    budget = float(os.environ.get("INGEST_DAILY_BUDGET") or 1800)
    limiter = WeightedRateLimiter([(60, 300), (3600, 2000), (86400, budget)],
                                  ledger_path=DATA_DIR / "ingest_usage.json")
    fetch, client = await make_fetch()
    source = OpenMeteoRealtime(fetch, limiter, batch_size=env_int("INGEST_BATCH", 33))
    producer = None if args.dry_run else await create_producer()
    log.info("Ingestor bắt đầu: %d điểm, weather %ds, aq %ds, ngân sách %.0f lượt/ngày",
             len(stations), CONFIG[KIND_WEATHER]["interval"], CONFIG[KIND_AQ]["interval"], budget)
    try:
        # chạy ngay một lượt khi khởi động, sau đó theo lịch
        for kind in (KIND_WEATHER, KIND_AQ):
            await poll_and_send(source, kind, stations, producer, args.dry_run)
        if args.once:
            return
        due = {k: next_run(CONFIG[k]["interval"], time.time()) for k in CONFIG}
        while True:
            kind = min(due, key=due.get)
            await asyncio.sleep(max(0.0, due[kind] - time.time()))
            await poll_and_send(source, kind, stations, producer, args.dry_run)
            due[kind] = next_run(CONFIG[kind]["interval"], time.time())
    finally:
        await client.aclose()
        if producer:
            await producer.stop()


def run() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--once", action="store_true", help="chạy một lượt rồi thoát")
    p.add_argument("--dry-run", action="store_true", help="in ra màn hình, không gửi Kafka")
    args = p.parse_args()
    setup_logging("ingestor")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(main_async(args))
    except KeyboardInterrupt:
        log.info("Dừng ingestor.")
