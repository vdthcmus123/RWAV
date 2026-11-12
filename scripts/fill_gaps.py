"""Lấp các giờ thiếu số liệu Open-Meteo trong N giờ gần nhất (khi hệ thống bị tắt) — chạy tay.

Ingestor đã tự làm việc này mỗi khi khởi động (INGEST_GAPFILL_HOURS, mặc định 72). Open-Meteo cho lấy lại
tối đa khoảng 92 ngày gần nhất.

  python scripts/fill_gaps.py              # 72 giờ
  python scripts/fill_gaps.py --hours 168  # 7 ngày
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))
sys.path.insert(0, str(REPO))

from scripts.try_insight import load_dotenv  # noqa: E402


async def main_async(hours: int) -> int:
    import asyncpg

    from rwav_common.settings import get_settings
    from rwav_common.stations import load_stations
    from services.ingestor.gapfill import fill_gaps
    from services.ingestor.main import make_fetch

    fetch, client = await make_fetch()
    pool = await asyncpg.create_pool(get_settings().database_url, min_size=1, max_size=2)
    try:
        res = await fill_gaps(fetch, pool, load_stations(), hours)
    finally:
        await pool.close()
        await client.aclose()
    print(f"{hours} giờ qua: {res['missing_hours']} giờ×điểm thiếu số liệu, đã ghi {res['written']} dòng.")
    return 0


def main() -> int:
    load_dotenv()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--hours", type=int, default=72)
    a = p.parse_args()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(main_async(a.hours))


if __name__ == "__main__":
    raise SystemExit(main())
