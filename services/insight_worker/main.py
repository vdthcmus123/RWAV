"""insight-worker: alerts -> Insight Card (mục 5.7, 10 RWAV.md).

  Kafka `alerts` (mở / leo thang) ─► gom 60 s ─► tool truy vấn DB ─► Gemini viết thẻ ─► hậu kiểm số liệu
        ─► bảng insights ─► Redis rwav:live {"type": "insight"} ─► WebSocket ─► trang Cảnh báo
  Kafka `control` {"type": "insight.regenerate", "alert_id"} (nút "Tạo lại" trên giao diện) ─► sinh ngay.

Biến môi trường:
  GEMINI_API_KEY, GEMINI_MODEL (mặc định gemini-3.5-flash-lite)  — không có key -> thẻ theo mẫu
  INSIGHT_SOURCES=open_meteo,replay   INSIGHT_DEBOUNCE_S=60
  INSIGHT_MAX_PER_HOUR=15  INSIGHT_MAX_REQUESTS_PER_DAY=300      — vượt -> thẻ theo mẫu
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rwav_common.kafka import create_consumer
from rwav_common.logging import setup_logging
from rwav_common.settings import get_settings
from rwav_common.stations import load_stations
from rwav_common.topics import Topic
from services.ai.card import CardResult, generate_card
from services.ai.llm import GeminiClient, LLMError, RateLimited
from services.ai.tools import ToolRegistry
from services.insight_worker.scheduler import SEV_RANK, Pending, Scheduler

log = logging.getLogger("insight-worker")

GROUP = os.environ.get("INSIGHT_GROUP", "insight-worker")
OFFSET_RESET = os.environ.get("INSIGHT_OFFSET_RESET", "latest")
SOURCES = {s.strip() for s in (os.environ.get("INSIGHT_SOURCES") or "open_meteo,replay").split(",") if s.strip()}
DEBOUNCE_S = float(os.environ.get("INSIGHT_DEBOUNCE_S") or 60)
MAX_PER_HOUR = int(os.environ.get("INSIGHT_MAX_PER_HOUR") or 15)
MAX_REQ_DAY = int(os.environ.get("INSIGHT_MAX_REQUESTS_PER_DAY") or 300)
RULES_PATH = os.environ.get("HAZARD_RULES") or str(Path(__file__).resolve().parents[2] / "config" / "hazard_rules.yaml")
CHANNEL = "rwav:live"

ENSURE_SCHEMA = [
    "ALTER TABLE insights ADD COLUMN IF NOT EXISTS source TEXT",
    "ALTER TABLE insights ADD COLUMN IF NOT EXISTS severity TEXT",
    "ALTER TABLE insights ADD COLUMN IF NOT EXISTS mode TEXT",
    "ALTER TABLE insights ADD COLUMN IF NOT EXISTS verified BOOLEAN",
    "ALTER TABLE insights ADD COLUMN IF NOT EXISTS meta JSONB",
    "CREATE INDEX IF NOT EXISTS insights_alert_idx ON insights (alert_id, created_at DESC)",
]
SQL_INSERT = """
INSERT INTO insights (insight_id, kind, alert_id, content, evidence, model, prompt_version, source, severity, mode,
                      verified, meta)
