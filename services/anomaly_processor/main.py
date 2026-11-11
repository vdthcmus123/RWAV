"""anomaly-processor: clean.observations -> anomalies (D1–D4, D6, D7, D8 + ensemble; xem detectors.py, ml.py).

- Cấu hình ở config/detectors.yaml (mode rules/ensemble, ngưỡng, trọng số); ANOMALY_* trong env ghi đè.
- D7 cần file mô hình data/models/iforest.npz (python scripts/evaluate_detectors.py tạo ra); nạp lại khi file
  đổi. Chưa có file mà mode = ensemble -> tạm dùng mode rules (trọng số ensemble chọn khi có D7).
- Đặc trưng "lệch so với trạm lân cận" dùng 5 trạm gần nhất trong 300 km (config/stations.csv).

- Nạp bảng `climatology` từ TimescaleDB khi khởi động và làm mới mỗi ANOMALY_CLIM_REFRESH_S giây
  (mặc định 1 giờ) — chạy lại build_climatology.py là processor tự dùng số mới, không cần khởi động lại.
- Chưa có climatology thì chỉ D1 (ngưỡng cố định) hoạt động; log cảnh báo rõ ràng.
- Bắt đầu từ offset mới nhất khi chưa có offset (ANOMALY_OFFSET_RESET=latest).
- Commit offset sau khi đã gửi xong mọi sự kiện của lô (at-least-once). anomaly_id là UUID xác định
  từ (nguồn, trạm, biến, thời điểm, loại) nên gửi lặp không sinh trùng trong DB.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

from pydantic import ValidationError

from rwav_common.clock import reset_request
from rwav_common.kafka import create_consumer, create_producer, send_model, trace_id_of
from rwav_common.logging import setup_logging
from rwav_common.schemas import Observation
from rwav_common.settings import get_settings
from rwav_common.stations import load_stations
from rwav_common.topics import Topic
from services.anomaly_processor.detectors import AnomalyEngine, Climatology, Config
from services.anomaly_processor.ml import IForestScorer, nearest_neighbors
from services.anomaly_processor.settings import load_config

log = logging.getLogger("anomaly-processor")
BATCH = int(os.environ.get("ANOMALY_BATCH") or 2000)        # số bản ghi tối đa mỗi lô

GROUP = os.environ.get("ANOMALY_GROUP", "anomaly-processor")
OFFSET_RESET = os.environ.get("ANOMALY_OFFSET_RESET", "latest")
CLIM_REFRESH_S = int(os.environ.get("ANOMALY_CLIM_REFRESH_S") or 3600)


class ModelWatcher:
    """Nạp (lại) mô hình D7 khi file xuất hiện, thay đổi hoặc bị xoá."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.mtime: float | None = -1.0      # -1: chưa kiểm tra lần nào

    def poll(self) -> IForestScorer | None | bool:
        """Mô hình mới; None nếu (không còn) file; False nếu không có gì thay đổi."""
        m = self.path.stat().st_mtime if self.path is not None and self.path.exists() else None
        if m == self.mtime:
            return False
        self.mtime = m
        return None if m is None else IForestScorer.load(self.path)


def apply_model(engine: AnomalyEngine, base: Config, model: IForestScorer | None) -> None:
    engine.iforest = model
    if base.mode == "ensemble" and model is None:
        engine.cfg = replace(base, mode="rules")
    else:
        engine.cfg = base


async def load_climatology() -> Climatology:
    import asyncpg

    conn = await asyncpg.connect(get_settings().database_url, timeout=15)
    try:
        rows = await conn.fetch("SELECT station_id, metric, month, hour, mean, std, p01, p50, p99, n_samples "
                                "FROM climatology")
    finally:
        await conn.close()
    return Climatology.from_rows(rows)


async def refresh_loop(engine: AnomalyEngine, base: Config, watcher: ModelWatcher) -> None:
    while True:
        await asyncio.sleep(min(CLIM_REFRESH_S, 300))
        try:
            got = watcher.poll()
            if got is not False:
                apply_model(engine, base, got)
                log.info("Mô hình D7 %s -> chế độ %s", "đã nạp lại" if got else "không còn", engine.cfg.mode)
        except Exception as e:  # noqa: BLE001
            log.warning("Không nạp được mô hình D7: %s", e)
        if time.monotonic() - engine_clim_at.get("t", 0) < CLIM_REFRESH_S:
            continue
        try:
            engine.clim = await load_climatology()
            engine_clim_at["t"] = time.monotonic()
            log.info("Làm mới climatology: %d ô", len(engine.clim))
        except Exception as e:  # noqa: BLE001
            log.warning("Không làm mới được climatology: %s", e)


engine_clim_at: dict[str, float] = {}


