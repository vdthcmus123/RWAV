"""RWAV API (FastAPI): REST + WebSocket.

  GET  /api/health
  GET  /api/stations
  GET  /api/observations/latest?source=open_meteo&max_age_hours=6
  GET  /api/stations/{station_id}/timeseries?metric=temperature_2m&source=open_meteo&hours=72&bucket=hour
  GET  /api/national/hourly?source=open_meteo&hours=48
  GET  /api/stations/{station_id}/forecast
  GET  /api/anomalies?source=&hours=24&station_id=&metric=&anomaly_type=&limit=500
  GET  /api/anomalies/heatmap?source=&hours=72
  GET  /api/anomalies/summary?source=&hours=24
  GET  /api/alerts?source=&status=active|resolved|all&hours=168&region=
  GET  /api/alerts/rules
  GET  /api/alerts/{alert_id}            (kèm Insight Card mới nhất)
  POST /api/alerts/{alert_id}/insight    (yêu cầu sinh lại thẻ)
  GET  /api/insights
  GET  /api/insights/bulletin/latest     POST /api/insights/bulletin   (bản tin hằng ngày, tuần 11)
  GET  /api/ai/status   POST /api/ai/chat   POST /api/ai/explain      (AI Analyst, SSE, tuần 11)
  GET  /api/eval/detectors
  GET  /api/system/summary
  GET  /api/system/pipeline   GET /metrics                (System Health, Prometheus, tuần 12)
  GET  /api/replay   POST /api/replay/start   POST /api/replay/control   POST /api/simulator/inject
  WS   /ws/live?source=open_meteo|simulator|all

Tài liệu tương tác: http://localhost:8000/docs
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from rwav_common.clock import ensure_clock
from rwav_common.logging import setup_logging
from rwav_common.settings import get_settings
from services.api import forecast as fc
from services.api import monitor as mon
from services.api import queries as q
from services.api.live import LiveHub, kafka_to_redis, now_iso
from services.api.monitor import monitor_loop

log = logging.getLogger("api")
Source = Literal["open_meteo", "simulator", "replay", "aqicn", "openaq", "loadtest"]
Metric = Literal["temperature_2m", "relative_humidity_2m", "precipitation", "wind_speed_10m", "wind_gusts_10m",
                 "wind_direction_10m", "surface_pressure", "pm2_5", "pm10", "aqi"]
CACHE_TTL_S = int(os.environ.get("API_CACHE_TTL_S") or 30)


async def _connect_pool(dsn: str):
    import asyncpg

    for attempt in range(1, 31):
        try:
            return await asyncpg.create_pool(dsn, min_size=1, max_size=int(os.environ.get("API_DB_POOL") or 8))
        except Exception as e:  # noqa: BLE001
            log.warning("Chưa kết nối được DB (lần %d): %s", attempt, e)
            await asyncio.sleep(2)
    raise RuntimeError("Không kết nối được TimescaleDB")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from redis.asyncio import Redis

    setup_logging("api")
    s = get_settings()
    app.state.pool = await _connect_pool(s.database_url)
    async with app.state.pool.acquire() as conn:
        await ensure_clock(conn)
    app.state.redis = Redis.from_url(s.redis_url, decode_responses=False)
    import httpx

    app.state.http = httpx.AsyncClient(timeout=20, headers={"User-Agent": "rwav-api/0.7"})
    app.state.hub = LiveHub(app.state.redis)
    await app.state.hub.start()
    bridge = None
    if os.environ.get("API_BRIDGE", "1") == "1":
        bridge = asyncio.create_task(kafka_to_redis(app.state.redis))
        app.state.monitor = asyncio.create_task(monitor_loop(app.state.redis, s.kafka_bootstrap))
    log.info("API sẵn sàng")
    try:
        yield
    finally:
        for task in (bridge, getattr(app.state, "monitor", None)):
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        await app.state.hub.stop()
        if getattr(app.state, "producer", None) is not None:
            with contextlib.suppress(Exception):
                await app.state.producer.stop()
        await app.state.http.aclose()
        await app.state.redis.aclose()
        await app.state.pool.close()


app = FastAPI(title="RWAV API", version="0.12.0", lifespan=lifespan,
              description="Giám sát thời tiết & chất lượng không khí thời gian thực tại Việt Nam")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("API_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(","),
    allow_methods=["*"], allow_headers=["*"],
)


async def cached(key: str, ttl: int, producer):
    """Cache JSON trong Redis; Redis lỗi thì bỏ qua cache."""
    redis = app.state.redis
    try:
        hit = await redis.get(key)
        if hit:
            return json.loads(hit)
    except Exception:  # noqa: BLE001
        pass
    value = await producer()
    try:
        await redis.set(key, json.dumps(value, ensure_ascii=False), ex=ttl)
    except Exception:  # noqa: BLE001
        pass
    return value


# ------------------------------------------------------------------ REST
@app.get("/api/health", tags=["system"])
async def health():
    async with app.state.pool.acquire() as conn:
        db_ok = await conn.fetchval("SELECT 1") == 1
    try:
        redis_ok = bool(await app.state.redis.ping())
    except Exception:  # noqa: BLE001
        redis_ok = False
    return {"status": "ok" if db_ok and redis_ok else "degraded", "db": db_ok, "redis": redis_ok,
            "ws_clients": len(app.state.hub.clients), "time": now_iso()}


@app.get("/api/stations", tags=["stations"])
async def stations():
    async def load():
        async with app.state.pool.acquire() as conn:
            rows = await conn.fetch(q.SQL_STATIONS)
        return [dict(r) for r in rows]

    return await cached("api:stations", 300, load)


@app.get("/api/observations/latest", tags=["observations"])
async def latest(source: Source = "open_meteo", max_age_hours: int = Query(6, ge=1, le=72)):
    async def load():
        async with app.state.pool.acquire() as conn:
            rows = await conn.fetch(q.SQL_LATEST, source, max_age_hours)
        return {"source": source, "generated_at": now_iso(), "items": [q.latest_row_to_json(r) for r in rows]}

    return await cached(f"api:latest:{source}:{max_age_hours}", CACHE_TTL_S, load)


@app.get("/api/stations/{station_id}/timeseries", tags=["observations"])
async def timeseries(station_id: str,
                     metric: Metric = "temperature_2m",
                     source: Source = "open_meteo",
                     hours: int = Query(72, ge=1, le=24 * 400),
                     bucket: Literal["raw", "hour", "day"] = "hour"):
    try:
        sql, has_base = q.timeseries_sql(metric, bucket)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    async with app.state.pool.acquire() as conn:
        if not await conn.fetchval("SELECT 1 FROM stations WHERE station_id = $1", station_id):
            raise HTTPException(404, f"Không có trạm {station_id}")
        to = await conn.fetchval("SELECT rwav_now($1)", source) + timedelta(minutes=5)   # replay: đồng hồ phát lại
        frm = to - timedelta(hours=hours)
        rows = await conn.fetch(sql, station_id, metric, source, frm, to)
    return {"station_id": station_id, "metric": metric, "source": source, "bucket": bucket,
            "baseline": has_base, "points": [q.point_to_json(r) for r in rows]}


@app.get("/api/national/hourly", tags=["observations"])
async def national_hourly(source: Source = "open_meteo", hours: int = Query(48, ge=1, le=24 * 14)):
    """Diễn biến toàn quốc theo giờ (trung bình / min / max qua mọi điểm) cho Dashboard."""
    async def load():
        async with app.state.pool.acquire() as conn:
            rows = await conn.fetch(q.SQL_NATIONAL_HOURLY, source, hours)
        return {"source": source, "hours": hours, "points": [q.national_row_to_json(r) for r in rows]}

    return await cached(f"api:national:{source}:{hours}", 15 if source == "replay" else 120, load)


@app.get("/api/stations/{station_id}/forecast", tags=["forecast"])
async def station_forecast(station_id: str):
    """Dự báo 7 ngày (Open-Meteo) + AQI 5 ngày (CAMS -> VN_AQI) cho một điểm; cache 30 phút."""
    async with app.state.pool.acquire() as conn:
        st = await conn.fetchrow("SELECT station_id, name, lat, lon FROM stations WHERE station_id = $1", station_id)
    if st is None:
        raise HTTPException(404, f"Không có trạm {station_id}")

    async def load():
        data = await fc.fetch_forecast(app.state.http, float(st["lat"]), float(st["lon"]))
        return {"station_id": station_id, "name": st["name"], "generated_at": now_iso(), **data}

    try:
        return await cached(f"api:forecast:v2:{station_id}", 1800, load)
    except Exception as e:  # noqa: BLE001
        log.warning("Dự báo lỗi cho %s: %s", station_id, e)
        raise HTTPException(502, f"Không lấy được dự báo từ Open-Meteo: {e}") from e


AnomalyType = Literal["spike", "drift", "level_shift", "persistent", "stuck", "unknown"]


@app.get("/api/anomalies", tags=["anomalies"])
async def anomalies(source: Source = "open_meteo", hours: int = Query(24, ge=1, le=24 * 31),
                    station_id: str | None = None, metric: Metric | None = None,
                    anomaly_type: AnomalyType | None = None, limit: int = Query(500, ge=1, le=5000)):
    """Sự kiện bất thường (mới nhất trước), lọc theo trạm / biến / loại."""
    sql = q.anomalies_sql(station_id is not None, metric is not None, anomaly_type is not None)
    args = [source, hours, limit] + [x for x in (station_id, metric, anomaly_type) if x is not None]
    async with app.state.pool.acquire() as conn:
        rows = await conn.fetch(sql, *args)
    return {"source": source, "hours": hours, "items": [q.anomaly_row_to_json(r) for r in rows]}


@app.get("/api/anomalies/heatmap", tags=["anomalies"])
async def anomalies_heatmap(source: Source = "open_meteo", hours: int = Query(72, ge=1, le=24 * 31)):
    """Ma trận trạm × giờ: số sự kiện và |độ lệch| lớn nhất (cho Anomaly Explorer)."""
    async def load():
        async with app.state.pool.acquire() as conn:
            rows = await conn.fetch(q.SQL_ANOMALY_HEATMAP, source, hours)
        return {"source": source, "hours": hours,
                "cells": [{"station_id": r["station_id"], "t": q._iso(r["t"]), "n": r["n"],
                           "max_dev": round(float(r["max_dev"] or 0), 2),
                           "max_score": round(float(r["max_score"] or 0), 2)}
                          for r in rows]}

    return await cached(f"api:anomaly-heatmap:{source}:{hours}", 30, load)


@app.get("/api/anomalies/summary", tags=["anomalies"])
async def anomalies_summary(source: Source = "open_meteo", hours: int = Query(24, ge=1, le=24 * 31)):
    """Đếm bất thường theo biến × loại (thanh bên gọi mỗi phút ở mọi trang -> cache 20 giây)."""
    async def load():
        async with app.state.pool.acquire() as conn:
            rows = await conn.fetch(q.SQL_ANOMALY_SUMMARY, source, hours)
        return {"source": source, "hours": hours,
                "groups": [{"metric": r["metric"], "anomaly_type": r["anomaly_type"], "n": r["n"],
                            "stations": r["stations"],
                            "max_score": round(float(r["max_score"] or 0), 2)} for r in rows]}

    return await cached(f"api:anomaly-summary:{source}:{hours}", 20, load)


RULES_PATH = Path(os.environ.get("HAZARD_RULES")
                  or Path(__file__).resolve().parents[2] / "config" / "hazard_rules.yaml")


@app.get("/api/alerts/rules", tags=["alerts"])
async def alert_rules():
    """Ngưỡng hazard đang áp dụng (đọc từ config/hazard_rules.yaml, cùng file với alert-manager)."""
    import yaml

    cfg = yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))
    return {"cooldown_minutes": cfg.get("cooldown_minutes"), "hazards": cfg["hazards"]}


@app.get("/api/alerts", tags=["alerts"])
async def alerts(source: Source = "open_meteo", status: Literal["active", "resolved", "all"] = "all",
                 hours: int = Query(168, ge=1, le=24 * 90), region: str | None = None,
                 limit: int = Query(200, ge=1, le=2000)):
    """Cảnh báo: đang diễn ra (open/escalated) trước, rồi các cảnh báo đã kết thúc trong `hours` giờ."""
    args = [source, hours, limit] + ([region] if region else [])
    async with app.state.pool.acquire() as conn:
        rows = await conn.fetch(q.alerts_sql(status, region is not None), *args)
    return {"source": source, "items": [q.alert_row_to_json(r) for r in rows]}


@app.get("/api/alerts/{alert_id}", tags=["alerts"])
async def alert_detail(alert_id: uuid.UUID):
    """Chi tiết cảnh báo + lịch sử đổi trạng thái/mức (timeline vòng đời)."""
    async with app.state.pool.acquire() as conn:
        row = await conn.fetchrow(q.SQL_ALERT_ONE, alert_id)
        if row is None:
            raise HTTPException(404, "Không có cảnh báo này")
        hist = await conn.fetch(q.SQL_ALERT_HISTORY, alert_id)
        try:
            ins = await conn.fetchrow(q.SQL_INSIGHT_LATEST, alert_id)
        except Exception:  # noqa: BLE001 — DB cũ chưa có bảng/cột insights
            ins = None
    return {**q.alert_row_to_json(row), "history": [q.history_row_to_json(h) for h in hist],
            "insight": q.insight_row_to_json(ins) if ins else None}


@app.post("/api/alerts/{alert_id}/insight", tags=["alerts"], status_code=202)
async def regenerate_insight(alert_id: uuid.UUID):
    """Yêu cầu insight-worker sinh lại Insight Card (gửi lệnh vào topic control)."""
    async with app.state.pool.acquire() as conn:
        row = await conn.fetchrow("SELECT source FROM alerts WHERE alert_id = $1", alert_id)
    if row is None:
        raise HTTPException(404, "Không có cảnh báo này")
    await _control({"type": "insight.regenerate", "alert_id": str(alert_id), "source": row["source"]}, str(alert_id))
    return {"queued": True, "alert_id": str(alert_id)}


async def _control(msg: dict, key: str) -> None:
    """Gửi lệnh vào topic control (insight-worker đọc)."""
    from rwav_common.kafka import create_producer

    if getattr(app.state, "producer", None) is None:
        app.state.producer = await create_producer()
    await app.state.producer.send_and_wait("control", json.dumps({**msg, "ts": now_iso()}).encode(), key=key.encode())


@app.get("/api/insights/bulletin/latest", tags=["ai"])
async def bulletin_latest(source: Source = "open_meteo"):
    """Bản tin hằng ngày mới nhất của nguồn (null nếu chưa có)."""
    try:
        async with app.state.pool.acquire() as conn:
            row = await conn.fetchrow(q.SQL_BULLETIN_LATEST, source)
    except Exception:  # noqa: BLE001 — DB cũ chưa có cột
        row = None
    return {"source": source, "bulletin": q.insight_row_to_json(row) if row else None}


@app.post("/api/insights/bulletin", tags=["ai"], status_code=202)
async def bulletin_generate(source: Source = "open_meteo"):
    """Yêu cầu insight-worker tạo bản tin ngay (không đợi 6:00)."""
    await _control({"type": "bulletin.generate", "source": source}, f"bulletin:{source}")
    return {"queued": True, "source": source}


@app.get("/api/insights", tags=["alerts"])
async def insights(source: Source | None = None, alert_id: uuid.UUID | None = None,
                   limit: int = Query(20, ge=1, le=200)):
    """Insight Card mới nhất (lọc theo nguồn hoặc cảnh báo)."""
    try:
        async with app.state.pool.acquire() as conn:
            rows = await conn.fetch(q.SQL_INSIGHTS, source, alert_id, limit)
    except Exception:  # noqa: BLE001
        return {"items": []}
    return {"items": [q.insight_row_to_json(r, with_evidence=False) for r in rows]}


DETECTORS_PATH = Path(os.environ.get("ANOMALY_DETECTORS_PATH")
                      or Path(__file__).resolve().parents[2] / "config" / "detectors.yaml")


# ------------------------------------------------------------------ AI Analyst (tuần 11)
class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)
    source: Source = "open_meteo"


class ExplainRequest(BaseModel):
    anomaly_id: uuid.UUID
    source: Source | None = None


_AI_CALLS: deque = deque()
AI_MAX_PER_HOUR = int(os.environ.get("AI_CHAT_MAX_PER_HOUR") or 60)


def _ai_guard():
    from services.ai.llm import GeminiClient

    llm = GeminiClient.from_env()
    if llm is None:
        raise HTTPException(503, "Chưa cấu hình GEMINI_API_KEY cho API (thêm vào .env rồi docker compose up -d api)")
    now = time.monotonic()
    while _AI_CALLS and _AI_CALLS[0] < now - 3600:
        _AI_CALLS.popleft()
    if len(_AI_CALLS) >= AI_MAX_PER_HOUR:
        raise HTTPException(429, f"Đã dùng {AI_MAX_PER_HOUR} câu hỏi trong 1 giờ qua (AI_CHAT_MAX_PER_HOUR)")
    _AI_CALLS.append(now)
    return llm


def _registry(source: str):
    import yaml

    from rwav_common.stations import load_stations
    from services.ai.tools import ToolRegistry

    if not hasattr(app.state, "ai_stations"):
        app.state.ai_stations = load_stations()
        try:
            app.state.ai_rules = yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))
        except OSError:
            app.state.ai_rules = {}
    return ToolRegistry(app.state.pool, app.state.ai_stations, default_source=source, rules=app.state.ai_rules)


LLM_STATS = {"llm_calls": 0, "llm_tokens": 0, "chats": 0}


def _count_llm(ev: dict) -> None:
    if ev.get("type") == "done":
        LLM_STATS["chats"] += 1
        LLM_STATS["llm_calls"] += int(ev.get("requests") or 0)
        LLM_STATS["llm_tokens"] += int((ev.get("usage") or {}).get("total_tokens") or 0)


def _sse(events):
    async def gen():
        try:
            async for ev in events:
                yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
        except Exception as e:  # noqa: BLE001 — lỗi giữa chừng vẫn báo cho giao diện
            log.exception("Lỗi AI chat")
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/ai/status", tags=["ai"])
async def ai_status():
    """AI có bật không (có GEMINI_API_KEY) và model đang dùng."""
    from services.ai.llm import GeminiClient

    llm = GeminiClient.from_env()
    return {"enabled": llm is not None, "model": llm.model if llm else None, "max_per_hour": AI_MAX_PER_HOUR}


@app.post("/api/ai/chat", tags=["ai"])
async def ai_chat(req: ChatRequest):
    """Hỏi đáp với AI Analyst. Trả về luồng SSE: tool_call, tool_result, text, verify, done, error."""
    from services.ai.chat import chat_events

    llm = _ai_guard()
    reg = _registry(req.source)
    async def events():
        async for ev in chat_events(llm, reg, [t.model_dump() for t in req.history], req.question):
            _count_llm(ev)
            yield ev

    return _sse(events())


@app.post("/api/ai/explain", tags=["ai"])
async def ai_explain(req: ExplainRequest):
    """Nút "Vì sao bất thường?": AI giải thích một sự kiện bất thường (luồng SSE như /api/ai/chat)."""
    from services.ai.chat import chat_events, explain_question

    async with app.state.pool.acquire() as conn:
        an = await conn.fetchrow("SELECT * FROM anomaly_events WHERE anomaly_id = $1", req.anomaly_id)
    if an is None:
        raise HTTPException(404, "Không có sự kiện bất thường này")
    llm = _ai_guard()
    reg = _registry(req.source or an["source"])
    question = explain_question(dict(an), reg.station_label(an["station_id"]))

    async def events():
        yield {"type": "question", "text": question}
        async for ev in chat_events(llm, reg, [], question):
            _count_llm(ev)
            yield ev

    return _sse(events())


@app.get("/api/eval/detectors", tags=["anomalies"])
async def detector_evaluation():
    """Bảng so sánh detector: lượt đánh giá offline mới nhất (validation + test) và lượt online mới nhất."""
    import asyncpg
    import yaml

    out: dict = {"offline": None, "online": None, "config": None}
    with contextlib.suppress(OSError, yaml.YAMLError):
        cfg = yaml.safe_load(DETECTORS_PATH.read_text(encoding="utf-8")) or {}
        out["config"] = {"mode": cfg.get("mode"), "ensemble": cfg.get("ensemble")}
    try:
        async with app.state.pool.acquire() as conn:
            rows = await conn.fetch(q.SQL_EVAL_OFFLINE)
            online = await conn.fetchrow(q.SQL_EVAL_ONLINE)
    except asyncpg.exceptions.UndefinedTableError:
        return out
    if rows:
        meta = next((json.loads(r["meta"]) for r in rows if r["split"] == "test" and r["meta"]), {})
        out["offline"] = {"run_id": rows[0]["run_id"], "created_at": rows[0]["created_at"].isoformat(),
                          "meta": meta, "validation": [], "test": []}
        for r in rows:
            out["offline"][r["split"]].append({"detector": r["detector"], "label": r["label"],
                                               "metrics": json.loads(r["metrics"])})
    if online:
        out["online"] = {"run_id": online["run_id"], "created_at": online["created_at"].isoformat(),
                         "label": online["label"], "metrics": json.loads(online["metrics"]),
                         "meta": json.loads(online["meta"] or "{}")}
    return out


@app.get("/api/system/summary", tags=["system"])
async def summary():
    async def load():
        async with app.state.pool.acquire() as conn:
            rows = await conn.fetch(q.SQL_SUMMARY)
        return [{**dict(r), "latest": q._iso(r["latest"])} for r in rows]

    return {"generated_at": now_iso(), "ws_clients": len(app.state.hub.clients),
            "sources": await cached("api:summary", 10, load)}


SQL_HEALTH_DB = """
SELECT
  (SELECT coalesce(json_object_agg(source, n), '{}') FROM
     (SELECT source, count(*) AS n FROM alerts WHERE status <> 'resolved' GROUP BY 1) a) AS alerts_open,
  (SELECT coalesce(json_object_agg(source, n), '{}') FROM
     (SELECT source, count(*) AS n FROM anomaly_events
      WHERE event_time > now() - interval '1 hour' AND source <> 'replay' GROUP BY 1) b) AS anomalies_1h,
  (SELECT coalesce(json_object_agg(mode, n), '{}') FROM
     (SELECT coalesce(mode, 'llm') AS mode, count(*) AS n FROM insights
      WHERE created_at > now() - interval '24 hours' GROUP BY 1) c) AS insights_24h
