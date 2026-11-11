"""Áp các file db/migrations/*.sql chưa chạy vào DB đang có (tuần 13).

Docker chỉ chạy thư mục migrations khi tạo DB lần đầu; DB tạo từ các tuần trước sẽ thiếu file mới.
Script ghi lại file đã áp trong bảng schema_migrations. Lần đầu chạy trên DB cũ: coi 010–070 là đã có
(các service đã tự thêm cột tương ứng), chỉ áp từ 080 trở đi.

  python scripts/db_migrate.py            # áp file còn thiếu
  python scripts/db_migrate.py --list     # xem trạng thái
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))
sys.path.insert(0, str(REPO))

from scripts.try_insight import load_dotenv  # noqa: E402

MIGRATIONS = REPO / "db" / "migrations"
BASELINE = "070"          # DB có bảng observations nhưng chưa có schema_migrations -> coi tới đây đã áp


def pending(files: list[str], applied: set[str]) -> list[str]:
    return [f for f in sorted(files) if f not in applied]


def baseline(files: list[str]) -> set[str]:
    return {f for f in files if f.split("_", 1)[0] <= BASELINE}


async def main_async(a) -> int:
    import asyncpg

    from rwav_common.settings import get_settings

    conn = await asyncpg.connect(get_settings().database_url, timeout=15)
    try:
        files = sorted(p.name for p in MIGRATIONS.glob("*.sql"))
        has_table = await conn.fetchval("SELECT to_regclass('schema_migrations') IS NOT NULL")
        if not has_table:
            await conn.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY, "
                               "applied_at TIMESTAMPTZ NOT NULL DEFAULT now())")
            if await conn.fetchval("SELECT to_regclass('observations') IS NOT NULL"):
                await conn.executemany("INSERT INTO schema_migrations (version) VALUES ($1)",
                                       [(f,) for f in sorted(baseline(files))])
                print(f"DB có từ trước: đánh dấu {len(baseline(files))} migration đầu (≤ {BASELINE}) là đã áp.")
        applied = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")}
        todo = pending(files, applied)
        if a.list:
            for f in files:
                print(f"  {'✓' if f in applied else '·'} {f}")
            return 0
        if not todo:
            print("Không có migration mới.")
            return 0
        for f in todo:
            t = time.perf_counter()
            sql = (MIGRATIONS / f).read_text(encoding="utf-8")
            try:
                await conn.execute(sql)
            except Exception as e:  # noqa: BLE001
                print(f"  ✗ {f}: {e}")
                return 1
            await conn.execute("INSERT INTO schema_migrations (version) VALUES ($1)", f)
            print(f"  ✓ {f} ({time.perf_counter() - t:.1f}s)")
        return 0
    finally:
        await conn.close()


def main() -> int:
    load_dotenv()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--list", action="store_true")
    a = p.parse_args()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(main_async(a))


if __name__ == "__main__":
    raise SystemExit(main())
