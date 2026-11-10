"""db-sink: Kafka -> TimescaleDB.

- Đọc SINK_TOPICS (mặc định clean.observations — dữ liệu đã qua qc-processor —, anomalies và alerts).
  clean.observations -> observations; anomalies -> anomaly_events; alerts -> alerts + alert_history.
- Gom lô tối đa SINK_BATCH_MAX bản ghi hoặc SINK_BATCH_MS mili-giây.
- Bản ghi không parse được / trạm lạ -> topic dlq kèm lý do.
- Commit offset CHỈ SAU KHI ghi DB thành công (at-least-once). Ghi lặp không sinh trùng nhờ upsert
  -> hiệu quả tương đương exactly-once.
- Mỗi 60 s log thống kê: số bản ghi, độ trễ end-to-end (ghi DB − event_time).
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import statistics
import sys
import time

from pydantic import ValidationError

from rwav_common.kafka import create_consumer, create_producer, send_to_dlq
from rwav_common.logging import setup_logging
from rwav_common.schemas import Alert, AnomalyEvent, Observation, utcnow
from rwav_common.settings import get_settings
from services.db_sink.writer import ObservationWriter, merge_batch

log = logging.getLogger("db-sink")

TOPICS = [t.strip() for t in os.environ.get("SINK_TOPICS", "clean.observations,anomalies,alerts").split(",")
          if t.strip()]
ANOMALY_TOPIC = "anomalies"
ALERT_TOPIC = "alerts"
GROUP = os.environ.get("SINK_GROUP", "db-sink")
BATCH_MAX = int(os.environ.get("SINK_BATCH_MAX") or 500)
BATCH_MS = int(os.environ.get("SINK_BATCH_MS") or 1000)


class Stats:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.t0 = time.monotonic()
        self.written = 0
        self.anomalies = 0
        self.dlq = 0
        self.latencies: list[float] = []

    def maybe_log(self) -> None:
        if time.monotonic() - self.t0 < 60:
            return
        lat = sorted(self.latencies)
        p50 = statistics.median(lat) if lat else None
        p95 = lat[int(0.95 * (len(lat) - 1))] if lat else None
        log.info("60s: ghi %d dòng, %d bất thường, dlq %d, trễ e2e p50=%s p95=%s", self.written, self.anomalies,
                 self.dlq,
                 f"{p50:.1f}s" if p50 is not None else "-", f"{p95:.1f}s" if p95 is not None else "-",
                 extra={"written": self.written, "anomalies": self.anomalies, "dlq": self.dlq,
                        "lat_p50_s": p50, "lat_p95_s": p95})
        self.reset()


async def main_async() -> None:
    writer = ObservationWriter(get_settings().database_url)
    for attempt in range(1, 31):  # DB có thể khởi động chậm hơn sink
        try:
            await writer.connect()
            break
        except Exception as e:  # noqa: BLE001
            log.warning("Chưa kết nối được DB (lần %d): %s", attempt, e)
            await asyncio.sleep(2)
    else:
        raise SystemExit("Không kết nối được TimescaleDB")
    log.info("Đã nạp %d trạm từ DB", len(writer.known_stations))

    consumer = await create_consumer(TOPICS, group_id=GROUP, max_poll_records=BATCH_MAX)
    producer = await create_producer()
    stats = Stats()
    log.info("db-sink đọc %s (group %s)", TOPICS, GROUP)
    try:
        while True:
            batch = await consumer.getmany(timeout_ms=BATCH_MS, max_records=BATCH_MAX)
            records = [r for rs in batch.values() for r in rs]
            if not records:
                stats.maybe_log()
                continue
            good: list[Observation] = []
            anomalies: list[AnomalyEvent] = []
            alerts: list[Alert] = []
            for rec in records:
                if rec.topic == ALERT_TOPIC:
                    try:
                        alerts.append(Alert.model_validate_json(rec.value))
                    except (ValidationError, ValueError) as e:
                        await send_to_dlq(producer, rec, e, stage="db-sink:alert")
                        stats.dlq += 1
                    continue
                if rec.topic == ANOMALY_TOPIC:
                    try:
                        anomalies.append(AnomalyEvent.model_validate_json(rec.value))
                    except (ValidationError, ValueError) as e:
                        await send_to_dlq(producer, rec, e, stage="db-sink:anomaly")
                        stats.dlq += 1
                    continue
                try:
                    obs = Observation.model_validate_json(rec.value)
                except (ValidationError, ValueError) as e:
                    await send_to_dlq(producer, rec, e, stage="db-sink")
                    stats.dlq += 1
                    continue
                if obs.station_id not in writer.known_stations:
                    await send_to_dlq(producer, rec, f"UnknownStation: {obs.station_id}", stage="db-sink")
                    stats.dlq += 1
                    continue
                good.append(obs)
            rows = merge_batch(good)
            for attempt in range(1, 1000):
                try:
                    stats.written += await writer.write(rows)
                    stats.anomalies += await writer.write_anomalies(anomalies)
                    await writer.write_alerts(alerts)
                    break
                except Exception as e:  # noqa: BLE001 — giữ offset, thử lại tới khi DB ổn
                    wait = min(30, 2 ** min(attempt, 5)) + random.random()
                    log.error("Ghi DB lỗi (lần %d): %s — thử lại sau %.0fs", attempt, e, wait)
                    await writer.close()
                    await asyncio.sleep(wait)
            await producer.flush()
            await consumer.commit()
            now = utcnow()
            stats.latencies += [(now - o.event_time).total_seconds() for o in good]
            stats.maybe_log()
    finally:
        await consumer.stop()
        await producer.stop()
        await writer.close()


def run() -> None:
    setup_logging("db-sink")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(main_async())
    except KeyboardInterrupt:
        log.info("Dừng db-sink.")
