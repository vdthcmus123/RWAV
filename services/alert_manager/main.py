"""alert-manager: clean.observations + anomalies -> alerts (mục 5.5, 9 RWAV.md).

- Hazard tức thời (nắng nóng, gió mạnh, không khí) xét trên từng bản ghi clean.observations.
- Hazard theo 24 giờ (rét: nhiệt độ TB 24h; mưa lớn: tổng mưa 24h) tính từ TimescaleDB mỗi ALERT_DB_INTERVAL_S giây.
- Bất thường kéo dài: sự kiện `persistent` trên topic anomalies có d8_hours >= min_hours.
- Phát trạng thái mới nhất của mỗi cảnh báo vào topic `alerts` (key = alert_id, topic compact);
  db-sink ghi bảng alerts + alert_history; API đẩy qua WebSocket; thông báo ra Telegram nếu cấu hình.
- Khởi động lại: nạp các cảnh báo chưa kết thúc từ DB để tiếp tục vòng đời, không mở trùng.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from rwav_common.clock import ensure_clock
from rwav_common.kafka import create_consumer, create_producer, send_model
from rwav_common.logging import setup_logging
from rwav_common.schemas import Alert, AnomalyEvent, Observation
from rwav_common.settings import get_settings
from rwav_common.stations import load_stations
from rwav_common.topics import Topic
from services.alert_manager.engine import AlertEngine, load_rules
from services.alert_manager.notify import TelegramNotifier

log = logging.getLogger("alert-manager")

GROUP = os.environ.get("ALERT_GROUP", "alert-manager")
OFFSET_RESET = os.environ.get("ALERT_OFFSET_RESET", "latest")
DB_INTERVAL_S = int(os.environ.get("ALERT_DB_INTERVAL_S") or 300)
RULES_PATH = os.environ.get("HAZARD_RULES") or str(Path(__file__).resolve().parents[2] / "config" / "hazard_rules.yaml")
STREAM_INPUTS = ("temperature_2m", "wind_gusts_10m", "aqi")
SOURCES = ("open_meteo", "simulator", "replay")

REGION_NAME = {"tbb": "Tây Bắc Bộ", "dbb": "Đông Bắc Bộ", "dbbb": "Đồng bằng Bắc Bộ", "btb": "Bắc Trung Bộ",
               "ttb": "Trung Trung Bộ", "ntb": "Nam Trung Bộ", "tn": "Tây Nguyên", "nb": "Nam Bộ"}

ENSURE_SCHEMA = [
    "ALTER TABLE alerts ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'open_meteo'",
    "ALTER TABLE alerts ADD COLUMN IF NOT EXISTS title TEXT",
    "ALTER TABLE alerts ADD COLUMN IF NOT EXISTS peak_station_id TEXT",
]

# Tổng hợp 24 giờ tính tới "bây giờ" của nguồn (replay: đồng hồ phát lại — rwav_common/clock.py)
SQL_24H = """
SELECT station_id,
       count(temp_avg) AS temp_hours, avg(temp_avg) AS temp_mean_24h,
       count(precip_sum) AS precip_hours, sum(precip_sum) AS precip_amount_24h
FROM obs_hourly
WHERE source = $1 AND bucket > rwav_now($1) - INTERVAL '24 hours' AND bucket <= rwav_now($1)
GROUP BY 1
"""
# nguồn có precipitation là cường độ mm/giờ: tổng 24h = Σ (trung bình cường độ trong từng giờ)
SQL_RATE_24H = """
SELECT station_id, sum(a) AS precip_rate_24h, count(*) AS hours FROM (
  SELECT station_id, date_trunc('hour', event_time) AS h, avg(precipitation) AS a
  FROM observations WHERE source = $1 AND event_time > rwav_now($1) - INTERVAL '24 hours'
    AND event_time <= rwav_now($1) AND precipitation IS NOT NULL
  GROUP BY 1, 2) x GROUP BY 1
