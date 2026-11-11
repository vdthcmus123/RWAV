"""insight-worker: alerts -> Insight Card (mục 5.7, 10 RWAV.md).

  Kafka `alerts` (mở / leo thang) ─► gom 60 s ─► tool truy vấn DB ─► Gemini viết thẻ ─► hậu kiểm số liệu
        ─► bảng insights ─► Redis rwav:live {"type": "insight"} ─► WebSocket ─► trang Cảnh báo
  Kafka `control` {"type": "insight.regenerate", "alert_id"} (nút "Tạo lại" trên giao diện) ─► sinh ngay.
  Tuần 11: bản tin hằng ngày lúc BULLETIN_HOUR giờ Việt Nam (mặc định 6) cho các nguồn BULLETIN_SOURCES
  (mặc định open_meteo); {"type": "bulletin.generate", "source"} trên `control` -> tạo ngay.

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
from services.ai.bulletin import generate_bulletin
from services.ai.card import CardResult, generate_card
from services.ai.llm import GeminiClient, LLMError, RateLimited
from services.ai.tools import VN, ToolRegistry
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
BULLETIN_HOUR = int(os.environ.get("BULLETIN_HOUR") or 6)
BULLETIN_SOURCES = [s.strip() for s in (os.environ.get("BULLETIN_SOURCES") or "open_meteo").split(",") if s.strip()]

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
        self.bulletin_done: dict[str, str] = {}      # nguồn -> ngày (giờ VN) đã có bản tin
        self.bulletin_requests: list[str] = []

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
        rows = await self.pool.fetch(
            "SELECT source, max(created_at) AS t FROM insights WHERE kind = 'daily_bulletin' GROUP BY 1")
        for r in rows:
            self.bulletin_done[r["source"]] = (r["t"].astimezone(UTC) + VN).strftime("%Y-%m-%d")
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

    async def bulletin(self, source: str) -> None:
        now = datetime.now(UTC)
        allowed, why_not = self.sched.llm_allowed(now)
        reg = ToolRegistry(self.pool, self.stations, default_source=source, rules=self.rules)
        res = await generate_bulletin(reg, self.llm if allowed else None)
        if self.llm is not None and allowed and res.requests:
            self.sched.record_llm(now, res.requests)
        elif self.llm is not None and why_not:
            res.fallback_reason = why_not
        iid = uuid.uuid4()
        await self.pool.execute(
            "INSERT INTO insights (insight_id, kind, alert_id, content, evidence, model, prompt_version, source, "
            "severity, mode, verified, meta) VALUES ($1, 'daily_bulletin', NULL, $2::jsonb, $3::jsonb, $4, $5, $6, "
            "NULL, $7, $8, $9::jsonb)", iid, json.dumps(res.content, ensure_ascii=False),
            json.dumps(res.evidence, ensure_ascii=False, default=str), res.model, res.prompt_version, source,
            res.mode, res.verified, json.dumps(res.meta(), ensure_ascii=False))
        self.bulletin_done[source] = (now + VN).strftime("%Y-%m-%d")
        self.counts[f"bulletin:{res.mode}"] += 1
        log.info("Bản tin %s (%s): %s%s", source, res.mode, res.content.get("headline"),
                 f" · dự phòng: {res.fallback_reason}" if res.fallback_reason else "")
        msg = {"type": "insight", "ts": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
               "data": {"insight_id": str(iid), "kind": "daily_bulletin", "source": source,
                        "title": res.content.get("title"), "mode": res.mode}}
        try:
            await self.redis.publish(CHANNEL, json.dumps(msg, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            log.warning("Không đẩy được lên Redis: %s", e)

    def bulletin_due(self, now: datetime) -> list[str]:
        local = now + VN
        today = local.strftime("%Y-%m-%d")
        due = list(dict.fromkeys(self.bulletin_requests))
        self.bulletin_requests.clear()
        if local.hour >= BULLETIN_HOUR:
            due += [s for s in BULLETIN_SOURCES if self.bulletin_done.get(s) != today and s not in due]
        return due

    async def worker(self) -> None:
        while True:
            now = datetime.now(UTC)
            for src in self.bulletin_due(now):
                try:
                    await self.bulletin(src)
                except Exception as e:  # noqa: BLE001
                    log.exception("Lỗi khi tạo bản tin %s: %s", src, e)
                    self.bulletin_done[src] = (now + VN).strftime("%Y-%m-%d")   # không thử dồn dập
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
            if data.get("type") == "bulletin.generate":
                self.bulletin_requests.append(data.get("source") or "open_meteo")
                self.counts["bulletin_request"] += 1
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
        log.info("insight-worker chạy: LLM %s · nguồn %s · gom %ss · tối đa %d thẻ LLM/giờ, %d lượt/ngày · "
                 "bản tin %d:00 cho %s",
                 f"Gemini {self.llm.model}" if self.llm else "TẮT (chưa có GEMINI_API_KEY, dùng thẻ theo mẫu)",
                 ",".join(sorted(SOURCES)), DEBOUNCE_S, MAX_PER_HOUR, MAX_REQ_DAY, BULLETIN_HOUR,
                 ",".join(BULLETIN_SOURCES))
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