VALUES ($1, 'alert_card', $2, $3::jsonb, $4::jsonb, $5, $6, $7, $8, $9, $10, $11::jsonb)
"""


def load_rules() -> dict:
    import yaml

    try:
        return yaml.safe_load(Path(RULES_PATH).read_text(encoding="utf-8")) or {}
    except OSError:
        return {}


class App:
    def __init__(self) -> None:
        self.stations = load_stations()
        self.rules = load_rules()
        self.llm = GeminiClient.from_env()
        self.sched = Scheduler(SOURCES, timedelta(seconds=DEBOUNCE_S), MAX_PER_HOUR, MAX_REQ_DAY)
        self.pool = None
        self.redis = None
        self.counts: Counter = Counter()

    async def connect(self) -> None:
        import asyncpg
        from redis.asyncio import Redis

        s = get_settings()
        for attempt in range(1, 31):
            try:
                self.pool = await asyncpg.create_pool(s.database_url, min_size=1, max_size=4)
                break
            except Exception as e:  # noqa: BLE001
                log.warning("Chưa kết nối được DB (lần %d): %s", attempt, e)
                await asyncio.sleep(2)
        async with self.pool.acquire() as conn:
            for ddl in ENSURE_SCHEMA:
                await conn.execute(ddl)
            rows = await conn.fetch("SELECT alert_id, severity FROM insights "
                                    "WHERE kind = 'alert_card' AND created_at > now() - interval '7 days'")
        for r in rows:  # đã có thẻ cho mức nào -> không sinh lại mức đó sau khi khởi động lại
            aid, sev = str(r["alert_id"]), r["severity"] or "low"
            if SEV_RANK.get(sev, 0) > SEV_RANK.get(self.sched.done.get(aid, ""), -1):
                self.sched.done[aid] = sev
        self.redis = Redis.from_url(s.redis_url)

    async def produce(self, p: Pending) -> None:
        now = datetime.now(UTC)
        row = await self.pool.fetchrow(
            "SELECT alert_id, source, severity, status, title FROM alerts WHERE alert_id = $1", uuid.UUID(p.alert_id))
        if row is None:                       # db-sink chưa ghi kịp
            if not self.sched.retry_later(p, now):
                log.warning("Bỏ cảnh báo %s: không thấy trong DB", p.alert_id)
            return
        allowed, why_not = self.sched.llm_allowed(now)
        reg = ToolRegistry(self.pool, self.stations, default_source=row["source"], rules=self.rules)
        llm = self.llm if allowed else None
        try:
            res: CardResult = await generate_card(reg, p.alert_id, llm)
        except (LLMError, ValueError) as e:
            log.warning("Không sinh được thẻ cho %s: %s", p.alert_id, e)
            self.sched.retry_later(p, now, timedelta(minutes=2))
            return
        if llm is not None:
            if res.mode == "llm" or res.requests:
                self.sched.record_llm(now, max(res.requests, 1))
            if res.fallback_reason and "hết hạn mức" in res.fallback_reason:
                self.sched.pause_llm(now, None)
        elif self.llm is not None and why_not:
            res.fallback_reason = why_not
        await self.save(row, res)
        self.sched.finish(p, row["severity"])

    async def save(self, alert, res: CardResult) -> None:
        iid = uuid.uuid4()
        content = {**res.content, "alert_title": alert["title"], "alert_status": alert["status"]}
        await self.pool.execute(SQL_INSERT, iid, alert["alert_id"], json.dumps(content, ensure_ascii=False),
                                json.dumps(res.evidence, ensure_ascii=False, default=str), res.model,
                                res.prompt_version, alert["source"], alert["severity"], res.mode, res.verified,
                                json.dumps(res.meta(), ensure_ascii=False))
        self.counts[f"card:{res.mode}"] += 1
        log.info("Insight %s cho %s [%s] %s · %s%s", res.mode, alert["title"], alert["severity"],
                 res.content.get("title"), "đã kiểm số liệu" if res.verified else "CHƯA khớp số liệu",
                 f" · dự phòng: {res.fallback_reason}" if res.fallback_reason else "")
        msg = {"type": "insight", "ts": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
               "data": {"insight_id": str(iid), "alert_id": str(alert["alert_id"]), "source": alert["source"],
                        "title": res.content.get("title"), "severity": alert["severity"], "mode": res.mode}}
        try:
            await self.redis.publish(CHANNEL, json.dumps(msg, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            log.warning("Không đẩy được lên Redis: %s", e)

    async def worker(self) -> None:
        while True:
            now = datetime.now(UTC)
            for p in self.sched.due(now):
                try:
                    await self.produce(p)
                except RateLimited as e:
                    self.sched.pause_llm(now, e.retry_after)
                except Exception as e:  # noqa: BLE001
                    log.exception("Lỗi khi sinh thẻ %s: %s", p.alert_id, e)
                    self.sched.retry_later(p, now, timedelta(minutes=2))
            await asyncio.sleep(2)

    def handle(self, topic: str, value: bytes) -> None:
        data = json.loads(value)
        now = datetime.now(UTC)
        if topic == Topic.CONTROL:
            if data.get("type") == "insight.regenerate" and data.get("alert_id"):
                self.sched.force(str(data["alert_id"]), data.get("source", ""), now)
                self.counts["regenerate"] += 1
            return
        if self.sched.offer(data, now):
            self.counts["queued"] += 1

    async def run(self) -> None:
        await self.connect()
        consumer = await create_consumer([Topic.ALERTS, Topic.CONTROL], group_id=GROUP,
                                         auto_offset_reset=OFFSET_RESET)
        bg = asyncio.create_task(self.worker())
        log.info("insight-worker chạy: LLM %s · nguồn %s · gom %ss · tối đa %d thẻ LLM/giờ, %d lượt/ngày",
                 f"Gemini {self.llm.model}" if self.llm else "TẮT (chưa có GEMINI_API_KEY, dùng thẻ theo mẫu)",
                 ",".join(sorted(SOURCES)), DEBOUNCE_S, MAX_PER_HOUR, MAX_REQ_DAY)
        t0 = asyncio.get_running_loop().time()
        try:
            while True:
                batch = await consumer.getmany(timeout_ms=1000, max_records=200)
                for records in batch.values():
                    for rec in records:
                        try:
                            self.handle(rec.topic, rec.value)
                        except (ValueError, KeyError, TypeError):
                            self.counts["invalid"] += 1
                if batch:
                    await consumer.commit()
                if asyncio.get_running_loop().time() - t0 >= 300:
                    log.info("5 phút: %s · đang chờ %d", dict(self.counts), len(self.sched.pending))
                    self.counts.clear()
                    t0 = asyncio.get_running_loop().time()
        finally:
            bg.cancel()
            await consumer.stop()
            await self.pool.close()
            await self.redis.aclose()


def run() -> None:
    setup_logging("insight-worker")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(App().run())
    except KeyboardInterrupt:
        log.info("Dừng insight-worker.")
