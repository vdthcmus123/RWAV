"""Bơm vài bản ghi lỗi có chủ đích vào raw.weather để kiểm chứng qc-processor end-to-end.

Kỳ vọng:
  1. JSON sai schema               -> dlq      (stage qc-processor:schema)
  2. event_time ở tương lai +2 giờ  -> dlq      (time:future)
  3. nhiệt độ 85°C (+ độ ẩm hợp lệ) -> suspect  (range:temperature_2m; nhiệt độ bị xoá, độ ẩm giữ)
  4. hai bản ghi cách 10 phút, nhiệt độ nhảy 15°C -> bản thứ hai suspect (spike:temperature_2m)

Bản ghi dùng source = "replay" và trạm Côn Đảo (VN-HCM-102): tách khỏi dữ liệu thật (open_meteo) và
khỏi simulator (QC theo dõi trạng thái riêng cho từng nguồn, nên spike không bị che bởi bản ghi simulator).
Dọn sau khi thử:  DELETE FROM observations WHERE source = 'replay' AND station_id = 'VN-HCM-102';

  python scripts/inject_faults.py
Sau ~5 giây: mở Kafka UI (http://localhost:8080) -> Topics -> dlq, và chạy scripts/check_pipeline.py.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))

from rwav_common.kafka import create_producer, headers_with_trace, send_model  # noqa: E402
from rwav_common.schemas import Observation, utcnow  # noqa: E402
from rwav_common.topics import Topic  # noqa: E402

SID, LAT, LON = "VN-HCM-102", 8.6833, 106.6


def make(dt_min: float, **metrics) -> Observation:
    t = utcnow().replace(microsecond=0) + timedelta(minutes=dt_min)
    return Observation(station_id=SID, source="replay", event_time=t, lat=LAT, lon=LON, metrics=metrics,
                       trace_id=f"inject-{dt_min}")


async def main() -> None:
    p = await create_producer()
    try:
        await p.send(str(Topic.RAW_WEATHER), value=b'{"station_id": "VN-HCM-102", "oops": true}', key=SID.encode(),
                     headers=headers_with_trace("inject-schema"))
        await send_model(p, Topic.RAW_WEATHER, make(120, temperature_2m=27.0), key=SID)
        await send_model(p, Topic.RAW_WEATHER, make(-30, temperature_2m=85.0, relative_humidity_2m=80.0), key=SID)
        await send_model(p, Topic.RAW_WEATHER, make(-20, temperature_2m=27.0), key=SID)
        await send_model(p, Topic.RAW_WEATHER, make(-10, temperature_2m=42.0), key=SID)
        await p.flush()
        print("Đã gửi 5 bản ghi thử vào raw.weather (1 sai schema, 1 tương lai, 1 range, 2 tạo spike).")
        print("Kiểm tra: Kafka UI -> topic dlq (2 bản ghi mới) và  python scripts/check_pipeline.py --hours 1")
    finally:
        await p.stop()


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
