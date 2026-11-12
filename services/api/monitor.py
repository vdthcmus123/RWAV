"""Giám sát pipeline cho trang System Health và Prometheus (tuần 12, mục 13 RWAV.md).

Không cần sửa từng service: số liệu lấy thẳng từ Kafka và từ cầu Kafka -> Redis của API.
  - Thông lượng theo topic  = độ tăng end offset (tổng các partition) / thời gian.
  - Consumer lag            = end offset − offset đã commit của từng consumer group (qc-processor, db-sink, ...).
  - Service đang chạy       = consumer group có thành viên (trạng thái Stable).
  - Độ trễ end-to-end       = thời điểm bản ghi clean.observations tới API − ingest_time (lúc ingestor/simulator/
                              replayer phát) -> p50/p95 trong 60 giây gần nhất.
Một tiến trình API (API_BRIDGE=1) lấy mẫu mỗi MONITOR_INTERVAL_S giây và ghi Redis `rwav:sys:monitor`; mọi
worker API đọc từ đó. /metrics xuất cùng số liệu theo định dạng Prometheus.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

log = logging.getLogger("api.monitor")

REDIS_KEY = "rwav:sys:monitor"
INTERVAL_S = float(os.environ.get("MONITOR_INTERVAL_S") or 10)
HISTORY = int(os.environ.get("MONITOR_HISTORY") or 180)          # 180 × 10 s = 30 phút
TOPICS = ("raw.weather", "raw.aqi", "clean.observations", "anomalies", "alerts", "dlq", "control")
LATENCY_WINDOW_S = 60

# độ trễ ingest -> API, ghi bởi cầu Kafka -> Redis (services/api/live.py)
LATENCY: deque[tuple[float, float, str]] = deque(maxlen=20000)


def record_latency(payload: dict, now: datetime | None = None) -> None:
    t = payload.get("ingest_time")
    if not t:
        return
    try:
        ing = datetime.fromisoformat(str(t).replace("Z", "+00:00"))
    except ValueError:
        return
    now = now or datetime.now(UTC)
    LATENCY.append((time.time(), (now - ing).total_seconds(), str(payload.get("source") or "")))


def quantile(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    k = (len(s) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def latency_stats(window_s: float = LATENCY_WINDOW_S, now: float | None = None) -> dict:
    now = now or time.time()
    by_src: dict[str, list[float]] = {}
    allv: list[float] = []
    for t, v, src in list(LATENCY):
        if now - t <= window_s and v >= 0:
            allv.append(v)
            by_src.setdefault(src, []).append(v)

    def pack(xs: list[float]) -> dict:
        return {"n": len(xs), "p50": _r(quantile(xs, 0.5)), "p95": _r(quantile(xs, 0.95)),
                "max": _r(max(xs, default=None))}

    return {**pack(allv), "by_source": {s: pack(v) for s, v in sorted(by_src.items())}}


def _r(x: float | None, nd: int = 3) -> float | None:
    return None if x is None else round(float(x), nd)


@dataclass
class Sample:
    t: float
    ends: dict[str, int]                                       # topic -> tổng end offset
    groups: dict[str, dict[str, Any]] = field(default_factory=dict)   # group -> {state, members, lag{topic}}


def rates(prev: Sample | None, cur: Sample) -> dict[str, float | None]:
    if prev is None or cur.t <= prev.t:
        return {t: None for t in cur.ends}
    dt = cur.t - prev.t
    return {t: round(max(0, cur.ends[t] - prev.ends.get(t, cur.ends[t])) / dt, 2) for t in cur.ends}


# Topic mà mỗi service đang đọc. Kafka giữ offset cũ của topic group KHÔNG còn đọc (VD db-sink từng đọc raw.*
# ở bản đầu) -> nếu cộng vào, lag "ảo" tăng mãi theo lượng dữ liệu thô. Group lạ: tính mọi topic.
GROUP_TOPICS: dict[str, set[str]] = {
    "qc-processor": {"raw.weather", "raw.aqi", "control"},
    "db-sink": {"clean.observations", "anomalies", "alerts"},
    "anomaly-processor": {"clean.observations", "control"},
    "alert-manager": {"clean.observations", "anomalies", "control"},
    "insight-worker": {"alerts", "control"},
    "api-live": {"clean.observations", "anomalies", "alerts"},
    "replayer": {"control"}, "simulator": {"control"},
}


def group_lag(end: dict[tuple[str, int], int], committed: dict[tuple[str, int], int],
              topics: set[str] | None = None) -> dict[str, int]:
    """Lag theo topic của một group: Σ (end − committed) trên các partition group đã commit (chỉ topic đang đọc)."""
    out: dict[str, int] = {}
    for (topic, p), off in committed.items():
        if off is None or off < 0 or (topic, p) not in end or (topics is not None and topic not in topics):
            continue
        out[topic] = out.get(topic, 0) + max(0, end[(topic, p)] - off)
    return out


def snapshot(prev: Sample | None, cur: Sample, history: list[dict]) -> dict:
    r = rates(prev, cur)
    lat = latency_stats()
    point = {"t": datetime.fromtimestamp(cur.t, UTC).isoformat(timespec="seconds"), "rates": r,
             "lag": {g: sum(v["lag"].values()) for g, v in cur.groups.items()},
             "p50": lat["p50"], "p95": lat["p95"]}
    history.append(point)
    del history[:-HISTORY]
    raw_in = sum(v or 0 for k, v in r.items() if k.startswith("raw."))
    dlq = r.get("dlq") or 0
    return {"available": True, "generated_at": point["t"], "interval_s": INTERVAL_S,
            "topics": [{"topic": t, "rate": r.get(t), "total": cur.ends[t]} for t in cur.ends],
            "groups": [{"group": g, **v, "lag_total": sum(v["lag"].values())} for g, v in sorted(cur.groups.items())],
            "latency": lat, "dlq_ratio": round(dlq / raw_in, 4) if raw_in else None,
            "history": history}


class KafkaProbe:
    """Đọc end offset các topic và offset/trạng thái các consumer group."""

    def __init__(self, bootstrap: str) -> None:
        self.bootstrap = bootstrap
        self.consumer = None
        self.admin = None

    async def start(self) -> None:
        from aiokafka import AIOKafkaConsumer
        from aiokafka.admin import AIOKafkaAdminClient

        self.consumer = AIOKafkaConsumer(bootstrap_servers=self.bootstrap, enable_auto_commit=False,
                                         client_id="api-monitor")
        await self.consumer.start()
        self.admin = AIOKafkaAdminClient(bootstrap_servers=self.bootstrap, client_id="api-monitor")
        await self.admin.start()

    async def stop(self) -> None:
        for c in (self.consumer, self.admin):
            if c is not None:
                with contextlib.suppress(Exception):
                    await c.close() if hasattr(c, "close") else await c.stop()

    async def describe(self, ids: list[str]) -> dict[str, dict]:
        """Trạng thái + số thành viên của các group. Gửi DescribeGroups v2 thay vì để aiokafka tự chọn v3:
        aiokafka 0.12 khai báo nhầm kiểu phản hồi của v3 (thiếu authorized_operations) -> lỗi
        "Buffer underrun decoding string" và đứt kết nối với Kafka 3.x."""
        from aiokafka.protocol.admin import DescribeGroupsRequest_v2

        out: dict[str, dict] = {}
        if not ids:
            return out
        try:
            by_node: dict[int, list[str]] = {}
            for gid in ids:
                by_node.setdefault(await self.admin.find_coordinator(gid), []).append(gid)
            for node, gids in by_node.items():
                resp = await self.admin._send_request(DescribeGroupsRequest_v2(groups=gids), node)
                for g in getattr(resp, "groups", []) or []:
                    out[g[1]] = {"state": g[2], "members": len(g[5] or [])}
        except Exception as e:  # noqa: BLE001
            log.debug("Không đọc được trạng thái consumer group: %s", e)
        return out

    async def sample(self) -> Sample:
        from aiokafka import TopicPartition

        await self.consumer.topics()                          # làm mới metadata
        tps = [TopicPartition(t, p) for t in TOPICS for p in sorted(self.consumer.partitions_for_topic(t) or [])]
        end_raw = await self.consumer.end_offsets(tps) if tps else {}
        end = {(tp.topic, tp.partition): int(v) for tp, v in end_raw.items()}
        ends = {t: sum(v for (tt, _), v in end.items() if tt == t) for t in TOPICS if any(k[0] == t for k in end)}
        groups: dict[str, dict] = {}
        try:
            listed = await self.admin.list_consumer_groups()
            ids = sorted({g[0] if isinstance(g, (tuple, list)) else str(g) for g in listed})
            # bỏ group tạm của công cụ (load test tạo group riêng mỗi lần chạy, để lại offset cũ -> lag ảo)
            ids = [g for g in ids if not g.startswith(("api-monitor", "loadtest-"))]
            desc = await self.describe(ids)
            for gid in ids:
                offs = await self.admin.list_consumer_group_offsets(gid)
                committed = {(tp.topic, tp.partition): int(getattr(m, "offset", -1)) for tp, m in offs.items()}
                groups[gid] = {"state": desc.get(gid, {}).get("state"), "members": desc.get(gid, {}).get("members"),
                               "lag": group_lag(end, committed, GROUP_TOPICS.get(gid))}
        except Exception as e:  # noqa: BLE001
            log.debug("Không đọc được consumer group: %s", e)
        return Sample(time.time(), ends, groups)


async def monitor_loop(redis, bootstrap: str) -> None:
    probe: KafkaProbe | None = None
    prev: Sample | None = None
    history: list[dict] = []
    while True:
        try:
            if probe is None:
                probe = KafkaProbe(bootstrap)
                await probe.start()
            cur = await probe.sample()
            snap = snapshot(prev, cur, history)
            prev = cur
            await redis.set(REDIS_KEY, json.dumps(snap, ensure_ascii=False), ex=int(INTERVAL_S * 6))
        except asyncio.CancelledError:
            if probe:
                await probe.stop()
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("Giám sát Kafka lỗi: %s — thử lại", e)
            if probe:
                await probe.stop()
            probe, prev = None, None
        await asyncio.sleep(INTERVAL_S)


# ------------------------------------------------------------------ Prometheus
def _esc(v: str) -> str:
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def prometheus_text(snap: dict | None, db: dict, extra: dict) -> str:
    """Định dạng text exposition 0.0.4 (không cần thư viện prometheus_client)."""
    lines: list[str] = []

    def metric(name: str, typ: str, help_: str, samples: list[tuple[dict, float | None]]) -> None:
        lines.append(f"# HELP {name} {help_}")
        lines.append(f"# TYPE {name} {typ}")
        for labels, v in samples:
            if v is None:
                continue
            lab = ",".join(f'{k}="{_esc(x)}"' for k, x in labels.items())
            lines.append(f"{name}{{{lab}}} {float(v):g}" if lab else f"{name} {float(v):g}")

    if snap and snap.get("available"):
        metric("rwav_messages_in_total", "counter", "Tổng message đã ghi vào topic (end offset)",
               [({"topic": t["topic"]}, t["total"]) for t in snap["topics"]])
        metric("rwav_topic_rate", "gauge", "Thông lượng message/giây theo topic",
               [({"topic": t["topic"]}, t["rate"]) for t in snap["topics"]])
        metric("rwav_consumer_lag", "gauge", "Số message chưa xử lý của consumer group",
               [({"group": g["group"], "topic": t}, v) for g in snap["groups"] for t, v in g["lag"].items()])
        metric("rwav_consumer_members", "gauge", "Số thành viên đang chạy của consumer group",
               [({"group": g["group"]}, g.get("members")) for g in snap["groups"]])
        lat = snap.get("latency") or {}
        metric("rwav_e2e_latency_seconds", "summary", "Độ trễ ingest -> API (60 giây gần nhất)",
               [({"quantile": "0.5"}, lat.get("p50")), ({"quantile": "0.95"}, lat.get("p95"))])
        metric("rwav_dlq_ratio", "gauge", "Tỉ lệ bản ghi vào DLQ / bản ghi thô", [({}, snap.get("dlq_ratio"))])
    metric("rwav_alerts_open", "gauge", "Cảnh báo đang mở",
           [({"source": s}, v) for s, v in db.get("alerts_open", {}).items()])
    metric("rwav_anomalies_1h", "gauge", "Sự kiện bất thường trong 1 giờ",
           [({"source": s}, v) for s, v in db.get("anomalies_1h", {}).items()])
    metric("rwav_insights_24h", "gauge", "Insight/bản tin AI 24 giờ theo chế độ",
           [({"mode": m}, v) for m, v in db.get("insights_24h", {}).items()])
    metric("rwav_llm_calls_total", "counter", "Lượt gọi LLM của AI Analyst (từ khi API khởi động)",
           [({}, extra.get("llm_calls"))])
    metric("rwav_llm_tokens_total", "counter", "Token LLM của AI Analyst", [({}, extra.get("llm_tokens"))])
    metric("rwav_ws_clients", "gauge", "Client WebSocket đang kết nối", [({}, extra.get("ws_clients"))])
    return "\n".join(lines) + "\n"
