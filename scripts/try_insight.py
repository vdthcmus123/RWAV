"""Thử sinh Insight Card cho một cảnh báo ngay trên máy (không cần chờ insight-worker).

  python scripts/try_insight.py                         # cảnh báo mới nhất (mọi nguồn)
  python scripts/try_insight.py --alert <alert_id>
  python scripts/try_insight.py --source replay --save  # lưu vào bảng insights -> hiện trên trang Cảnh báo
  python scripts/try_insight.py --no-llm                # chỉ thẻ theo mẫu

Đọc GEMINI_API_KEY / GEMINI_MODEL từ biến môi trường hoặc file .env ở thư mục gốc.
In ra: thẻ, kết quả hậu kiểm số liệu, các truy vấn đã dùng làm bằng chứng, số lượt gọi và thời gian.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))
sys.path.insert(0, str(REPO))


def load_dotenv() -> None:
    env = REPO / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


async def main_async(a) -> int:
    import asyncpg
    import yaml

    from rwav_common.settings import get_settings
    from rwav_common.stations import load_stations
    from services.ai.card import generate_card
    from services.ai.llm import GeminiClient
    from services.ai.prompts import CARD_FIELDS
    from services.ai.tools import ToolRegistry
    from services.insight_worker.main import ENSURE_SCHEMA, SQL_INSERT

    pool = await asyncpg.create_pool(get_settings().database_url, min_size=1, max_size=2)
    try:
        if a.alert:
            row = await pool.fetchrow("SELECT * FROM alerts WHERE alert_id = $1", uuid.UUID(a.alert))
        else:
            row = await pool.fetchrow("SELECT * FROM alerts WHERE ($1::text IS NULL OR source = $1) "
                                      "ORDER BY (status = 'resolved'), updated_at DESC LIMIT 1", a.source)
        if row is None:
            print("Không có cảnh báo nào. Chạy python scripts/inject_hazards.py để tạo cảnh báo thử (nguồn replay).")
            return 1
        print(f"Cảnh báo: {row['title']} [{row['severity']}, {row['status']}] · nguồn {row['source']} · "
              f"{row['alert_id']}")
        llm = None if a.no_llm else GeminiClient.from_env()
        print("LLM:", f"Gemini {llm.model}" if llm else "không dùng (thẻ theo mẫu)")
        rules = yaml.safe_load((REPO / "config" / "hazard_rules.yaml").read_text(encoding="utf-8"))
        reg = ToolRegistry(pool, load_stations(), default_source=row["source"], rules=rules)
        res = await generate_card(reg, str(row["alert_id"]), llm)
        print("\n" + "=" * 72)
        print(res.content["title"])
        for k in CARD_FIELDS[1:]:
            print(f"\n[{k}] {res.content[k]}")
        print(f"\nĐộ tin cậy: {res.content['confidence']} · fact_ids: {res.content['fact_ids']}")
        print("=" * 72)
        print(f"Chế độ: {res.mode} · model {res.model} · prompt {res.prompt_version}")
        print(f"Hậu kiểm số liệu: {'ĐẠT' if res.verified else 'KHÔNG ĐẠT'}"
              + (f" · số không khớp: {', '.join(res.issues)}" if res.issues else ""))
        if res.fallback_reason:
            print("Lý do dùng thẻ mẫu:", res.fallback_reason)
        print(f"Lượt gọi LLM: {res.requests} · token: {res.usage.get('total_tokens', 0)} · {res.latency_ms} ms")
        print("Bằng chứng:", ", ".join(f"{e['tool']}({', '.join(f'{k}={v}' for k, v in e['args'].items())})"
                                        for e in res.evidence))
        if a.json:
            print(json.dumps(res.content, ensure_ascii=False, indent=1))
        if a.save:
            async with pool.acquire() as conn:
                for ddl in ENSURE_SCHEMA:
                    await conn.execute(ddl)
                content = {**res.content, "alert_title": row["title"], "alert_status": row["status"]}
                await conn.execute(SQL_INSERT, uuid.uuid4(), row["alert_id"], json.dumps(content, ensure_ascii=False),
                                   json.dumps(res.evidence, ensure_ascii=False, default=str), res.model,
                                   res.prompt_version, row["source"], row["severity"], res.mode, res.verified,
                                   json.dumps(res.meta(), ensure_ascii=False))
            print("Đã lưu vào bảng insights — mở trang Cảnh báo (đúng nguồn) và tải lại để xem.")
    finally:
        await pool.close()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--alert", help="alert_id")
    ap.add_argument("--source", choices=["open_meteo", "simulator", "replay"])
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--save", action="store_true", help="lưu thẻ vào bảng insights")
    ap.add_argument("--json", action="store_true", help="in thêm JSON của thẻ")
    a = ap.parse_args()
    load_dotenv()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(main_async(a))


if __name__ == "__main__":
    sys.exit(main())
