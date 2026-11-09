"""Bơm các kịch bản bất thường có nhãn vào raw.weather / raw.aqi để kiểm chứng anomaly-processor end-to-end.

Kịch bản (source = "replay", tách khỏi dữ liệu thật và simulator):
  1. heatwave  Hà Nội (VN-HN-001)    8 giờ nhiệt độ = TB khí hậu + 2,6σ  -> 1 sự kiện `persistent` (D8, giờ thứ 6)
  2. cold      TP.HCM (VN-HCM-001)   1 bản ghi nhiệt độ = TB khí hậu − 5σ -> 1 sự kiện `spike` (D2, |z| ≥ 4)
  3. gust      Đà Nẵng (VN-DN-001)   3 bản ghi gió giật 70 → 85 → 95 km/h -> `spike` rồi `level_shift` (D1)
  4. smog      Hải Phòng (VN-HP-001) 3 giờ PM2.5 ≈ 180 µg/m³             -> sự kiện D1 (cách nhau ≥ 1 giờ: cooldown)
Kịch bản 1, 2 cần bảng climatology trong DB (python scripts/build_climatology.py [--min-years 1]); thiếu thì bỏ qua.
Nhãn đúng (ground truth) ghi vào bảng injected_anomalies (scenario = 'inject_w7') để đánh giá detector ở tuần 9.

  python scripts/inject_anomalies.py
Sau ~10 giây: trên web chọn nguồn "Phát lại" (góc trên) rồi mở trang Bất thường, hoặc:
  docker compose logs anomaly-processor --tail 20
  curl "http://localhost:8001/api/anomalies?source=replay&hours=12"
Dọn sau khi thử:
  DELETE FROM observations WHERE source = 'replay';  DELETE FROM anomaly_events WHERE source = 'replay';
"""

from __future__ import annotations

import asyncio
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))

from rwav_common.kafka import create_producer, send_model  # noqa: E402
from rwav_common.schemas import Observation, utcnow  # noqa: E402
from rwav_common.settings import get_settings  # noqa: E402
from rwav_common.stations import load_stations  # noqa: E402
from rwav_common.topics import Topic  # noqa: E402

VN = timedelta(hours=7)
SCENARIO = "inject_w7"


async def clim_lookup(conn, sid: str, metric: str, t: datetime) -> tuple[float, float] | None:
    local = t + VN
    r = await conn.fetchrow("SELECT mean, std FROM climatology "
                            "WHERE station_id=$1 AND metric=$2 AND month=$3 AND hour=$4",
                            sid, metric, local.month, local.hour)
    return None if r is None or r["mean"] is None else (float(r["mean"]), max(float(r["std"] or 0), 0.8))


async def main() -> None:
    import asyncpg

    random.seed(7)
    st = {s.station_id: s for s in load_stations()}
    now = utcnow().replace(second=0, microsecond=0)
    conn = await asyncpg.connect(get_settings().database_url, timeout=10)
    p = await create_producer()
    truth: list[tuple] = []
    sent = 0

    def obs(sid: str, t: datetime, **metrics) -> Observation:
        s = st[sid]
        return Observation(station_id=sid, source="replay", event_time=t, lat=s.lat, lon=s.lon, metrics=metrics,
                           trace_id=f"{SCENARIO}-{sid}-{t:%H%M}")

    try:
        has_clim = await conn.fetchval("SELECT count(*) FROM climatology") > 0
        # 1. đợt nóng kéo dài
        if has_clim:
            start = now - timedelta(hours=8)
            for i in range(8 * 4 + 1):
                t = start + timedelta(minutes=15 * i)
                c = await clim_lookup(conn, "VN-HN-001", "temperature_2m", t)
                if c is None:
                    continue
                temp = c[0] + 2.6 * c[1] + random.uniform(-0.15, 0.15)
                await send_model(p, Topic.RAW_WEATHER, obs("VN-HN-001", t, temperature_2m=round(temp, 2),
                                                           relative_humidity_2m=round(55 + random.uniform(0, 10), 1)),
                                 key="VN-HN-001")
                sent += 1
            truth.append(("VN-HN-001", "temperature_2m", "persistent", start, now, 2.6))
            # 2. lạnh đột ngột
            t = now - timedelta(minutes=5)
            c = await clim_lookup(conn, "VN-HCM-001", "temperature_2m", t)
            if c is not None:
                await send_model(p, Topic.RAW_WEATHER, obs("VN-HCM-001", t, temperature_2m=round(c[0] - 5 * c[1], 2)),
                                 key="VN-HCM-001")
                sent += 1
                truth.append(("VN-HCM-001", "temperature_2m", "spike", t, t, -5.0))
        else:
            print("! Bảng climatology trống -> bỏ qua kịch bản 1, 2 (cần D2/D3/D8). "
                  "Chạy: python scripts/build_climatology.py --min-years 1")
        # 3. gió giật mạnh (D1 không cần khí hậu nền)
        for k, g in enumerate((70.0, 85.0, 95.0)):
            t = now - timedelta(minutes=30 - 10 * k)
            await send_model(p, Topic.RAW_WEATHER, obs("VN-DN-001", t, wind_gusts_10m=g, wind_speed_10m=40.0),
                             key="VN-DN-001")
            sent += 1
        truth.append(("VN-DN-001", "wind_gusts_10m", "spike", now - timedelta(minutes=30),
                      now - timedelta(minutes=10), 95.0))
        # 4. ô nhiễm bụi
        for h in range(3, 0, -1):
            t = now - timedelta(hours=h)
            await send_model(p, Topic.RAW_AQI, obs("VN-HP-001", t, pm2_5=180.0 + 5 * h, pm10=230.0), key="VN-HP-001")
            sent += 1
        truth.append(("VN-HP-001", "pm2_5", "persistent", now - timedelta(hours=3), now - timedelta(hours=1), 180.0))
        await p.flush()

        await conn.executemany(
            "INSERT INTO injected_anomalies "
            "(station_id, metric, anomaly_type, start_time, end_time, magnitude, scenario) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7)", [(*r, SCENARIO) for r in truth])
        print(f"Đã gửi {sent} bản ghi (source=replay), ghi {len(truth)} nhãn vào injected_anomalies.")
        print('Kiểm tra sau ~10 giây: trên web chọn nguồn "Phát lại" -> trang Bất thường, hoặc')
        print("  docker compose logs anomaly-processor --tail 20")
        print('  curl "http://localhost:8001/api/anomalies?source=replay&hours=12"   (đổi cổng nếu API không ở 8001)')
    finally:
        await p.stop()
        await conn.close()


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