"""
REPLAY_INTERVAL_S = int(os.environ.get("ALERT_REPLAY_INTERVAL_S") or 15)


class App:
    def __init__(self) -> None:
        self.rules = load_rules(RULES_PATH)
        stations = load_stations()
        self.engine = AlertEngine(self.rules, {s.station_id: s.region_code for s in stations},
                                  {s.station_id: s.name for s in stations}, REGION_NAME)
        self.notifier = TelegramNotifier()
        self.producer = None
        self.counts: Counter = Counter()

    async def db(self):
        import asyncpg

        return await asyncpg.connect(get_settings().database_url, timeout=15)

    async def restore(self) -> None:
        conn = await self.db()
        try:
            for ddl in ENSURE_SCHEMA:
                await conn.execute(ddl)
            await ensure_clock(conn)
            rows = await conn.fetch("SELECT * FROM alerts WHERE status <> 'resolved'")
        finally:
            await conn.close()
        for r in rows:
            try:
                self.engine.restore(Alert(
                    alert_id=r["alert_id"], source=r["source"], hazard_type=r["hazard_type"], severity=r["severity"],
                    status=r["status"], region=r["region"], title=r["title"] or "", station_ids=list(r["station_ids"]),
                    started_at=r["started_at"], updated_at=r["updated_at"], peak_value=r["peak_value"] or 0,
                    peak_station_id=r["peak_station_id"], summary=r["summary"] or ""))
            except (ValidationError, ValueError) as e:
                log.warning("Bỏ qua cảnh báo không khôi phục được %s: %s", r["alert_id"], e)
        log.info("Khôi phục %d cảnh báo đang mở từ DB", len(self.engine.groups))

    async def emit(self, alerts, notices) -> None:
        for a in alerts:
            await send_model(self.producer, Topic.ALERTS, a, key=str(a.alert_id))
            self.counts[f"alert:{a.status}"] += 1
            log.info("Cảnh báo %s %s %s [%s] %s", a.status, a.source, a.title, a.severity, a.summary)
        for n in notices:
            await self.notifier.send(n, REGION_NAME.get(n.alert.region, n.alert.region))
            self.counts["notice"] += 1

    def handle_observation(self, obs: Observation):
        bad = {r.split(":", 1)[1] for r in obs.qc_reasons if ":" in r}
        alerts, notices = [], []
        for m in STREAM_INPUTS:
            v = obs.metrics.get(m)
            if v is None or m in bad:
                continue
            a, n = self.engine.update(obs.source, m, obs.station_id, v, obs.event_time)
            alerts += a
            notices += n
        return alerts, notices

    def handle_anomaly(self, ev: AnomalyEvent):
        if ev.anomaly_type != "persistent":
            return [], []
        return self.engine.update(ev.source, "anomaly_persistent", ev.station_id, abs(ev.deviation), ev.event_time,
                                  extra={"hours": ev.detectors.get("d8_hours", 0)})

    async def periodic(self) -> None:
        """Hazard theo 24 giờ (rét, mưa lớn) + kết thúc hazard theo sự kiện đã quá hạn.
        Nguồn thường: mỗi DB_INTERVAL_S theo giờ máy. Nguồn replay: mỗi REPLAY_INTERVAL_S khi đồng hồ phát lại
        đã tiến (phát ×360 thì 5 phút thật = 30 giờ dữ liệu, cần tính dày hơn)."""
        last_full = 0.0
        last_replay_clock = None
        while True:
            try:
                due = []
                if time.monotonic() - last_full >= DB_INTERVAL_S:
                    due += [s for s in SOURCES if s != "replay"]
                    last_full = time.monotonic()
                conn = await self.db()
                try:
                    clock = await conn.fetchval("SELECT clock FROM source_clock WHERE source = 'replay'")
                    if clock is not None and clock != last_replay_clock:
                        due.append("replay")
                        last_replay_clock = clock
                    alerts, notices = [], []
                    for src in due:
                        now = clock if src == "replay" else datetime.now(UTC)
                        a, n = await self.check_24h(conn, src, now)
                        alerts += a
                        notices += n
                finally:
                    await conn.close()
                await self.emit(alerts, notices)
                await self.producer.flush()
            except Exception as e:  # noqa: BLE001
                log.warning("Vòng tính hazard 24 giờ lỗi: %s", e)
            await asyncio.sleep(REPLAY_INTERVAL_S)

    async def check_24h(self, conn, src: str, now: datetime):
        rows = await conn.fetch(SQL_24H, src)
        rate = {}
        if self.rules.precip_mode.get(src, "amount") == "rate":
            rate = {r["station_id"]: r for r in await conn.fetch(SQL_RATE_24H, src)}
        alerts, notices = [], []
        for r in rows:
            sid = r["station_id"]
            if r["temp_hours"] >= 18 and r["temp_mean_24h"] is not None:
                a, n = self.engine.update(src, "temp_mean_24h", sid, float(r["temp_mean_24h"]), now)
                alerts += a
                notices += n
            if self.rules.precip_mode.get(src, "amount") == "rate":
                rr = rate.get(sid)
                p, hours = (None, 0) if rr is None else (rr["precip_rate_24h"], rr["hours"])
            else:
                p, hours = r["precip_amount_24h"], r["precip_hours"]
            if p is not None and hours >= 12:
                a, n = self.engine.update(src, "precip_sum_24h", sid, float(p), now)
                alerts += a
                notices += n
        a, n = self.engine.tick(src, now)
        return alerts + a, notices + n

    def handle_control(self, raw: bytes) -> None:
        """Lệnh {"type": "source.reset", "source": "replay"}: replayer bắt đầu phát lại -> quên trạng thái cũ."""
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        if msg.get("type") == "source.reset" and msg.get("source"):
            n = self.engine.reset_source(str(msg["source"]))
            log.info("Xoá trạng thái nguồn %s (%d mục) theo lệnh control", msg["source"], n)

    async def run(self) -> None:
        for attempt in range(1, 31):
            try:
                await self.restore()
                break
            except Exception as e:  # noqa: BLE001
                log.warning("Chưa kết nối được DB (lần %d): %s", attempt, e)
                await asyncio.sleep(2)
        self.producer = await create_producer()
        consumer = await create_consumer([Topic.CLEAN_OBSERVATIONS, Topic.ANOMALIES, Topic.CONTROL], group_id=GROUP,
                                         auto_offset_reset=OFFSET_RESET)
        bg = asyncio.create_task(self.periodic())
        log.info("alert-manager chạy: %d hazard (%s), Telegram %s", len(self.rules.hazards),
                 ", ".join(self.rules.hazards), "BẬT" if self.notifier.enabled else "tắt (chỉ log)")
        t0 = time.monotonic()
        try:
            while True:
                batch = await consumer.getmany(timeout_ms=500, max_records=500)
                for records in batch.values():
                    for rec in records:
                        self.counts["in"] += 1
                        if rec.topic == Topic.CONTROL:
                            self.handle_control(rec.value)
                            continue
                        try:
                            if rec.topic == Topic.ANOMALIES:
                                a, n = self.handle_anomaly(AnomalyEvent.model_validate_json(rec.value))
                            else:
                                a, n = self.handle_observation(Observation.model_validate_json(rec.value))
                        except (ValidationError, ValueError):
                            self.counts["invalid"] += 1
                            continue
                        await self.emit(a, n)
                if batch:
                    await self.producer.flush()
                    await consumer.commit()
                if time.monotonic() - t0 >= 60:
                    log.info("60s: vào %d · %s · đang mở %d", self.counts["in"],
                             {k: v for k, v in self.counts.items() if k != "in"}, len(self.engine.groups))
                    self.counts.clear()
                    t0 = time.monotonic()
        finally:
            bg.cancel()
            await consumer.stop()
            await self.producer.stop()
            await self.notifier.close()


def run() -> None:
    setup_logging("alert-manager")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(App().run())
    except KeyboardInterrupt:
        log.info("Dừng alert-manager.")