async def main_async() -> None:
    clim = Climatology()
    for attempt in range(1, 31):
        try:
            clim = await load_climatology()
            break
        except Exception as e:  # noqa: BLE001
            log.warning("Chưa đọc được climatology (lần %d): %s", attempt, e)
            await asyncio.sleep(2)
    if len(clim) == 0:
        log.warning("Bảng climatology TRỐNG -> chỉ D1 (ngưỡng cố định) hoạt động. "
                    "Chạy: python scripts/build_climatology.py (hoặc --min-years 1 khi chưa tải đủ ERA5)")
    else:
        log.info("Đã nạp climatology: %d ô (trạm × biến × tháng × giờ)", len(clim))

    engine_clim_at["t"] = time.monotonic()
    base, model_path = load_config()
    stations = load_stations()
    neighbors = nearest_neighbors({s.station_id: (s.lat, s.lon) for s in stations})
    engine = AnomalyEngine(clim, base, neighbors=neighbors)
    watcher = ModelWatcher(model_path)
    try:
        got = watcher.poll()
    except Exception as e:  # noqa: BLE001
        log.warning("Không nạp được mô hình D7 %s: %s", model_path, e)
        got = None
    apply_model(engine, base, got or None)
    if got:
        log.info("D7 Isolation Forest: đã nạp %s (%d biến)", model_path, len(got.models))
    elif base.mode == "ensemble":
        log.warning("Chưa có mô hình D7 (%s) -> tạm dùng mode rules. Tạo bằng: "
                    "python scripts/evaluate_detectors.py", model_path)
    refresher = asyncio.create_task(refresh_loop(engine, base, watcher))
    consumer = await create_consumer([Topic.CLEAN_OBSERVATIONS, Topic.CONTROL], group_id=GROUP,
                                     auto_offset_reset=OFFSET_RESET, max_poll_records=BATCH)
    # tuần 13 (load test): lô lớn hơn -> mỗi lần flush + commit (chờ Kafka xác nhận) gánh nhiều bản ghi hơn
    producer = await create_producer(linger_ms=10, max_batch_size=256 * 1024)
    counts: Counter = Counter()
    kinds: Counter = Counter()
    t0 = time.monotonic()
    c = engine.cfg
    log.info("anomaly-processor đọc clean.observations (group %s, reset=%s): mode %s, |z|>%s, D8 %d giờ, "
             "D4 limit %.2f/h %.1f, D6 %d cây × cửa sổ %d, ensemble %s phiếu ≥ %s", GROUP, OFFSET_RESET, c.mode,
             c.z_threshold, c.persist_hours, c.d4.ewma_limit, c.d4.cusum_h, c.hst.n_trees, c.hst.window,
             c.ensemble.weights, c.ensemble.vote)
    try:
        while True:
            batch = await consumer.getmany(timeout_ms=500, max_records=BATCH)
            for records in batch.values():
                for rec in records:
                    if rec.topic == Topic.CONTROL:      # replayer bắt đầu lại -> quên trạng thái detector của nguồn
                        src = reset_request(rec.value)
                        if src:
                            log.info("Xoá trạng thái detector nguồn %s (%d mục)", src, engine.reset_source(src))
                        continue
                    counts["in"] += 1
                    try:
                        obs = Observation.model_validate_json(rec.value)
                    except (ValidationError, ValueError):
                        counts["invalid"] += 1  # đã qua QC nên hiếm; bỏ qua (db-sink sẽ đưa vào DLQ)
                        continue
                    for ev in engine.process(obs):
                        await send_model(producer, Topic.ANOMALIES, ev, key=ev.station_id, trace_id=trace_id_of(rec))
                        counts["anomalies"] += 1
                        kinds[f"{ev.metric}:{ev.anomaly_type}"] += 1
                        log.info("Bất thường %s %s %s=%.1f (kỳ vọng %.1f, z=%.2f) [%s] %s", ev.source, ev.station_id,
                                 ev.metric, ev.value, ev.expected, ev.deviation, ev.anomaly_type, ev.detectors)
            if batch:
                await producer.flush()
                await consumer.commit()
            if time.monotonic() - t0 >= 60:
                log.info("60s: vào %d · bất thường %d · %s", counts["in"], counts["anomalies"],
                         dict(kinds.most_common(6)), extra={"counts": dict(counts), "kinds": dict(kinds)})
                counts.clear()
                kinds.clear()
                t0 = time.monotonic()
    finally:
        refresher.cancel()
        await consumer.stop()
        await producer.stop()


def run() -> None:
    setup_logging("anomaly-processor")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(main_async())
    except KeyboardInterrupt:
        log.info("Dừng anomaly-processor.")
