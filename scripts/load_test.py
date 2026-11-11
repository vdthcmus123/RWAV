"""Load test pipeline và đo API (tuần 13, mục 14.2 RWAV.md).

Bơm bản ghi giả (source = "loadtest", tách khỏi dữ liệu thật) vào raw.weather theo từng mức tốc độ rồi đo:
  - tốc độ gửi thực tế; số bản ghi qua QC tới clean.observations và độ trễ ingest -> clean (p50/p95/p99);
  - consumer lag lớn nhất của từng service trong lúc chạy (qc-processor, db-sink, anomaly-processor, alert-manager);
  - số bản ghi đã ghi vào TimescaleDB và thời gian db-sink "đuổi kịp" sau khi ngừng bơm;
  - CPU/RAM các container (docker stats) giữa mỗi mức.
Sau đó đo thời gian trả lời các endpoint API mà web dùng (p50/p95, có và không có cache).

  python scripts/load_test.py                          # 100 -> 1000 -> 5000 msg/s, mỗi mức 60 s, rồi đo API
  python scripts/load_test.py --rates 200,2000 --duration 30
  python scripts/load_test.py --api-only               # chỉ đo API
  python scripts/load_test.py --keep                   # không xoá dữ liệu loadtest khi xong
Kết quả: data/eval/load_test.json. Cần hệ thống đang chạy (docker compose up -d) và .venv đã bật.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import random
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))
sys.path.insert(0, str(REPO))

from scripts.try_insight import load_dotenv  # noqa: E402

SOURCE = "loadtest"
GROUPS = ("qc-processor", "db-sink", "anomaly-processor", "alert-manager")
CLEANUP_SQL = [
    "DELETE FROM alert_history WHERE alert_id IN (SELECT alert_id FROM alerts WHERE source = 'loadtest')",
    "DELETE FROM insights WHERE alert_id IN (SELECT alert_id FROM alerts WHERE source = 'loadtest')",
    "DELETE FROM alerts WHERE source = 'loadtest'",
    "DELETE FROM anomaly_events WHERE source = 'loadtest'",
    "DELETE FROM observations WHERE source = 'loadtest'",
]
API_ENDPOINTS = [
    "/api/health",
    "/api/stations",
    "/api/observations/latest?source=open_meteo",
    "/api/national/hourly?source=open_meteo&hours=48",
    "/api/stations/VN-HN-001/timeseries?metric=temperature_2m&source=open_meteo&hours=72",
    "/api/stations/VN-HN-001/timeseries?metric=temperature_2m&source=open_meteo&hours=720&bucket=day",
    "/api/anomalies?source=open_meteo&hours=72",
    "/api/anomalies/heatmap?source=open_meteo&hours=72",
    "/api/anomalies/summary?source=open_meteo&hours=24",
    "/api/alerts?source=open_meteo&status=all",
    "/api/insights/bulletin/latest?source=open_meteo",
    "/api/system/summary",
    "/api/system/pipeline",
]


# ------------------------------------------------------------------ tính toán (có unit test)
def pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    k = (len(s) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def batch_sizes(rate: float, tick_s: float, duration_s: float) -> list[int]:
    """Số bản ghi mỗi nhịp sao cho tổng đúng rate × duration (dồn phần lẻ sang nhịp sau)."""
    n_ticks = max(1, round(duration_s / tick_s))
    out, acc = [], 0.0
    for _ in range(n_ticks):
        acc += rate * tick_s
        k = int(acc)
        out.append(k)
        acc -= k
    return out


def stage_time(base: datetime, stage: int, n: int) -> datetime:
    """Thời điểm riêng cho bản ghi thứ n của mức `stage`: mỗi mức một khoảng 10 giây, bản ghi cách nhau 7 µs
    (300.000 bản ghi ≈ 2,1 giây) -> khóa (station_id, event_time, source) không trùng, không rơi vào tương lai."""
    return base + timedelta(seconds=10 * stage, microseconds=7 * n)


def fake_metrics(rng: random.Random, i: int) -> dict[str, float]:
    """Giá trị bình thường (không vượt ngưỡng hazard) để đo tải, không tạo cảnh báo."""
    return {"temperature_2m": round(26 + rng.gauss(0, 1.5), 1),
            "relative_humidity_2m": round(min(98.0, max(40.0, 75 + rng.gauss(0, 5))), 0),
            "precipitation": 0.0, "wind_speed_10m": round(abs(8 + rng.gauss(0, 2)), 1),
            "wind_gusts_10m": round(abs(15 + rng.gauss(0, 3)), 1), "wind_direction_10m": float(i % 360),
            "surface_pressure": round(1008 + rng.gauss(0, 1), 1)}


@dataclass
class StageResult:
    rate: float
    duration_s: float
    sent: int = 0
    send_rate: float = 0.0
    clean_received: int = 0
    latency_p50: float | None = None
    latency_p95: float | None = None
    latency_p99: float | None = None
    latency_max: float | None = None
    max_lag: dict[str, int] = field(default_factory=dict)
    db_rows: int = 0
    db_drain_s: float | None = None
    containers: dict[str, dict] = field(default_factory=dict)

    def summarize_latency(self, xs: list[float]) -> None:
        self.clean_received = len(xs)
        self.latency_p50, self.latency_p95, self.latency_p99 = (pct(xs, q) for q in (0.5, 0.95, 0.99))
        self.latency_max = max(xs) if xs else None


def docker_stats() -> dict[str, dict]:
    try:
        out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{json .}}"], capture_output=True,
                             text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    res = {}
    for line in out.splitlines():
        with contextlib.suppress(ValueError):
            d = json.loads(line)
            name = d.get("Name", "")
            if name.startswith("rwav-"):
                res[name[5:]] = {"cpu": d.get("CPUPerc"), "mem": d.get("MemUsage", "").split(" / ")[0]}
    return res


# ------------------------------------------------------------------ chạy
class LoadTest:
    def __init__(self, a) -> None:
        self.a = a
        self.rng = random.Random(42)
        self.latencies: dict[str, list[float]] = {}
        self.run_id = uuid.uuid4().hex[:6]
        self.base = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=1)   # mọi bản ghi ở quá khứ

    async def consume_clean(self, stop: asyncio.Event) -> None:
        from rwav_common.kafka import create_consumer

        consumer = await create_consumer(["clean.observations"], group_id=f"loadtest-{self.run_id}",
                                         auto_offset_reset="latest", enable_auto_commit=True)
        try:
            while not stop.is_set():
                batch = await consumer.getmany(timeout_ms=500, max_records=5000)
                now = datetime.now(UTC)
                for recs in batch.values():
                    for r in recs:
                        if b'"loadtest"' not in r.value:
                            continue
                        d = json.loads(r.value)
                        tag = (d.get("trace_id") or "").split("-")[1] if d.get("trace_id") else "?"
                        ing = datetime.fromisoformat(d["ingest_time"].replace("Z", "+00:00"))
                        self.latencies.setdefault(tag, []).append((now - ing).total_seconds())
        finally:
            await consumer.stop()

    async def watch_lag(self, probe, res: StageResult, stop: asyncio.Event) -> None:
        while not stop.is_set():
            with contextlib.suppress(Exception):
                s = await probe.sample()
                for g in GROUPS:
                    lag = sum((s.groups.get(g) or {}).get("lag", {}).values())
                    res.max_lag[g] = max(res.max_lag.get(g, 0), lag)
            await asyncio.sleep(2)

    async def preflight(self, producer, probe, pool) -> bool:
        """Gửi thử 20 bản ghi: phải tới clean.observations và vào DB trong 45 giây, nếu không thì dừng và
        chỉ ra service đang hỏng (đo tiếp chỉ ra số 0 vô nghĩa)."""
        from rwav_common.schemas import Observation

        lag0 = {}
        with contextlib.suppress(Exception):
            s = await probe.sample()
            lag0 = {g: sum((s.groups.get(g) or {}).get("lag", {}).values()) for g in GROUPS}
        print(f"Kiểm tra trước: lag hiện tại {lag0}")
        for i in range(20):
            o = Observation(station_id="VN-HN-001", source=SOURCE, event_time=stage_time(self.base, 0, i), lat=21.03,
                            lon=105.85, metrics=fake_metrics(self.rng, i), trace_id=f"load-s0-{i}")
            await producer.send("raw.weather", value=o.to_bytes(), key=b"VN-HN-001")
        await producer.flush()
        t0 = time.monotonic()
        rows = 0
        while time.monotonic() - t0 < 45:
            rows = await pool.fetchval("SELECT count(*) FROM observations WHERE source = 'loadtest'")
            if len(self.latencies.get("s0", [])) >= 20 and rows >= 20:
                print(f"  ✓ 20 bản ghi thử đi trọn raw → clean → DB sau {time.monotonic() - t0:.1f}s\n")
                return True
            await asyncio.sleep(1)
        got = len(self.latencies.get("s0", []))
        print(f"  ✗ Sau 45 giây: {got}/20 bản ghi tới clean.observations, {rows}/20 vào DB.")
        if got == 0:
            print("    qc-processor không chuyển bản ghi 'loadtest' sang clean: container đang chạy code cũ?\n"
                  "    -> docker compose up -d --build   rồi   docker compose logs qc-processor --tail 30")
        if rows < 20:
            print("    db-sink không ghi vào DB" + (f" (lag {lag0.get('db-sink'):,})" if lag0.get("db-sink") else "")
                  + " -> docker compose logs db-sink --tail 40")
        return False

    async def stage(self, producer, probe, pool, rate: float, idx: int) -> StageResult:
        from rwav_common.schemas import Observation
        from rwav_common.stations import load_stations

        stations = load_stations()
        res = StageResult(rate, self.a.duration)
        tag = f"s{idx}"
        stop = asyncio.Event()
        watcher = asyncio.create_task(self.watch_lag(probe, res, stop))
        tick = 0.1
        sizes = batch_sizes(rate, tick, self.a.duration)
        base = self.base
        print(f"\n▶ Mức {idx}: {rate:,.0f} msg/s trong {self.a.duration:.0f} s")
        t0 = time.monotonic()
        n = 0
        for k, size in enumerate(sizes):
            for _ in range(size):
                st = stations[n % len(stations)]
                # thời điểm khác nhau cho mỗi bản ghi (khóa chính station_id, event_time, source)
                et = stage_time(base, idx, n)
                o = Observation(station_id=st.station_id, source=SOURCE, event_time=et, lat=st.lat, lon=st.lon,
                                metrics=fake_metrics(self.rng, n), trace_id=f"load-{tag}-{n}")
                await producer.send("raw.weather", value=o.to_bytes(), key=st.station_id.encode())
                n += 1
            target = t0 + (k + 1) * tick
            await asyncio.sleep(max(0.0, target - time.monotonic()))
            if k % 50 == 49:
                await producer.flush()
                print(f"   … {time.monotonic() - t0:4.0f}s · đã gửi {n:,}", end="\r", flush=True)
        await producer.flush()
        elapsed = time.monotonic() - t0
        res.sent, res.send_rate = n, round(n / elapsed, 1)
        res.containers = await asyncio.to_thread(docker_stats)
        # chờ db-sink ghi hết
        t_end = time.monotonic()
        while time.monotonic() - t_end < self.a.drain_timeout:
            res.db_rows = await pool.fetchval(
                "SELECT count(*) FROM observations WHERE source = 'loadtest' AND event_time >= $1 AND event_time < $2",
                stage_time(base, idx, 0), stage_time(base, idx + 1, 0))
            if res.db_rows >= n * 0.999:
                res.db_drain_s = round(time.monotonic() - t_end, 1)
                break
            await asyncio.sleep(1)
        await asyncio.sleep(2)
        stop.set()
        await watcher
        res.summarize_latency(self.latencies.get(tag, []))
        print(f"   gửi {res.sent:,} ({res.send_rate:,.0f}/s) · tới clean {res.clean_received:,} · "
              f"trễ p50 {fmt_s(res.latency_p50)} p95 {fmt_s(res.latency_p95)} p99 {fmt_s(res.latency_p99)} · "
              f"DB {res.db_rows:,} (đuổi kịp sau {fmt_s(res.db_drain_s)}) · lag max {res.max_lag}")
        return res

    async def run_pipeline(self) -> list[StageResult]:
        import asyncpg

        from rwav_common.kafka import create_producer
        from rwav_common.settings import get_settings
        from services.api.monitor import KafkaProbe

        s = get_settings()
        pool = await asyncpg.create_pool(s.database_url, min_size=1, max_size=2)
        producer = await create_producer(linger_ms=50, max_batch_size=256 * 1024)
        probe = KafkaProbe(s.kafka_bootstrap)
        await probe.start()
        stop = asyncio.Event()
        consumer = asyncio.create_task(self.consume_clean(stop))
        await asyncio.sleep(3)
        results = []
        try:
            if not await self.preflight(producer, probe, pool):
                return results
            for i, rate in enumerate(self.a.rates, 1):
                results.append(await self.stage(producer, probe, pool, rate, i))
                if i < len(self.a.rates):
                    await asyncio.sleep(self.a.pause)
        finally:
            stop.set()
            with contextlib.suppress(Exception):
                await consumer
            await producer.stop()
            await probe.stop()
            if not self.a.keep:
                for sql in CLEANUP_SQL:
                    with contextlib.suppress(Exception):
                        await pool.execute(sql)
                print("\nĐã xoá dữ liệu loadtest khỏi DB.")
            await pool.close()
        return results


async def bench_api(base: str, n: int, conc: int) -> list[dict]:
    import httpx

    out = []
    async with httpx.AsyncClient(base_url=base, timeout=30) as http:
        for ep in API_ENDPOINTS:
            times: list[float] = []
            errors = 0
            sem = asyncio.Semaphore(conc)

            async def one(ep=ep, times=times, sem=sem):
                nonlocal errors
                async with sem:
                    t = time.perf_counter()
                    try:
                        r = await http.get(ep)
                        if r.status_code >= 400:
                            errors += 1
                    except httpx.HTTPError:
                        errors += 1
                    times.append((time.perf_counter() - t) * 1000)

            t0 = time.perf_counter()
            first = time.perf_counter()
            await one()
            cold = (time.perf_counter() - first) * 1000
            await asyncio.gather(*(one() for _ in range(n - 1)))
            total = time.perf_counter() - t0
            row = {"endpoint": ep, "n": n, "cold_ms": round(cold, 1), "p50_ms": round(pct(times, 0.5), 1),
                   "p95_ms": round(pct(times, 0.95), 1), "rps": round(n / total, 1), "errors": errors}
            out.append(row)
            print(f"  {ep[:78]:<78} lần đầu {row['cold_ms']:>7.1f} ms · p50 {row['p50_ms']:>6.1f} · "
                  f"p95 {row['p95_ms']:>7.1f} · {row['rps']:>6.1f} req/s" + (f" · lỗi {errors}" if errors else ""))
    return out


def fmt_s(x: float | None) -> str:
    if x is None:
        return "–"
    return f"{x * 1000:.0f} ms" if x < 1 else f"{x:.2f} s"


def api_base() -> str:
    if os.environ.get("RWAV_API"):
        return os.environ["RWAV_API"]
    local = REPO / "web" / ".env.local"
    if local.exists():
        for line in local.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("RWAV_API="):
                return line.split("=", 1)[1].strip()
    return f"http://localhost:{os.environ.get('API_PORT') or 8000}"


async def main_async(a) -> int:
    report: dict = {"generated_at": datetime.now(UTC).isoformat(), "rates": a.rates, "duration_s": a.duration}
    if not a.api_only:
        lt = LoadTest(a)
        stages = await lt.run_pipeline()
        report["stages"] = [asdict(r) for r in stages]
        print("\nTóm tắt pipeline")
        print(f"  {'mức':>8} {'gửi/s':>8} {'tới clean':>10} {'p50':>8} {'p95':>8} {'p99':>8} "
              f"{'DB đuổi kịp':>12}  lag lớn nhất")
        for r in stages:
            print(f"  {r.rate:>8,.0f} {r.send_rate:>8,.0f} {r.clean_received:>10,} {fmt_s(r.latency_p50):>8} "
                  f"{fmt_s(r.latency_p95):>8} {fmt_s(r.latency_p99):>8} {fmt_s(r.db_drain_s):>12}  "
                  f"{max(r.max_lag.values(), default=0):,}")
    base = api_base()
    print(f"\nĐo API {base} ({a.api_requests} lượt/endpoint, {a.api_concurrency} song song)")
    try:
        report["api"] = await bench_api(base, a.api_requests, a.api_concurrency)
    except Exception as e:  # noqa: BLE001
        print(f"  Không đo được API: {e}")
    out = REPO / "data" / "eval" / "load_test.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"\nĐã ghi {out}")
    return 0


def main() -> int:
    load_dotenv()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--rates", default="100,1000,5000", help="các mức msg/s, cách nhau dấu phẩy")
    p.add_argument("--duration", type=float, default=60, help="giây mỗi mức")
    p.add_argument("--pause", type=float, default=10, help="nghỉ giữa các mức (giây)")
    p.add_argument("--drain-timeout", type=float, default=180, help="chờ db-sink ghi hết tối đa (giây)")
    p.add_argument("--api-only", action="store_true")
    p.add_argument("--api-requests", type=int, default=100)
    p.add_argument("--api-concurrency", type=int, default=10)
    p.add_argument("--keep", action="store_true", help="không xoá dữ liệu loadtest")
    a = p.parse_args()
    a.rates = [float(x) for x in a.rates.split(",") if x.strip()]
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        return asyncio.run(main_async(a))
    except KeyboardInterrupt:
        print("\nDừng. Dữ liệu loadtest còn lại: chạy lại với --rates 0 --duration 0 hoặc xoá source='loadtest'.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
