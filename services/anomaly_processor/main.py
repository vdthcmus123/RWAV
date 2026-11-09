"""anomaly-processor: clean.observations -> anomalies (D1, D2, D3, D8; xem detectors.py).

- Nạp bảng `climatology` từ TimescaleDB khi khởi động và làm mới mỗi ANOMALY_CLIM_REFRESH_S giây
  (mặc định 1 giờ) — chạy lại build_climatology.py là processor tự dùng số mới, không cần khởi động lại.
- Chưa có climatology thì chỉ D1 (ngưỡng cố định) hoạt động; log cảnh báo rõ ràng.
- Bắt đầu từ offset mới nhất khi chưa có offset (ANOMALY_OFFSET_RESET=latest).
- Commit offset sau khi đã gửi xong mọi sự kiện của lô (at-least-once). anomaly_id là UUID xác định
  từ (nguồn, trạm, biến, thời điểm, loại) nên gửi lặp không sinh trùng trong DB.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from collections import Counter
from datetime import timedelta

from pydantic import ValidationError

from rwav_common.kafka import create_consumer, create_producer, send_model, trace_id_of
from rwav_common.logging import setup_logging
from rwav_common.schemas import Observation
from rwav_common.settings import get_settings
from rwav_common.topics import Topic
from services.anomaly_processor.detectors import AnomalyEngine, Climatology, Config

log = logging.getLogger("anomaly-processor")

GROUP = os.environ.get("ANOMALY_GROUP", "anomaly-processor")
OFFSET_RESET = os.environ.get("ANOMALY_OFFSET_RESET", "latest")
CLIM_REFRESH_S = int(os.environ.get("ANOMALY_CLIM_REFRESH_S") or 3600)


def config_from_env() -> Config:
    e = os.environ.get
    return Config(
        z_threshold=float(e("ANOMALY_Z") or 3.0),
        z_strong=float(e("ANOMALY_Z_STRONG") or 4.0),
        persist_z=float(e("ANOMALY_PERSIST_Z") or 2.0),
        persist_hours=int(e("ANOMALY_PERSIST_HOURS") or 6),
        min_samples=int(e("ANOMALY_MIN_SAMPLES") or 20),
        cooldown=timedelta(minutes=float(e("ANOMALY_COOLDOWN_MIN") or 60)),
    )


async def load_climatology() -> Climatology:
    import asyncpg

    conn = await asyncpg.connect(get_settings().database_url, timeout=15)
    try:
        rows = await conn.fetch("SELECT station_id, metric, month, hour, mean, std, p01, p50, p99, n_samples "
                                "FROM climatology")
    finally:
        await conn.close()
    return Climatology.from_rows(rows)


async def refresh_loop(engine: AnomalyEngine) -> None:
    while True:
        await asyncio.sleep(CLIM_REFRESH_S)
        try:
            engine.clim = await load_climatology()
            log.info("Làm mới climatology: %d ô", len(engine.clim))
        except Exception as e:  # noqa: BLE001
            log.warning("Không làm mới được climatology: %s", e)


async def main_async() -> None:
    clim = Climatology()
    for attempt in range(1, 31):
        try:
            clim = await load_climatology()
            break
        except Exception as e:  # noqa: BLE001
            log.warning("Chưa đọc được climatology (lần %d): %s", attempt, e)
            await asyncio.sleep(2)
    if len(clim) == 0:
        log.warning("Bảng climatology TRỐNG -> chỉ D1 (ngưỡng cố định) hoạt động. "
                    "Chạy: python scripts/build_climatology.py (hoặc --min-years 1 khi chưa tải đủ ERA5)")
    else:
        log.info("Đã nạp climatology: %d ô (trạm × biến × tháng × giờ)", len(clim))

    engine = AnomalyEngine(clim, config_from_env())
    refresher = asyncio.create_task(refresh_loop(engine))
    consumer = await create_consumer([Topic.CLEAN_OBSERVATIONS], group_id=GROUP, auto_offset_reset=OFFSET_RESET)
    producer = await create_producer()
    counts: Counter = Counter()
    kinds: Counter = Counter()
    t0 = time.monotonic()
    log.info("anomaly-processor đọc clean.observations (group %s, reset=%s), cấu hình %s", GROUP, OFFSET_RESET,
             engine.cfg)
    try:
        while True:
            batch = await consumer.getmany(timeout_ms=500, max_records=500)
            for records in batch.values():
                for rec in records:
                    counts["in"] += 1
                    try:
                        obs = Observation.model_validate_json(rec.value)
                    except (ValidationError, ValueError):
                        counts["invalid"] += 1  # đã qua QC nên hiếm; bỏ qua (db-sink sẽ đưa vào DLQ)
                        continue
                    for ev in engine.process(obs):
                        await send_model(producer, Topic.ANOMALIES, ev, key=ev.station_id, trace_id=trace_id_of(rec))
                        counts["anomalies"] += 1
                        kinds[f"{ev.metric}:{ev.anomaly_type}"] += 1
                        log.info("Bất thường %s %s %s=%.1f (kỳ vọng %.1f, z=%.2f) [%s] %s", ev.source, ev.station_id,
                                 ev.metric, ev.value, ev.expected, ev.deviation, ev.anomaly_type, ev.detectors)
            if batch:
                await producer.flush()
                await consumer.commit()
            if time.monotonic() - t0 >= 60:
                log.info("60s: vào %d · bất thường %d · %s", counts["in"], counts["anomalies"],
                         dict(kinds.most_common(6)), extra={"counts": dict(counts), "kinds": dict(kinds)})
                counts.clear()
                kinds.clear()
                t0 = time.monotonic()
    finally:
        refresher.cancel()
        await consumer.stop()
        await producer.stop()


def run() -> None:
    setup_logging("anomaly-processor")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(main_async())
    except KeyboardInterrupt:
        log.info("Dừng anomaly-processor.")
