"""Bơm kịch bản có vòng đời cảnh báo đầy đủ để kiểm chứng alert-manager (source = "replay").

  A. Nắng nóng Đồng bằng Bắc Bộ (6 giờ trước -> nay, bước 15 phút):
     Hà Nội 33 -> 35,5 °C (MỞ, thấp) -> 37,5 (LEO THANG, trung bình) -> Hải Phòng, Hưng Yên cũng ≥ 35 °C
     (LEO THANG do lan rộng: 3 điểm ≥ 2 × 1) -> Hà Nội 39,5 (LEO THANG, cao) -> nguội dần dưới 34 °C liên tục
     2 giờ -> KẾT THÚC.
  B. Gió mạnh Trung Trung Bộ: Đà Nẵng gió giật 70 km/h (MỞ, trung bình) — còn mở.
  C. Ô nhiễm không khí Đồng bằng Bắc Bộ: PM2.5 Hà Nội ~170 µg/m³ 3 giờ liên tiếp -> qc-processor tính VN_AQI ≈ 220
     (MỞ, cao) — còn mở.
Bản ghi được gửi theo đúng thứ tự thời gian, mỗi bước cách nhau một chút để alert-manager nhận lần lượt.

  python scripts/inject_hazards.py
Trên web chọn nguồn "Phát lại" -> trang Cảnh báo. Hoặc:
  docker compose logs alert-manager --tail 30
  curl "http://localhost:8001/api/alerts?source=replay"
Dọn: DELETE FROM alerts WHERE source='replay'; DELETE FROM observations WHERE source='replay';
     DELETE FROM anomaly_events WHERE source='replay';
"""

from __future__ import annotations

import asyncio
import sys
from datetime import timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))

from rwav_common.kafka import create_producer, send_model  # noqa: E402
from rwav_common.schemas import Observation, utcnow  # noqa: E402
from rwav_common.stations import load_stations  # noqa: E402
from rwav_common.topics import Topic  # noqa: E402

# nhiệt độ Hà Nội theo bước 15 phút, bắt đầu 6 giờ trước
HN = [33.0, 34.0, 35.5, 36.5, 37.5, 38.0, 38.6, 39.5, 38.5, 37.0, 35.5, 34.5] + [33.5, 33.0] * 6 + [32.8]
# Hải Phòng, Hưng Yên vượt 35 °C từ bước 5–6 rồi nguội cùng lúc với Hà Nội
OTHERS = {"VN-HP-001": (5, 35.8), "VN-HY-001": (6, 35.2)}


async def main() -> None:
    st = {s.station_id: s for s in load_stations()}
    now = utcnow().replace(second=0, microsecond=0)
    start = now - timedelta(minutes=15 * (len(HN) - 1))
    p = await create_producer()

    def obs(sid: str, t, **metrics) -> Observation:
        s = st[sid]
        return Observation(station_id=sid, source="replay", event_time=t, lat=s.lat, lon=s.lon, metrics=metrics,
                           trace_id=f"hazard-{sid}-{t:%H%M}")

    sent = 0
    try:
        for i, temp in enumerate(HN):
            t = start + timedelta(minutes=15 * i)
            hn = obs("VN-HN-001", t, temperature_2m=temp, relative_humidity_2m=55.0 + i % 3)
            await send_model(p, Topic.RAW_WEATHER, hn, key="VN-HN-001")
            sent += 1
            for sid, (from_step, hot) in OTHERS.items():
                if i >= from_step:
                    v = hot if i <= 9 else min(temp, 33.4)
                    o = obs(sid, t, temperature_2m=v, relative_humidity_2m=60.0 + i % 2)
                    await send_model(p, Topic.RAW_WEATHER, o, key=sid)
                    sent += 1
            # bụi Hà Nội: 3 bản ghi theo giờ ở cuối chuỗi
            if i in (len(HN) - 13, len(HN) - 9, len(HN) - 5):
                pm = obs("VN-HN-001", t, pm2_5=165.0 + i % 7, pm10=210.0)
                await send_model(p, Topic.RAW_AQI, pm, key="VN-HN-001")
                sent += 1
            await p.flush()
            await asyncio.sleep(0.4)  # để alert-manager nhận theo đúng thứ tự thời gian giữa các điểm
        await send_model(p, Topic.RAW_WEATHER, obs("VN-DN-001", now - timedelta(minutes=5), wind_gusts_10m=70.0,
                                                   wind_speed_10m=35.0), key="VN-DN-001")
        sent += 1
        await p.flush()
        print(f"Đã gửi {sent} bản ghi (source=replay) từ {start:%H:%M} tới {now:%H:%M} UTC.")
        print('Kiểm tra: trên web chọn nguồn "Phát lại" -> trang Cảnh báo, hoặc')
        print("  docker compose logs alert-manager --tail 30")
        print('  curl "http://localhost:8001/api/alerts?source=replay"   (đổi cổng nếu API không ở 8001)')
    finally:
        await p.stop()


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
