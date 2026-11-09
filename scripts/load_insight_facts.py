"""Nạp các phát hiện EDA (data/insight_facts/*.json) vào bảng `insight_facts`.

Mỗi notebook ghi một file JSON. Script thay thế toàn bộ fact cùng `source_notebook`
(chạy lại notebook rồi chạy lại script là cập nhật, không sinh bản trùng).

  python scripts/load_insight_facts.py            # nạp tất cả
  python scripts/load_insight_facts.py --dry-run  # chỉ in ra
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))

from rwav_common.settings import get_settings  # noqa: E402

FACTS_DIR = Path(os.environ.get("RWAV_DATA_DIR") or REPO / "data") / "insight_facts"


def read_all(folder: Path = FACTS_DIR) -> dict[str, list[dict]]:
    out = {}
    for f in sorted(folder.glob("*.json")):
        payload = json.loads(f.read_text(encoding="utf-8"))
        nb = payload.get("source_notebook") or f.stem
        facts = payload.get("facts", [])
        for fact in facts:
            missing = {"topic", "scope", "statement"} - set(fact)
            if missing:
                raise ValueError(f"{f.name}: fact thiếu trường {missing}")
        out[nb] = facts
    return out


async def load(groups: dict[str, list[dict]]) -> None:
    import asyncpg

    conn = await asyncpg.connect(get_settings().database_url)
    try:
        async with conn.transaction():
            for nb, facts in groups.items():
                await conn.execute("DELETE FROM insight_facts WHERE source_notebook = $1", nb)
                await conn.executemany(
                    """INSERT INTO insight_facts (topic, scope, statement, metrics, source_notebook)
                       VALUES ($1, $2, $3, $4::jsonb, $5)""",
                    [(f["topic"], f["scope"], f["statement"], json.dumps(f.get("metrics") or {}, ensure_ascii=False),
                      nb) for f in facts],
                )
                print(f"  {nb}: {len(facts)} fact")
        rows = await conn.fetch("SELECT topic, count(*) AS n FROM insight_facts GROUP BY topic ORDER BY n DESC")
        print("Bảng insight_facts:", ", ".join(f"{r['topic']}={r['n']}" for r in rows))
    finally:
        await conn.close()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    groups = read_all()
    if not groups:
        print(f"Không có file nào trong {FACTS_DIR}. Hãy chạy các notebook EDA trước.")
        return 1
    total = sum(len(v) for v in groups.values())
    print(f"Tìm thấy {total} fact từ {len(groups)} notebook.")
    if args.dry_run:
        for nb, facts in groups.items():
            print(f"\n## {nb}")
            for f in facts:
                print(f"  [{f['topic']}/{f['scope']}] {f['statement']}")
        return 0
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(load(groups))
    return 0


if __name__ == "__main__":
    sys.exit(main())
