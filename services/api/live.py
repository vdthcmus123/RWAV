"""Kênh realtime: Kafka -> Redis pub/sub -> WebSocket.

- `kafka_to_redis`: MỘT tiến trình (API_BRIDGE=1) đọc clean.observations (và sau này anomalies, alerts),
  rút gọn message rồi PUBLISH lên kênh Redis `rwav:live`.
- `LiveHub`: mỗi worker API SUBSCRIBE kênh đó một lần và phát lại cho các WebSocket của nó
  -> chạy nhiều worker/replica vẫn đúng mà không cần mỗi worker tự đọc Kafka.

Định dạng message (mục 11.2): {"type": "observation" | "system" | ..., "ts": ISO8601, "data": {...}}
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections import Counter
from datetime import UTC, datetime

from services.api.monitor import record_latency

log = logging.getLogger("api.live")

CHANNEL = "rwav:live"
TOPIC_TYPES = {"clean.observations": "observation", "anomalies": "anomaly", "alerts": "alert"}


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def compact(topic: str, payload: dict) -> dict:
    """Rút gọn message Kafka thành message WebSocket."""
    typ = TOPIC_TYPES.get(topic, topic)
    if typ == "observation":
        data = {k: payload.get(k) for k in ("station_id", "source", "event_time", "qc_flag")}
        data["metrics"] = {k: v for k, v in (payload.get("metrics") or {}).items() if v is not None}
        if payload.get("qc_reasons"):
            data["qc_reasons"] = payload["qc_reasons"]
    elif typ == "anomaly":
        data = {k: payload.get(k) for k in ("anomaly_id", "station_id", "source", "event_time", "metric", "value",
                                            "expected", "deviation", "score", "anomaly_type", "detectors")}
    else:
        data = {k: v for k, v in payload.items() if k != "trace_id"}
    return {"type": typ, "ts": now_iso(), "data": data}


async def kafka_to_redis(redis, topics=("clean.observations", "anomalies", "alerts")) -> None:
    from rwav_common.kafka import create_consumer

    while True:
        try:
            consumer = await create_consumer(list(topics), group_id="api-live", auto_offset_reset="latest",
                                             enable_auto_commit=True)
            log.info("Cầu Kafka -> Redis đọc %s", list(topics))
            try:
                async for rec in consumer:
                    try:
                        payload = json.loads(rec.value)
                        if rec.topic == "clean.observations":
                            record_latency(payload)
                        msg = compact(rec.topic, payload)
                    except (ValueError, TypeError):
                        continue
                    await redis.publish(CHANNEL, json.dumps(msg, ensure_ascii=False))
            finally:
                await consumer.stop()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("Cầu Kafka -> Redis lỗi: %s — thử lại sau 5s", e)
            await asyncio.sleep(5)


class LiveHub:
    def __init__(self, redis) -> None:
        self.redis = redis
        self.clients: dict[object, str] = {}  # websocket -> bộ lọc nguồn ("all" hoặc tên nguồn)
        self.counts: Counter = Counter()
        self._tasks: list[asyncio.Task] = []

    async def start(self) -> None:
        self._tasks = [asyncio.create_task(self._listen()), asyncio.create_task(self._heartbeat())]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t

    def add(self, ws, source: str) -> None:
        self.clients[ws] = source

    def remove(self, ws) -> None:
        self.clients.pop(ws, None)

    async def _send(self, ws, text: str) -> None:
        try:
            await asyncio.wait_for(ws.send_text(text), timeout=2)
        except Exception:  # noqa: BLE001 — client chậm/đứt: bỏ
            self.remove(ws)

    async def broadcast(self, msg: dict, raw: str | None = None) -> None:
        raw = raw or json.dumps(msg, ensure_ascii=False)
        src = (msg.get("data") or {}).get("source")
        targets = [ws for ws, f in list(self.clients.items()) if f == "all" or src is None or f == src]
        if targets:
            await asyncio.gather(*(self._send(ws, raw) for ws in targets))

    async def _listen(self) -> None:
        while True:
            try:
                pubsub = self.redis.pubsub()
                await pubsub.subscribe(CHANNEL)
                log.info("LiveHub đã subscribe %s", CHANNEL)
                async for item in pubsub.listen():
                    if item.get("type") != "message":
                        continue
                    raw = item["data"]
                    raw = raw.decode() if isinstance(raw, bytes) else raw
                    msg = json.loads(raw)
                    self.counts[msg.get("type", "?")] += 1
                    await self.broadcast(msg, raw)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                log.warning("LiveHub mất kết nối Redis: %s — thử lại sau 3s", e)
                await asyncio.sleep(3)

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(15)
            msg = {"type": "system", "ts": now_iso(),
                   "data": {"clients": len(self.clients), "messages_15s": dict(self.counts)}}
            self.counts.clear()
            await self.broadcast(msg)