"""


async def _health_db() -> dict:
    async def load():
        async with app.state.pool.acquire() as conn:
            r = await conn.fetchrow(SQL_HEALTH_DB)
        return {k: json.loads(r[k]) if isinstance(r[k], str) else (r[k] or {}) for k in r.keys()}

    try:
        return await cached("api:health-db", 10, load)
    except Exception as e:  # noqa: BLE001
        log.debug("Không đọc được số liệu DB cho giám sát: %s", e)
        return {}


async def _monitor_snapshot() -> dict:
    try:
        raw = await app.state.redis.get(mon.REDIS_KEY)
    except Exception:  # noqa: BLE001
        raw = None
    return json.loads(raw) if raw else {"available": False}


@app.get("/api/system/pipeline", tags=["system"])
async def system_pipeline():
    """Thông lượng theo topic, consumer lag, trạng thái consumer group, độ trễ ingest -> API, số liệu AI."""
    snap = await _monitor_snapshot()
    return {**snap, "db": await _health_db(), "ai": dict(LLM_STATS), "ws_clients": len(app.state.hub.clients)}


@app.get("/metrics", include_in_schema=False)
@app.get("/api/system/metrics", tags=["system"])
async def metrics():
    """Prometheus scrape (docker compose --profile monitoring up -d)."""
    from fastapi.responses import PlainTextResponse

    text = mon.prometheus_text(await _monitor_snapshot(), await _health_db(),
                               {**LLM_STATS, "ws_clients": len(app.state.hub.clients)})
    return PlainTextResponse(text, media_type="text/plain; version=0.0.4")


# ------------------------------------------------------------------ Phát lại & giả lập (tuần 12)
REPLAY_EVENTS = Path(os.environ.get("REPLAY_EVENTS") or Path(__file__).resolve().parents[2] / "config"
                     / "replay_events.yaml")


class ReplayStart(BaseModel):
    event: str
    speed: float = Field(360, ge=1, le=7200)


class ReplayControl(BaseModel):
    action: Literal["pause", "resume", "stop", "speed"]
    speed: float | None = Field(None, ge=1, le=7200)


class SimInject(BaseModel):
    station_id: str
    metric: Literal["temperature_2m", "relative_humidity_2m", "surface_pressure", "wind_gusts_10m", "pm2_5"]
    anomaly_type: Literal["spike", "level_shift", "drift", "stuck", "persistent"]
    magnitude: float | None = Field(None, ge=-10, le=10, description="bội số σ khí hậu nền")
    minutes: float | None = Field(None, ge=0, le=720)


@app.get("/api/replay", tags=["replay"])
async def replay_status():
    """Danh sách sự kiện (kèm số điểm đã có dữ liệu) và trạng thái replayer."""
    redis = app.state.redis
    events, state, alive = None, None, False
    try:
        raw_e, raw_s, alive = await redis.get("rwav:replay:events"), await redis.get("rwav:replay:state"), \
            bool(await redis.exists("rwav:replay:alive"))
        events = json.loads(raw_e) if raw_e else None
        state = json.loads(raw_s) if raw_s else None
    except Exception:  # noqa: BLE001
        pass
    if events is None:          # replayer chưa chạy: đọc cấu hình, chưa biết số điểm có dữ liệu
        try:
            from services.replayer.events import load_events

            events = [{**e.to_json(), "stations_available": None, "stations_total": None, "focus_available": e.focus}
                      for e in load_events(REPLAY_EVENTS).values()]
        except Exception:  # noqa: BLE001
            events = []
    async with app.state.pool.acquire() as conn:
        clock = await conn.fetchval("SELECT clock FROM source_clock WHERE source = 'replay'")
    return {"online": alive, "events": events, "state": state or {"status": "idle"}, "clock": q._iso(clock)}


@app.post("/api/replay/start", tags=["replay"], status_code=202)
async def replay_start(req: ReplayStart):
    """Phát lại một sự kiện (xoá dữ liệu replay cũ). Replayer nhận lệnh qua topic control."""
    await _control({"type": "replay.start", "event": req.event, "speed": req.speed}, "replay")
    return {"queued": True}


@app.post("/api/replay/control", tags=["replay"], status_code=202)
async def replay_control(req: ReplayControl):
    msg: dict = {"type": f"replay.{req.action}"}
    if req.action == "speed":
        if req.speed is None:
            raise HTTPException(400, "Thiếu speed")
        msg["speed"] = req.speed
    await _control(msg, "replay")
    return {"queued": True}


@app.post("/api/simulator/inject", tags=["replay"], status_code=202)
async def simulator_inject(req: SimInject):
    """Bơm một bất thường có nhãn vào dữ liệu giả lập (simulator phải đang chạy)."""
    await _control({"type": "sim.inject", **req.model_dump()}, req.station_id)
    return {"queued": True}


# ------------------------------------------------------------------ WebSocket
@app.websocket("/ws/live")
async def ws_live(ws: WebSocket, source: str = "open_meteo"):
    await ws.accept()
    hub: LiveHub = app.state.hub
    hub.add(ws, source)
    await ws.send_text(json.dumps({"type": "system", "ts": now_iso(),
                                   "data": {"status": "connected", "source": source}}))
    try:
        while True:  # giữ kết nối; client có thể gửi {"source": "..."} để đổi bộ lọc
            text = await ws.receive_text()
            with contextlib.suppress(ValueError, TypeError):
                msg = json.loads(text)
                if isinstance(msg, dict) and msg.get("source"):
                    hub.add(ws, str(msg["source"]))
    except WebSocketDisconnect:
        pass
    finally:
        hub.remove(ws)
