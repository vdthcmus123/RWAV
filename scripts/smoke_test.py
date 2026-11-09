"""Kiểm tra nhanh hạ tầng sau `docker compose up -d`.

1. Kafka: đủ topic; gửi N Observation vào topic `control` (không service nào ghi DB từ topic này,
   để dữ liệu thử không lọt vào bảng observations) rồi đọc lại đúng N bản ghi.
2. TimescaleDB: extension timescaledb, số trạm đã seed, hypertable & continuous aggregate.
3. Ghi thử 1 dòng observations (source='simulator') rồi xóa.
4. Redis: PING.

Chạy:  python scripts/smoke_test.py
"""

from __future__ import annotations

import asyncio
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta

from rwav_common import Observation, Topic, get_settings
from rwav_common.kafka import create_consumer, create_producer, send_model

EXPECTED_TOPICS = {t.value for t in Topic}
N_MESSAGES = 20

OK = "\033[32mOK\033[0m"
FAIL = "\033[31mFAIL\033[0m"


async def check_kafka() -> bool:
    from aiokafka.admin import AIOKafkaAdminClient

    s = get_settings()
    admin = AIOKafkaAdminClient(bootstrap_servers=s.kafka_bootstrap)
    await admin.start()
    try:
        # kafka-init có thể vẫn đang tạo topic ngay sau `docker compose up` -> đợi tối đa 60 giây
        deadline = time.monotonic() + 60
        while True:
            missing = EXPECTED_TOPICS - set(await admin.list_topics())
            if not missing or time.monotonic() > deadline:
                break
            print(f"  ... đang đợi kafka-init tạo topic (còn thiếu {len(missing)})")
            await asyncio.sleep(3)
    finally:
        await admin.close()
    if missing:
        print(f"[{FAIL}] Kafka thiếu topic: {sorted(missing)} (container kafka-init đã chạy chưa?)")
        return False
    print(f"[{OK}] Kafka có đủ {len(EXPECTED_TOPICS)} topic")

    run_id = uuid.uuid4().hex[:8]
    base = datetime.now(UTC).replace(microsecond=0)
    producer = await create_producer()
    t0 = time.perf_counter()
    try:
        for i in range(N_MESSAGES):
            obs = Observation(
                station_id="VN-HN-001",
                source="simulator",
                event_time=base + timedelta(seconds=i),
                lat=21.0285,
                lon=105.8542,
                metrics={"temperature_2m": 30.0 + i * 0.1, "relative_humidity_2m": 70.0},
                trace_id=f"smoke-{run_id}-{i}",
            )
            await send_model(producer, Topic.CONTROL, obs, key=obs.station_id)
        await producer.flush()
    finally:
        await producer.stop()

    consumer = await create_consumer([Topic.CONTROL], group_id=f"smoke-{run_id}")
    seen = 0
    try:
        deadline = time.monotonic() + 20
        while seen < N_MESSAGES and time.monotonic() < deadline:
            batch = await consumer.getmany(timeout_ms=1000)
            for records in batch.values():
                for rec in records:
                    obs = Observation.model_validate_json(rec.value)
                    if obs.trace_id and obs.trace_id.startswith(f"smoke-{run_id}-"):
                        seen += 1
    finally:
        await consumer.stop()
    dt = (time.perf_counter() - t0) * 1000
    if seen != N_MESSAGES:
        print(f"[{FAIL}] Kafka round-trip: đọc được {seen}/{N_MESSAGES} message")
        return False
    print(f"[{OK}] Kafka round-trip {N_MESSAGES} message trong {dt:.0f} ms")
    return True


async def check_db() -> bool:
    import asyncpg

    s = get_settings()
    conn = await asyncpg.connect(s.database_url)
    try:
        version = await conn.fetchval("SELECT extversion FROM pg_extension WHERE extname='timescaledb'")
        if not version:
            print(f"[{FAIL}] Chưa có extension timescaledb")
            return False
        print(f"[{OK}] TimescaleDB {version}")

        rows = await conn.fetch("SELECT kind, count(*) AS n FROM stations GROUP BY kind ORDER BY kind")
        counts = {r["kind"]: r["n"] for r in rows}
        if counts.get("province_center") != 34:
            print(f"[{FAIL}] Số điểm trung tâm tỉnh = {counts.get('province_center')} (cần 34)")
            return False
        print(f"[{OK}] Trạm đã seed: {counts}")

        hts = {r[0] for r in await conn.fetch("SELECT hypertable_name FROM timescaledb_information.hypertables")}
        caggs = {r[0] for r in await conn.fetch("SELECT view_name FROM timescaledb_information.continuous_aggregates")}
        if not {"observations", "anomaly_events"} <= hts or not {"obs_hourly", "obs_daily"} <= caggs:
            print(f"[{FAIL}] Hypertable={sorted(hts)}, CAgg={sorted(caggs)}")
            return False
        print(f"[{OK}] Hypertable {sorted(hts)} · Continuous aggregate {sorted(caggs)}")

        t = datetime(2000, 1, 1, tzinfo=UTC)
        async with conn.transaction():
            await conn.execute(
                """INSERT INTO observations (station_id, event_time, source, temperature_2m, qc_flag, ingest_time)
                   VALUES ('VN-HN-001', $1, 'simulator', 25.0, 'ok', now())""",
                t,
            )
            n = await conn.fetchval(
                "SELECT count(*) FROM observations WHERE event_time=$1 AND source='simulator'", t
            )
            await conn.execute("DELETE FROM observations WHERE event_time=$1 AND source='simulator'", t)
        if n != 1:
            print(f"[{FAIL}] Ghi thử observations thất bại")
            return False
        print(f"[{OK}] Ghi/đọc/xóa thử bảng observations")
        return True
    finally:
        await conn.close()


async def check_redis() -> bool:
    # Gửi lệnh PING theo giao thức RESP, không cần cài thư viện redis
    s = get_settings()
    host_port = s.redis_url.split("//", 1)[1].split("/", 1)[0]
    host, _, port = host_port.partition(":")
    reader, writer = await asyncio.open_connection(host, int(port or 6379))
    writer.write(b"*1\r\n$4\r\nPING\r\n")
    await writer.drain()
    reply = await asyncio.wait_for(reader.readline(), timeout=3)
    writer.close()
    if reply.strip() != b"+PONG":
        print(f"[{FAIL}] Redis trả về {reply!r}")
        return False
    print(f"[{OK}] Redis PONG")
    return True


async def main() -> int:
    results = []
    for name, check in (("Kafka", check_kafka), ("TimescaleDB", check_db), ("Redis", check_redis)):
        try:
            results.append(await check())
        except Exception as exc:  # noqa: BLE001
            print(f"[{FAIL}] {name}: {type(exc).__name__}: {exc}")
            results.append(False)
    ok = all(results)
    print("\nHạ tầng sẵn sàng ✔" if ok else "\nCó thành phần chưa sẵn sàng ✘")
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    sys.exit(asyncio.run(main()))
