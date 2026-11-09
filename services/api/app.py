"""RWAV API (FastAPI): REST + WebSocket.

  GET  /api/health
  GET  /api/stations
  GET  /api/observations/latest?source=open_meteo&max_age_hours=6
  GET  /api/stations/{station_id}/timeseries?metric=temperature_2m&source=open_meteo&hours=72&bucket=hour
  GET  /api/system/summary
  WS   /ws/live?source=open_meteo|simulator|all

Tài liệu tương tác: http://localhost:8000/docs
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from rwav_common.logging import setup_logging
from rwav_common.settings import get_settings
from services.api import queries as q
from services.api.live import LiveHub, kafka_to_redis, now_iso

log = logging.getLogger("api")
Source = Literal["open_meteo", "simulator", "replay", "aqicn", "openaq"]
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
    app.state.redis = Redis.from_url(s.redis_url, decode_responses=False)
    app.state.hub = LiveHub(app.state.redis)
    await app.state.hub.start()
    bridge = None
    if os.environ.get("API_BRIDGE", "1") == "1":
        bridge = asyncio.create_task(kafka_to_redis(app.state.redis))
    log.info("API sẵn sàng")
    try:
        yield
    finally:
        if bridge:
            bridge.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await bridge
        await app.state.hub.stop()
        await app.state.redis.aclose()
        await app.state.pool.close()


app = FastAPI(title="RWAV API", version="0.6.0", lifespan=lifespan,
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
    to = datetime.now(UTC) + timedelta(minutes=5)
    frm = to - timedelta(hours=hours)
    async with app.state.pool.acquire() as conn:
        if not await conn.fetchval("SELECT 1 FROM stations WHERE station_id = $1", station_id):
            raise HTTPException(404, f"Không có trạm {station_id}")
        rows = await conn.fetch(sql, station_id, metric, source, frm, to)
    return {"station_id": station_id, "metric": metric, "source": source, "bucket": bucket,
            "baseline": has_base, "points": [q.point_to_json(r) for r in rows]}


@app.get("/api/system/summary", tags=["system"])
async def summary():
    async with app.state.pool.acquire() as conn:
        rows = await conn.fetch(q.SQL_SUMMARY)
    return {"generated_at": now_iso(), "ws_clients": len(app.state.hub.clients),
            "sources": [{**dict(r), "latest": q._iso(r["latest"])} for r in rows]}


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
