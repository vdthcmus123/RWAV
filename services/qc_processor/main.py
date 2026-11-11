"""qc-processor: raw.weather + raw.aqi  ->  clean.observations (ok/suspect)  |  dlq (bad, sai schema).

- Bắt đầu từ offset MỚI NHẤT khi chưa có offset (QC_OFFSET_RESET=latest) để không xử lý lại dữ liệu
  cũ đã ghi DB ở tuần 4.
- Khởi động: nạp trung bình PM theo giờ của 12 giờ gần nhất từ DB để tính VN_AQI ngay.
- Commit offset sau khi đã gửi xong kết quả của cả lô (at-least-once; trùng lặp do gửi lại được
  db-sink xử lý idempotent).
- Chạy MỘT instance: kiểm tra không gian cần thấy mọi trạm.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from collections import Counter

from pydantic import ValidationError

from rwav_common.clock import reset_request
from rwav_common.kafka import create_consumer, create_producer, send_model, send_to_dlq, trace_id_of
from rwav_common.logging import setup_logging
from rwav_common.schemas import DeadLetter, Observation, utcnow
from rwav_common.settings import get_settings
from rwav_common.stations import load_stations
from rwav_common.topics import Topic
from services.qc_processor.rules import QualityControl

log = logging.getLogger("qc-processor")
BATCH = int(os.environ.get("QC_BATCH") or 2000)        # số bản ghi tối đa mỗi lô

GROUP = os.environ.get("QC_GROUP", "qc-processor")
OFFSET_RESET = os.environ.get("QC_OFFSET_RESET", "latest")


async def seed_from_db(qc: QualityControl) -> None:
    try:
        import asyncpg

        conn = await asyncpg.connect(get_settings().database_url, timeout=10)
        try:
            rows = await conn.fetch(
                """SELECT station_id, source, extract(epoch FROM time_bucket('1 hour', event_time))::bigint AS h,
                          avg(pm2_5) AS pm25, avg(pm10) AS pm10, count(pm2_5) AS n25, count(pm10) AS n10
                   FROM observations
                   WHERE event_time > now() - interval '13 hours' AND (pm2_5 IS NOT NULL OR pm10 IS NOT NULL)
                   GROUP BY 1, 2, 3""")
        finally:
            await conn.close()
        for r in rows:
            if r["pm25"] is not None:
                qc.seed_pm_hour(r["station_id"], r["source"], "pm2_5", r["h"] // 3600, r["pm25"], r["n25"])
            if r["pm10"] is not None:
                qc.seed_pm_hour(r["station_id"], r["source"], "pm10", r["h"] // 3600, r["pm10"], r["n10"])
        log.info("Nạp %d giờ-trạm PM từ DB để tính VN_AQI", len(rows))
    except Exception as e:  # noqa: BLE001
        log.warning("Không nạp được lịch sử PM (%s); AQI sẽ có sau 2–3 giờ", e)


async def main_async() -> None:
    qc = QualityControl(load_stations())
    await seed_from_db(qc)
    consumer = await create_consumer([Topic.RAW_WEATHER, Topic.RAW_AQI, Topic.CONTROL], group_id=GROUP,
                                     auto_offset_reset=OFFSET_RESET, max_poll_records=BATCH)
    # tuần 13 (load test): lô lớn hơn -> mỗi lần flush + commit (chờ Kafka xác nhận) gánh nhiều bản ghi hơn
    producer = await create_producer(linger_ms=10, max_batch_size=256 * 1024)
    counts: Counter = Counter()
    reasons: Counter = Counter()
    t0 = time.monotonic()
    log.info("qc-processor đọc raw.weather, raw.aqi (group %s, reset=%s)", GROUP, OFFSET_RESET)
    try:
        while True:
            batch = await consumer.getmany(timeout_ms=500, max_records=BATCH)
            for records in batch.values():
                for rec in records:
                    if rec.topic == Topic.CONTROL:      # replayer bắt đầu lại -> quên trạng thái QC của nguồn
                        src = reset_request(rec.value)
                        if src:
                            log.info("Xoá trạng thái QC nguồn %s (%d mục)", src, qc.reset_source(src))
                        continue
                    counts["in"] += 1
                    try:
                        obs = Observation.model_validate_json(rec.value)
                    except (ValidationError, ValueError) as e:
                        await send_to_dlq(producer, rec, e, stage="qc-processor:schema")
                        counts["bad"] += 1
                        reasons["schema"] += 1
                        continue
                    res = qc.check(obs, utcnow())
                    reasons.update(res.reasons)
                    if res.duplicate:
                        counts["duplicate"] += 1
                        continue
                    counts[res.flag] += 1
                    trace = trace_id_of(rec)
                    if res.flag == "bad":
                        dead = DeadLetter(original_topic=rec.topic, partition=rec.partition, offset=rec.offset,
                                          error=",".join(res.reasons), stage="qc-processor",
                                          payload=rec.value.decode("utf-8", errors="replace"))
                        await send_model(producer, Topic.DLQ, dead, key=obs.station_id, trace_id=trace)
                    else:
                        await send_model(producer, Topic.CLEAN_OBSERVATIONS, res.obs, key=obs.station_id,
                                         trace_id=trace)
            if batch:
                await producer.flush()
                await consumer.commit()
            if time.monotonic() - t0 >= 60:
                log.info("60s: vào %d · ok %d · suspect %d · bad %d · trùng %d · lý do %s", counts["in"],
                         counts["ok"], counts["suspect"], counts["bad"], counts["duplicate"],
                         dict(reasons.most_common(6)), extra={"counts": dict(counts), "reasons": dict(reasons)})
                counts.clear()
                reasons.clear()
                t0 = time.monotonic()
    finally:
        await consumer.stop()
        await producer.stop()


def run() -> None:
    setup_logging("qc-processor")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(main_async())
    except KeyboardInterrupt:
        log.info("Dừng qc-processor.")
