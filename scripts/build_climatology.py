"""Tính bảng climatology từ dữ liệu đã tải bởi backfill_history.py.

  ERA5 -> các biến thời tiết, mặc định năm 1995–2024
  CAMS -> pm2_5, pm10 (chỉ ~3,5 năm dữ liệu: độ tin cậy thấp hơn, xem cột n_samples)

Kết quả:
  data/climatology/climatology.parquet   (dùng cho notebook EDA)
  data/climatology/coverage.csv          (số năm/giờ dữ liệu của từng trạm)
  bảng `climatology` trong TimescaleDB    (upsert; bỏ qua bằng --no-db)

Có thể chạy khi backfill chưa xong: trạm nào chưa đủ năm sẽ hiện trong coverage.csv,
chạy lại sau khi tải thêm để cập nhật.

  python scripts/build_climatology.py
  python scripts/build_climatology.py --min-years 20 --no-db
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))

import pandas as pd  # noqa: E402
from rwav_common.climatology import STAT_COLUMNS, compute_climatology  # noqa: E402
from rwav_common.settings import get_settings  # noqa: E402
from rwav_common.stations import load_stations  # noqa: E402

DATA = Path(os.environ.get("RWAV_DATA_DIR") or REPO / "data")
HISTORY = DATA / "history"
OUT = DATA / "climatology"


def load_station(dataset: str, station_id: str, years: range | None = None) -> pd.DataFrame | None:
    folder = HISTORY / dataset / station_id
    files = sorted(folder.glob("*.parquet")) if folder.exists() else []
    if years is not None:
        files = [f for f in files if f.stem.isdigit() and int(f.stem) in years]
    if not files:
        return None
    return pd.concat([pd.read_parquet(f) for f in files]).sort_index()


def build(year_from: int, year_to: int, min_years: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    parts, coverage = [], []
    for st in load_stations():
        row = {"station_id": st.station_id, "kind": st.kind}
        # ERA5: đọc dư 1 năm trước để tổng mưa 24h của giờ đầu tiên vẫn đủ cửa sổ
        era5 = load_station("era5", st.station_id, range(year_from - 1, year_to + 1))
        n_years = 0
        if era5 is not None:
            in_range = era5.index.year
            n_years = len(set(in_range[(in_range >= year_from) & (in_range <= year_to)]))
            if n_years >= min_years:
                parts.append(compute_climatology(era5, st.station_id, year_from, year_to))
        row["era5_years"] = n_years
        row["era5_used"] = n_years >= min_years

        cams = load_station("cams", st.station_id)
        row["cams_hours"] = 0 if cams is None else len(cams)
        if cams is not None:
            parts.append(compute_climatology(cams, st.station_id, min_samples=20))
        coverage.append(row)
        print(f"  {st.station_id:<11} ERA5 {n_years:>2} năm{'' if row['era5_used'] else ' (bỏ qua)'}"
              f" · CAMS {row['cams_hours']:>6} giờ", flush=True)

    clim = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    return clim, pd.DataFrame(coverage)


def to_records(df: pd.DataFrame, cols: list[str]) -> list[tuple]:
    """DataFrame -> tuple kiểu Python thuần (asyncpg không nhận numpy scalar), NaN -> None."""
    columns = [[None if (isinstance(v, float) and v != v) else v for v in df[c].tolist()] for c in cols]
    return list(zip(*columns, strict=True))


async def upsert_db(clim: pd.DataFrame) -> None:
    import asyncpg

    cols = ["station_id", "metric", "month", "hour", *STAT_COLUMNS]
    records = to_records(clim, cols)
    conn = await asyncpg.connect(get_settings().database_url)
    try:
        async with conn.transaction():
            await conn.execute("CREATE TEMP TABLE _clim (LIKE climatology) ON COMMIT DROP")
            await conn.copy_records_to_table("_clim", records=records, columns=cols)
            await conn.execute(
                f"""INSERT INTO climatology ({', '.join(cols)})
                    SELECT {', '.join(cols)} FROM _clim
                    ON CONFLICT (station_id, metric, month, hour) DO UPDATE SET
                    {', '.join(f'{c} = EXCLUDED.{c}' for c in STAT_COLUMNS)}"""
            )
        n = await conn.fetchval("SELECT count(*) FROM climatology")
        print(f"DB: upsert {len(records):,} dòng · bảng climatology hiện có {n:,} dòng")
    finally:
        await conn.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--year-from", type=int, default=1995)
    p.add_argument("--year-to", type=int, default=2024)
    p.add_argument("--min-years", type=int, default=10, help="bỏ trạm có ít hơn N năm ERA5")
    p.add_argument("--no-db", action="store_true")
    args = p.parse_args(argv)

    print(f"Tính climatology {args.year_from}–{args.year_to} (tối thiểu {args.min_years} năm ERA5)")
    clim, coverage = build(args.year_from, args.year_to, args.min_years)
    if clim.empty:
        print("Chưa có dữ liệu. Hãy chạy scripts/backfill_history.py trước.")
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    clim.to_parquet(OUT / "climatology.parquet", index=False)
    coverage.to_csv(OUT / "coverage.csv", index=False, encoding="utf-8")
    print(f"\nĐã ghi {len(clim):,} dòng · {clim['station_id'].nunique()} trạm · "
          f"biến: {', '.join(sorted(clim['metric'].unique()))}")
    print(f"  {OUT / 'climatology.parquet'}\n  {OUT / 'coverage.csv'}")

    if not args.no_db:
        if sys.platform == "win32":
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        asyncio.run(upsert_db(clim))
    return 0


if __name__ == "__main__":
    sys.exit(main())
