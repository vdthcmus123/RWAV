"""replayer: phát lại sự kiện thời tiết lịch sử vào pipeline như dữ liệu live (tuần 12, mục 5.2 RWAV.md).

- Nhận lệnh qua topic `control` (API gửi): replay.start {event, speed}, replay.pause, replay.resume,
  replay.stop, replay.speed {speed}.
- Đọc ERA5 + CAMS theo giờ (data/history), gửi Observation source = "replay" vào raw.weather / raw.aqi với
  ĐÚNG thời gian lịch sử -> qc-processor -> anomaly-processor -> alert-manager -> insight-worker chạy như thật,
  so với khí hậu nền đúng tháng của sự kiện.
- "Bây giờ" của nguồn replay = giờ vừa phát (bảng source_clock, hàm rwav_now) -> mọi truy vấn "24 giờ qua" của
  API, AI và alert-manager tính theo thời điểm đang phát. Dừng thì đồng hồ đứng yên: dữ liệu vẫn xem lại được.
- Bắt đầu sự kiện mới: xoá dữ liệu replay cũ (observations, anomaly_events, alerts, insights) và gửi
  control {"type": "source.reset", "source": "replay"} để các service quên trạng thái cũ.
- Trạng thái ghi vào Redis `rwav:replay:state` và phát lên kênh WebSocket ({"type": "replay"}).

  python -m services.replayer                         # chờ lệnh
  python -m services.replayer --event yagi --speed 720  # phát ngay một sự kiện (không cần API)
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rwav_common.clock import ensure_clock
from rwav_common.kafka import create_consumer, create_producer, send_model
from rwav_common.logging import setup_logging
from rwav_common.schemas import Observation
from rwav_common.settings import get_settings
from rwav_common.stations import load_stations
from rwav_common.topics import Topic
from services.replayer.events import ReplayEvent, available_stations, load_events, load_frames

log = logging.getLogger("replayer")

REPO = Path(__file__).resolve().parents[2]
EVENTS_PATH = Path(os.environ.get("REPLAY_EVENTS") or REPO / "config" / "replay_events.yaml")
DATA_DIR = Path(os.environ.get("RWAV_DATA_DIR") or REPO / "data") / "history"
GROUP = os.environ.get("REPLAY_GROUP", "replayer")
WARMUP_S_PER_HOUR = float(os.environ.get("REPLAY_WARMUP_S_PER_HOUR") or 0.25)
REFRESH_S = float(os.environ.get("REPLAY_REFRESH_S") or 20)
SPEEDS = (60, 180, 360, 720, 1800, 3600)
STATE_KEY = "rwav:replay:state"
EVENTS_KEY = "rwav:replay:events"
ALIVE_KEY = "rwav:replay:alive"
CHANNEL = "rwav:live"
SOURCE = "replay"

CLEAR_SQL = [
    "DELETE FROM alert_history WHERE alert_id IN (SELECT alert_id FROM alerts WHERE source = 'replay')",
    "DELETE FROM insights WHERE source = 'replay'",
    "DELETE FROM alerts WHERE source = 'replay'",
    "DELETE FROM anomaly_events WHERE source = 'replay'",
    "DELETE FROM observations WHERE source = 'replay'",
    "DELETE FROM source_clock WHERE source = 'replay'",
]


def clamp_speed(x: float) -> float:
    return float(min(max(float(x or 360), 1), 7200))


def iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


class Replayer:
    def __init__(self) -> None:
        self.stations = {s.station_id: s for s in load_stations()}
        self.events = load_events(EVENTS_PATH)
        self.producer = None
        self.redis = None
        self.pool = None
        self.task: asyncio.Task | None = None
        self.paused = asyncio.Event()
        self.paused.set()                       # set = đang chạy (không tạm dừng)
        self.speed = 360.0
        self.state: dict = {"status": "idle"}

    # ------------------------------------------------------------------ hạ tầng
    async def connect(self) -> None:
        import asyncpg
        from redis.asyncio import Redis

        s = get_settings()
        for attempt in range(1, 31):
            try:
                self.pool = await asyncpg.create_pool(s.database_url, min_size=1, max_size=2)
                break
            except Exception as e:  # noqa: BLE001
                log.warning("Chưa kết nối được DB (lần %d): %s", attempt, e)
                await asyncio.sleep(2)
        async with self.pool.acquire() as conn:
            await ensure_clock(conn)
        self.redis = Redis.from_url(s.redis_url)
        self.producer = await create_producer()
        await self.publish_events()
        await self.set_state({"status": "idle"})

    def catalog(self) -> list[dict]:
        ids = list(self.stations)
        out = []
        for ev in self.events.values():
            avail = available_stations(ev, DATA_DIR, ids)
            out.append({**ev.to_json(), "stations_available": len(avail), "stations_total": len(ids),
                        "focus_available": [s for s in ev.focus if s in avail]})
        return out

    async def publish_events(self) -> None:
        try:
            await self.redis.set(EVENTS_KEY, json.dumps(self.catalog(), ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            log.warning("Không ghi được danh sách sự kiện vào Redis: %s", e)

    async def set_state(self, patch: dict, replace: bool = False) -> None:
        self.state = dict(patch) if replace else {**self.state, **patch}
        self.state["speed"] = self.speed
        self.state["updated_at"] = datetime.now(UTC).isoformat()
        raw = json.dumps(self.state, ensure_ascii=False)
        with contextlib.suppress(Exception):
            await self.redis.set(STATE_KEY, raw)
            await self.redis.publish(CHANNEL, json.dumps({"type": "replay", "ts": self.state["updated_at"],
                                                          "data": self.state}, ensure_ascii=False))

    # ------------------------------------------------------------------ lệnh
    async def handle(self, msg: dict) -> None:
        typ = msg.get("type", "")
        if typ == "replay.start":
            ev = self.events.get(str(msg.get("event")))
            if ev is None:
                await self.set_state({"status": "error", "message": f"Không có sự kiện {msg.get('event')}"})
                return
            await self.stop_task()
            self.speed = clamp_speed(msg.get("speed") or ev.speed)
            self.paused.set()
            self.task = asyncio.create_task(self.play(ev))
        elif typ == "replay.pause" and self.task and not self.task.done():
            self.paused.clear()
            await self.set_state({"status": "paused"})
        elif typ == "replay.resume" and self.task and not self.task.done():
            self.paused.set()
            await self.set_state({"status": "playing"})
        elif typ == "replay.speed":
            self.speed = clamp_speed(msg.get("speed"))
            await self.set_state({})
        elif typ == "replay.stop":
            running = self.task is not None and not self.task.done()
            await self.stop_task()
            await self.close_alerts()
            if running:
                await self.set_state({"status": "stopped", "message": "Đã dừng — dữ liệu đã phát vẫn xem lại được"})
        elif typ == "replay.refresh_catalog":
            self.events = load_events(EVENTS_PATH)
            await self.publish_events()

    async def stop_task(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self.task
        self.task = None
        self.paused.set()

    async def close_alerts(self) -> int:
        """Sự kiện phát lại đã hết (xong hoặc bị dừng) -> kết thúc mọi cảnh báo replay còn mở, tại giờ cuối đã phát.
        Không xoá: trang Replay vẫn xem lại được toàn bộ vòng đời; chỉ là không còn tính "đang mở"."""
        try:
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    rows = await conn.fetch(
                        "UPDATE alerts SET status = 'resolved', "
                        "resolved_at = COALESCE((SELECT clock FROM source_clock WHERE source = $1), now()), "
                        "updated_at = COALESCE((SELECT clock FROM source_clock WHERE source = $1), now()) "
                        "WHERE source = $1 AND status <> 'resolved' RETURNING alert_id, updated_at", SOURCE)
                    for r in rows:
                        await conn.execute(
                            "INSERT INTO alert_history (alert_id, changed_at, old_status, new_status) "
                            "VALUES ($1, $2, 'open', 'resolved')", r["alert_id"], r["updated_at"])
            if rows:
                log.info("Kết thúc %d cảnh báo replay còn mở", len(rows))
            return len(rows)
        except Exception as e:  # noqa: BLE001
            log.warning("Không kết thúc được cảnh báo replay: %s", e)
            return 0

    # ------------------------------------------------------------------ phát
    async def clear(self) -> None:
        async with self.pool.acquire() as conn:
            rng = await conn.fetchrow("SELECT min(event_time) AS a, max(event_time) AS b FROM observations "
                                      "WHERE source = 'replay'")
            for sql in CLEAR_SQL:
                try:
                    await conn.execute(sql)
                except Exception as e:  # noqa: BLE001
                    log.warning("Dọn dữ liệu replay cũ lỗi (%s): %s", sql.split(" WHERE")[0], e)
            if rng and rng["a"]:
                await self.refresh(conn, rng["a"], rng["b"] + timedelta(hours=1))
        await self.producer.send_and_wait(
            str(Topic.CONTROL), json.dumps({"type": "source.reset", "source": SOURCE,
                                           "ts": datetime.now(UTC).isoformat()}).encode(), key=b"replay")

    async def refresh(self, conn, a: datetime, b: datetime) -> None:
        """Dữ liệu lịch sử nằm ngoài cửa sổ tự làm mới của continuous aggregate -> làm mới thủ công."""
        for view, pad in (("obs_hourly", timedelta(hours=1)), ("obs_daily", timedelta(days=1))):
            try:
                await conn.execute(f"CALL refresh_continuous_aggregate('{view}', "
                                   f"'{(a - pad).isoformat()}'::timestamptz, '{(b + pad).isoformat()}'::timestamptz)")
            except Exception as e:  # noqa: BLE001
                log.debug("Làm mới %s lỗi: %s", view, e)

    async def set_clock(self, conn, t: datetime, ev: ReplayEvent) -> None:
        await conn.execute(
            "INSERT INTO source_clock (source, clock, updated_at, meta) VALUES ($1, $2, now(), $3::jsonb) "
            "ON CONFLICT (source) DO UPDATE SET clock = EXCLUDED.clock, updated_at = now(), meta = EXCLUDED.meta",
            SOURCE, t, json.dumps({"event": ev.id, "name": ev.name}, ensure_ascii=False))

    def observations(self, t: datetime, frame: dict[str, tuple], ev: ReplayEvent):
        for sid, (w, a) in frame.items():
            st = self.stations[sid]
            trace = f"replay-{ev.id}-{sid}-{t:%Y%m%d%H}"
            if any(v is not None for v in w.values()):
                yield Topic.RAW_WEATHER, Observation(station_id=sid, source=SOURCE, event_time=t, lat=st.lat,
                                                     lon=st.lon, metrics=w, trace_id=trace)
            if any(v is not None for v in a.values()):
                yield Topic.RAW_AQI, Observation(station_id=sid, source=SOURCE, event_time=t, lat=st.lat,
                                                 lon=st.lon, metrics=a, trace_id=trace)

    async def play(self, ev: ReplayEvent) -> None:
        stations = available_stations(ev, DATA_DIR, list(self.stations))
        base = {"event": ev.id, "name": ev.name, "period": ev.period, "start": iso(ev.start), "end": iso(ev.end),
                "hours_total": ev.hours, "warmup_hours": ev.warmup_hours, "stations": len(stations),
                "focus": [s for s in ev.focus if s in stations], "metric": ev.metric,
                "started_at": datetime.now(UTC).isoformat(), "sent": 0, "hours_done": 0, "clock": None,
                "progress": 0.0, "message": ""}
        if not stations:
            await self.set_state({**base, "status": "error",
                                  "message": "Chưa có dữ liệu ERA5 cho sự kiện này (chạy scripts/backfill_history.py)"},
                                 replace=True)
            return
        try:
            await self.set_state({**base, "status": "loading", "message": "Đang dọn dữ liệu cũ và đọc dữ liệu"},
                                 replace=True)
            await self.clear()
            frames = await asyncio.to_thread(load_frames, ev, DATA_DIR, stations)
            await asyncio.sleep(3)            # chờ các service nhận lệnh source.reset trước khi có dữ liệu mới
            sent = 0
            last_refresh = time.monotonic()
            next_t = time.monotonic()
            log.info("Phát lại %s: %d điểm, %d giờ (+%d giờ khởi động), ×%.0f", ev.name, len(stations), ev.hours,
                     ev.warmup_hours, self.speed)
            for t, frame in frames:
                warm = t < ev.start
                await self.paused.wait()
                for topic, obs in self.observations(t, frame, ev):
                    await send_model(self.producer, topic, obs, key=obs.station_id)
                    sent += 1
                await self.producer.flush()
                async with self.pool.acquire() as conn:
                    await self.set_clock(conn, t, ev)
                    if time.monotonic() - last_refresh >= REFRESH_S:
                        await self.refresh(conn, ev.first_hour, t)
                        last_refresh = time.monotonic()
                done = 0 if warm else int((t - ev.start).total_seconds() // 3600) + 1
                await self.set_state({"status": "warmup" if warm else "playing", "clock": iso(t), "sent": sent,
                                      "hours_done": done, "progress": round(done / max(ev.hours, 1), 4),
                                      "message": "Khởi động detector (phát nhanh)" if warm else ""})
                step = WARMUP_S_PER_HOUR if warm else 3600 / self.speed
                next_t = max(next_t + step, time.monotonic() - step)   # tạm dừng/chậm không dồn bước
                await asyncio.sleep(max(0.0, next_t - time.monotonic()))
            await asyncio.sleep(3)
            async with self.pool.acquire() as conn:
                await self.refresh(conn, ev.first_hour, ev.end)
            await self.close_alerts()
            await self.set_state({"status": "finished", "progress": 1.0,
                                  "message": "Đã phát xong — đồng hồ dừng ở cuối sự kiện, dữ liệu vẫn xem được"})
            log.info("Phát xong %s: %d bản ghi", ev.name, sent)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("Phát lại lỗi: %s", e)
            await self.set_state({"status": "error", "message": str(e)})

    # ------------------------------------------------------------------ vòng chính
    async def run(self, event: str | None = None, speed: float | None = None) -> None:
        await self.connect()
        log.info("replayer sẵn sàng: %d sự kiện (%s), dữ liệu %s", len(self.events), ", ".join(self.events),
                 DATA_DIR)
        if event:
            await self.handle({"type": "replay.start", "event": event, "speed": speed})
        else:
            await self.close_alerts()       # lần phát trước bị ngắt giữa chừng (tắt máy) -> không để cảnh báo treo
        consumer = await create_consumer([Topic.CONTROL], group_id=GROUP, auto_offset_reset="latest")
        try:
            while True:
                with contextlib.suppress(Exception):
                    await self.redis.set(ALIVE_KEY, "1", ex=30)      # API biết replayer đang chạy
                batch = await consumer.getmany(timeout_ms=1000, max_records=50)
                for records in batch.values():
                    for rec in records:
                        with contextlib.suppress(ValueError, TypeError):
                            msg = json.loads(rec.value)
                            if isinstance(msg, dict) and str(msg.get("type", "")).startswith("replay."):
                                log.info("Lệnh %s", msg)
                                await self.handle(msg)
                if batch:
                    await consumer.commit()
        finally:
            await self.stop_task()
            await consumer.stop()
            await self.producer.stop()
            await self.redis.aclose()
            await self.pool.close()


def run() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--event", help="phát ngay sự kiện này")
    p.add_argument("--speed", type=float)
    a = p.parse_args()
    setup_logging("replayer")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(Replayer().run(a.event, a.speed))
    except KeyboardInterrupt:
        log.info("Dừng replayer.")
