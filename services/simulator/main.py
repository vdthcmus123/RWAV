"""Simulator: phát dữ liệu giả lập cho mọi điểm mỗi SIM_INTERVAL_S giây (mặc định 10 s).

Dữ liệu có source = "simulator", tách biệt với dữ liệu thật (source = "open_meteo") trong DB.
Dùng để kiểm tra pipeline streaming thật sự (tần suất cao) và, từ tuần 9, bơm bất thường có nhãn:
SIM_INJECT_PER_HOUR > 0 thì chèn trung bình chừng ấy nhãn mỗi giờ (services/simulator/scenarios.py) và ghi nhãn
vào bảng injected_anomalies (scenario = "simulator"); đánh giá bằng scripts/evaluate_online.py.

  python -m services.simulator                 # chạy liên tục, gửi Kafka
  python -m services.simulator --steps 3 --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import time

from rwav_common.kafka import create_producer, send_model
from rwav_common.logging import setup_logging
from rwav_common.schemas import utcnow
from rwav_common.settings import get_settings
from rwav_common.stations import load_stations
from rwav_common.topics import Topic
from services.simulator.model import ClimLookup, Simulator
from services.simulator.scenarios import Injection, Injector

log = logging.getLogger("simulator")

INTERVAL_S = float(os.environ.get("SIM_INTERVAL_S") or 10)
INJECT_PER_HOUR = float(os.environ.get("SIM_INJECT_PER_HOUR") or 0)
SCENARIO = "simulator"


async def save_labels(conn, labels: list[Injection]) -> None:
    await conn.executemany(
        "INSERT INTO injected_anomalies (station_id, metric, anomaly_type, start_time, end_time, magnitude, scenario) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7)",
        [(a.station_id, a.metric, a.anomaly_type, a.start, a.end, a.magnitude, SCENARIO) for a in labels])


async def load_climatology() -> ClimLookup:
    try:
        import asyncpg

        conn = await asyncpg.connect(get_settings().database_url, timeout=10)
        try:
            rows = await conn.fetch(
                "SELECT station_id, metric, month, hour, mean, std FROM climatology "
                "WHERE metric = ANY($1::text[])",
                ["temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_gusts_10m", "surface_pressure",
                 "precipitation", "pm2_5", "pm10"])
        finally:
            await conn.close()
        clim = ClimLookup.from_rows(rows)
        log.info("Nạp %d ô climatology từ DB", len(clim.table))
        return clim
    except Exception as e:  # noqa: BLE001
        log.warning("Không đọc được climatology (%s) — dùng mô hình tham số dự phòng", e)
        return ClimLookup()


async def listen_control(injector: Injector) -> None:
    """Lệnh {"type": "sim.inject", "station_id", "metric", "anomaly_type", "magnitude"?, "minutes"?} từ API."""
    import json

    from rwav_common.kafka import create_consumer

    consumer = await create_consumer([Topic.CONTROL], group_id="simulator", auto_offset_reset="latest")
    try:
        while True:
            batch = await consumer.getmany(timeout_ms=1000, max_records=50)
            for records in batch.values():
                for rec in records:
                    try:
                        msg = json.loads(rec.value)
                        if msg.get("type") != "sim.inject":
                            continue
                        inj = injector.add(msg["station_id"], msg["metric"], msg["anomaly_type"], utcnow(),
                                           msg.get("magnitude"), msg.get("minutes"))
                        log.info("Bơm theo lệnh: %s %s %s %+.1fσ tới %s", inj.anomaly_type, inj.station_id,
                                 inj.metric, inj.magnitude, inj.end.strftime("%H:%M"))
                    except (ValueError, KeyError, TypeError) as e:
                        log.warning("Lệnh sim.inject không hợp lệ: %s", e)
            if batch:
                await consumer.commit()
    except asyncio.CancelledError:
        raise
    finally:
        await consumer.stop()


async def main_async(args) -> None:
    stations = load_stations()
    # luôn có injector: bơm ngẫu nhiên khi SIM_INJECT_PER_HOUR > 0, và bơm theo lệnh sim.inject (tuần 12)
    injector = Injector([s.station_id for s in stations], INJECT_PER_HOUR, INTERVAL_S, seed=args.seed)
    sim = Simulator(stations, await load_climatology(), interval_s=INTERVAL_S, seed=args.seed, injector=injector)
    producer = None if args.dry_run else await create_producer()
    conn = None
    listener = None
    if not args.dry_run:
        import asyncpg

        try:
            conn = await asyncpg.connect(get_settings().database_url, timeout=15)
        except Exception as e:  # noqa: BLE001
            log.warning("Không kết nối DB, nhãn bơm sẽ không được lưu: %s", e)
        log.info("Bơm bất thường có nhãn: ~%.1f nhãn/giờ ngẫu nhiên + theo lệnh sim.inject -> injected_anomalies "
                 "(scenario=%s)", INJECT_PER_HOUR, SCENARIO)
        listener = asyncio.create_task(listen_control(injector))
    n = 0
    next_t = time.time()
    try:
        while args.steps is None or n < args.steps:
            now = utcnow().replace(microsecond=0)
            weather, aq = sim.step(now)
            if args.dry_run:
                print(weather[0].model_dump_json())
                print(aq[0].model_dump_json())
            else:
                for o in weather:
                    await send_model(producer, Topic.RAW_WEATHER, o, key=o.station_id)
                for o in aq:
                    await send_model(producer, Topic.RAW_AQI, o, key=o.station_id)
                await producer.flush()
            labels = injector.take_created()
            for a in labels:
                log.info("Bơm %s %s %s %+.1fσ tới %s", a.anomaly_type, a.station_id, a.metric, a.magnitude,
                         a.end.strftime("%H:%M"))
            if labels and conn is not None:
                try:
                    await save_labels(conn, labels)
                except Exception as e:  # noqa: BLE001
                    log.warning("Không ghi được nhãn: %s", e)
            n += 1
            if n % max(1, int(60 / INTERVAL_S)) == 0 or args.dry_run:
                log.info("Bước %d: %d trạm × 2 topic", n, len(weather))
            next_t += INTERVAL_S
            await asyncio.sleep(max(0.0, next_t - time.time()))
    finally:
        if listener:
            listener.cancel()
        if producer:
            await producer.stop()
        if conn is not None:
            await conn.close()


def run() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--steps", type=int, default=None, help="số bước rồi dừng (mặc định chạy mãi)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--seed", type=int, default=None)
    args = p.parse_args()
    setup_logging("simulator")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(main_async(args))
    except KeyboardInterrupt:
        log.info("Dừng simulator.")
