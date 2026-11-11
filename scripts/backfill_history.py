"""Tải dữ liệu lịch sử theo giờ cho mọi điểm trong config/stations.csv.

  • ERA5 (thời tiết, 7 biến)  : 1995–2024 mặc định   -> data/history/era5/<station>/<year>.parquet
  • CAMS Global (PM2.5, PM10) : 08/2022 – hết năm trước -> data/history/cams/<station>/<year>.parquet

Gói miễn phí của Open-Meteo giới hạn ~10.000 lượt/ngày (tính theo trọng số), nên toàn bộ
ERA5 66 điểm × 30 năm (~36.000 lượt) cần khoảng 4 ngày. Script:
  - tự giới hạn tốc độ (phút/giờ/ngày) và ghi sổ ở data/history/_usage.json;
  - bỏ qua file đã tải -> cứ chạy lại mỗi ngày cho tới khi xong;
  - tải theo thứ tự ưu tiên: CAMS → ERA5 năm gần nhất (cho replay bão Yagi 2024)
    → trung tâm tỉnh (năm mới → cũ) → điểm lưới.

Ví dụ:
  python scripts/backfill_history.py --dry-run          # ước tính số lượt gọi, không tải
  python scripts/backfill_history.py                    # tải tới khi hết hạn mức ngày
  python scripts/backfill_history.py --kinds province_center --start-year 2005
  python scripts/backfill_history.py --stations VN-HN-001,VN-QNH-001 --start-year 2024
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))  # chạy được cả khi chưa `pip install -e`

from rwav_common.openmeteo import (  # noqa: E402
    AIR_QUALITY_URL,
    ARCHIVE_URL,
    CAMS_HOURLY,
    CAMS_START,
    ERA5_HOURLY,
    OpenMeteoError,
    RateLimited,
    air_quality_params,
    archive_params,
    call_weight,
    parse_hourly,
    raise_for_response,
)
from rwav_common.ratelimit import BudgetExhausted, WeightedRateLimiter  # noqa: E402
from rwav_common.stations import Station, load_stations  # noqa: E402

DATA_DIR = Path(os.environ.get("RWAV_DATA_DIR") or REPO / "data") / "history"

# Hạn mức an toàn, thấp hơn mức công bố (600/phút, 5.000/giờ, 10.000/ngày); chừa phần cho ingestor
DEFAULT_LIMITS = {"minute": 500.0, "hour": 4500.0, "day": 8000.0}  # + ingestor 1.800 < 10.000
TIMEOUT_S = float(os.environ.get("BACKFILL_TIMEOUT_S") or 90)       # một năm ERA5 thường trả về trong 2–20 giây


@dataclass(frozen=True)
class Task:
    dataset: str  # 'era5' | 'cams'
    station: Station
    year: int
    start: date
    end: date

    @property
    def variables(self) -> tuple[str, ...]:
        return ERA5_HOURLY if self.dataset == "era5" else CAMS_HOURLY

    @property
    def n_days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def weight(self) -> float:
        return call_weight(1, self.n_days, len(self.variables))

    @property
    def path(self) -> Path:
        return DATA_DIR / self.dataset / self.station.station_id / f"{self.year}.parquet"

    @property
    def label(self) -> str:
        return f"{self.dataset} {self.station.station_id:<11} {self.year}"

    def request(self) -> tuple[str, dict[str, str]]:
        s = self.station
        if self.dataset == "era5":
            return ARCHIVE_URL, archive_params(s.lat, s.lon, self.start, self.end)
        return AIR_QUALITY_URL, air_quality_params(s.lat, s.lon, self.start, self.end)


def build_plan(
    stations: list[Station],
    datasets: set[str],
    start_year: int,
    end_year: int,
    today: date,
) -> list[Task]:
    """Danh sách task theo thứ tự ưu tiên tải."""
    centers = [s for s in stations if s.kind == "province_center"]
    others = [s for s in stations if s.kind != "province_center"]
    ordered = centers + others
    plan: list[Task] = []

    if "cams" in datasets:
        cams_end_year = today.year - 1  # chỉ lấy năm trọn vẹn để file không phải tải lại
        for s in ordered:
            for y in range(cams_end_year, CAMS_START.year - 1, -1):
                start = max(date(y, 1, 1), CAMS_START)
                plan.append(Task("cams", s, y, start, date(y, 12, 31)))

    if "era5" in datasets:
        def era5(s: Station, y: int) -> Task:
            return Task("era5", s, y, date(y, 1, 1), date(y, 12, 31))

        plan += [era5(s, end_year) for s in ordered]                      # năm gần nhất cho mọi điểm
        years_desc = range(end_year - 1, start_year - 1, -1)
        plan += [era5(s, y) for s in centers for y in years_desc]          # trung tâm tỉnh
        plan += [era5(s, y) for s in others for y in years_desc]           # điểm lưới
    return plan


# --------------------------------------------------------------------------- I/O
def save_chunk(df, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".parquet.tmp")
    df.to_parquet(tmp, compression="zstd")
    tmp.replace(path)


def update_grid_meta(dataset: str, station_id: str, point) -> None:
    meta_path = DATA_DIR / dataset / "_grid.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    meta[station_id] = {"lat": point.latitude, "lon": point.longitude, "elevation": point.elevation}
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")


def default_fetch() -> Callable[[str, dict], tuple[int, object]]:
    import httpx

    client = httpx.Client(timeout=httpx.Timeout(TIMEOUT_S, connect=20.0),
                          headers={"User-Agent": "RWAV-student-project/0.1"})

    def fetch(url: str, params: dict) -> tuple[int, object]:
        r = client.get(url, params=params)
        try:
            body = r.json()
        except ValueError:
            body = r.text
        return r.status_code, body

    return fetch


# --------------------------------------------------------------------------- run
def run_task(task: Task, fetch, limiter: WeightedRateLimiter, log: Callable[[str], None]) -> int:
    """Tải 1 task. Trả về số giờ dữ liệu. Ném BudgetExhausted khi hết hạn mức ngày."""
    url, params = task.request()
    attempt = 0
    while True:
        attempt += 1
        limiter.acquire(task.weight)
        log(f"   → {task.label} (lần {attempt}) đang tải…")
        t_req = time.time()
        try:
            status, body = fetch(url, params)
            raise_for_response(status, body)
        except RateLimited as e:
            if e.scope == "day":
                raise BudgetExhausted(time.time() + 3600, limiter.used(86400), limiter.windows[-1][1]) from e
            wait = 65 if e.scope == "minute" else 15 * 60
            log(f"   429 ({e.scope}): {e.reason} — đợi {wait // 60} phút")
            limiter.penalize(task.weight * 5)
            time.sleep(wait)
            continue
        except OpenMeteoError as e:
            if e.status >= 500 and attempt < 5:
                wait = 2 ** attempt + random.random()
                log(f"   lỗi server {e.status}, thử lại sau {wait:.0f}s")
                time.sleep(wait)
                continue
            raise
        except Exception as e:  # lỗi mạng
            if attempt < 5:
                slow = time.time() - t_req >= TIMEOUT_S - 5
                # máy chủ không trả lời hết thời gian chờ: thường do đang quá tải / chạm hạn mức giờ -> nghỉ lâu hơn
                wait = (5 * 60 * attempt if slow else 2 ** attempt) + random.random()
                log(f"   {type(e).__name__}: {e or 'quá thời gian chờ'} sau {time.time() - t_req:.0f}s — "
                    f"thử lại sau {wait / 60:.1f} phút" + (" (máy chủ Open-Meteo không phản hồi)" if slow else ""))
                time.sleep(wait)
                continue
            raise

        [(point, df)] = parse_hourly(body, task.variables)
        expected = task.n_days * 24
        if len(df) != expected:
            raise OpenMeteoError(200, f"{task.label}: nhận {len(df)} giờ, cần {expected}")
        save_chunk(df, task.path)
        update_grid_meta(task.dataset, task.station.station_id, point)
        return len(df)


def summarize(plan: Iterable[Task]) -> tuple[list[Task], list[Task]]:
    plan = list(plan)
    done = [t for t in plan if t.path.exists()]
    todo = [t for t in plan if not t.path.exists()]
    return done, todo


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dataset", choices=["all", "era5", "cams"], default="all")
    p.add_argument("--start-year", type=int, default=1995)
    p.add_argument("--end-year", type=int, default=2024)
    p.add_argument("--kinds", default="province_center,grid", help="lọc theo cột kind trong stations.csv")
    p.add_argument("--stations", default="", help="danh sách station_id, cách nhau bởi dấu phẩy")
    p.add_argument("--daily-budget", type=float, default=DEFAULT_LIMITS["day"])
    p.add_argument("--dry-run", action="store_true", help="chỉ ước tính, không tải")
    args = p.parse_args(argv)

    stations = load_stations()
    kinds = {k.strip() for k in args.kinds.split(",") if k.strip()}
    stations = [s for s in stations if s.kind in kinds]
    if args.stations:
        wanted = {x.strip() for x in args.stations.split(",")}
        stations = [s for s in stations if s.station_id in wanted]
    datasets = {"era5", "cams"} if args.dataset == "all" else {args.dataset}

    plan = build_plan(stations, datasets, args.start_year, args.end_year, date.today())
    done, todo = summarize(plan)
    total_w = sum(t.weight for t in todo)
    print(f"Điểm: {len(stations)} · Task: {len(plan)} (đã có {len(done)}, còn {len(todo)})")
    for ds in sorted(datasets):
        sub = [t for t in todo if t.dataset == ds]
        print(f"  {ds:<5} còn {len(sub):>5} file · ~{sum(t.weight for t in sub):>8,.0f} lượt")
    days = total_w / args.daily_budget
    print(f"Tổng ~{total_w:,.0f} lượt ≈ {days:.1f} ngày với hạn mức {args.daily_budget:,.0f}/ngày")
    if args.dry_run or not todo:
        return 0

    limiter = WeightedRateLimiter(
        [(60, DEFAULT_LIMITS["minute"]), (3600, DEFAULT_LIMITS["hour"]), (86400, args.daily_budget)],
        ledger_path=DATA_DIR / "_usage.json",
        on_wait=lambda d, scope: print(f"   … chạm hạn mức {scope}, đợi {d / 60:.1f} phút", flush=True),
    )
    fetch = default_fetch()
    t0 = time.time()
    n_ok = n_fail = 0
    try:
        for i, task in enumerate(todo, 1):
            try:
                hours = run_task(task, fetch, limiter, lambda m: print(m, flush=True))
                n_ok += 1
                print(f"[{i}/{len(todo)}] {task.label} ✓ {hours} giờ · w={task.weight:.1f} · "
                      f"24h: {limiter.used(86400):,.0f}/{args.daily_budget:,.0f}", flush=True)
            except BudgetExhausted:
                raise
            except Exception as e:  # noqa: BLE001 — ghi lỗi, bỏ qua, lần chạy sau thử lại
                n_fail += 1
                print(f"[{i}/{len(todo)}] {task.label} ✗ {type(e).__name__}: {e}", flush=True)
    except BudgetExhausted as e:
        print(f"\n⏸  {e}")
    except KeyboardInterrupt:
        print("\n⏸  Dừng theo yêu cầu. Chạy lại để tiếp tục.")
    elapsed = timedelta(seconds=int(time.time() - t0))
    _, remaining = summarize(plan)
    print(f"\nXong phiên: {n_ok} file mới, {n_fail} lỗi, {elapsed}. Còn {len(remaining)} file.")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
