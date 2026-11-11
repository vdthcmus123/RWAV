"""Kiểm tra pipeline ingest -> Kafka -> DB đang chạy đúng (đọc từ TimescaleDB).

In ra theo từng nguồn (open_meteo, simulator, ...):
  - số dòng và số trạm có dữ liệu trong N giờ gần nhất
  - mốc event_time mới nhất, độ trễ ingest trung bình (ingest_time − event_time)
  - mức đầy đủ của từng biến (tỉ lệ không NULL), phân bố cờ QC và lý do suspect phổ biến
và vài dòng từ continuous aggregate obs_hourly để chắc tổng hợp theo giờ hoạt động.
Tuần 7: thêm thống kê bảng anomaly_events (theo nguồn, biến, loại) và số ô climatology đang có.
Tuần 8: thêm số cảnh báo theo nguồn và trạng thái.
Tuần 10: thêm số Insight Card (AI / theo mẫu, khớp số liệu).

  python scripts/check_pipeline.py            # 3 giờ gần nhất
  python scripts/check_pipeline.py --hours 24
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))

from rwav_common.schemas import METRIC_TO_COLUMN  # noqa: E402
from rwav_common.settings import get_settings  # noqa: E402

COLS = list(dict.fromkeys(METRIC_TO_COLUMN.values()))
AQ_COLS = {"pm2_5", "pm10", "aqi"}


def completeness_expr(col: str) -> str:
    """Tỉ lệ không NULL, tính trên dòng cùng loại (bụi: có PM; thời tiết: có nhiệt độ)."""
    row_kind = "(pm2_5 IS NOT NULL OR pm10 IS NOT NULL)" if col in AQ_COLS else "temperature_2m IS NOT NULL"
    return f"avg(({col} IS NOT NULL)::int) FILTER (WHERE {row_kind}) AS {col}"


COMPLETENESS_SQL = ", ".join(completeness_expr(c) for c in COLS)


async def main(hours: int) -> int:
    import asyncpg

    conn = await asyncpg.connect(get_settings().database_url)
    try:
        n_st = await conn.fetchval("SELECT count(*) FROM stations")
        rows = await conn.fetch(
            # mức đầy đủ tính riêng trên dòng thời tiết (có nhiệt độ) và dòng bụi (có PM2.5),
            # vì hai loại có mốc thời gian khác nhau (15 phút vs 1 giờ) nên thường nằm ở dòng khác nhau
            f"""SELECT source, count(*) AS n, count(DISTINCT station_id) AS stations,
                       max(event_time) AS latest, avg(extract(epoch FROM ingest_time - event_time)) AS lag_s,
                       {COMPLETENESS_SQL}
                FROM observations WHERE event_time > now() - make_interval(hours => $1)
                GROUP BY source ORDER BY source""", hours)
        if not rows:
            print(f"✘ Không có dữ liệu trong {hours} giờ qua. Kiểm tra: docker compose ps / logs ingestor db-sink")
            return 1
        for r in rows:
            age = await conn.fetchval("SELECT extract(epoch FROM now() - $1::timestamptz)", r["latest"])
            print(f"\n== {r['source']}: {r['n']:,} dòng · {r['stations']}/{n_st} trạm · mới nhất "
                  f"{r['latest']:%Y-%m-%d %H:%M} UTC ({age / 60:.0f} phút trước) · "
                  f"mốc số liệu → vào DB TB {r['lag_s']:.0f}s")
            filled = [f"{c} {r[c]:.0%}" for c in COLS if r[c] and r[c] > 0]
            print("   đủ dữ liệu: " + ", ".join(filled))
            qc = await conn.fetch(
                """SELECT coalesce(qc_flag, 'chưa QC') AS flag, count(*) AS n FROM observations
                   WHERE source = $1 AND event_time > now() - make_interval(hours => $2)
                   GROUP BY 1 ORDER BY 2 DESC""", r["source"], hours)
            print("   cờ QC: " + ", ".join(f"{q['flag']} {q['n']:,}" for q in qc))
            why = await conn.fetch(
                """SELECT reason, count(*) AS n FROM observations, unnest(qc_reasons) AS reason
                   WHERE source = $1 AND event_time > now() - make_interval(hours => $2)
                   GROUP BY 1 ORDER BY 2 DESC LIMIT 5""", r["source"], hours)
            if why:
                print("   lý do suspect: " + ", ".join(f"{w['reason']} {w['n']}" for w in why))
        for r in rows:
            hourly = await conn.fetch(
                """SELECT bucket, round(temp_avg::numeric, 1) AS t, round(precip_sum::numeric, 2) AS mua,
                          round(pm25_avg::numeric, 1) AS pm25, n_obs
                   FROM obs_hourly WHERE station_id = 'VN-HN-001' AND source = $1
                   ORDER BY bucket DESC LIMIT 3""", r["source"])
            print(f"\nobs_hourly · Hà Nội · {r['source']} (3 giờ gần nhất):")
            for h in hourly:
                print(f"   {h['bucket']:%d/%m %H:%M} UTC  T={h['t']}°C  mưa={h['mua']} mm  "
                      f"PM2.5={h['pm25']}  n={h['n_obs']}")
        n_clim = await conn.fetchval("SELECT count(*) FROM climatology")
        print(f"\nclimatology: {n_clim:,} ô (trạm × biến × tháng × giờ)"
              + ("  ⚠ trống -> anomaly-processor chỉ chạy D1; chạy scripts/build_climatology.py" if not n_clim else ""))
        an = await conn.fetch(
            """SELECT source, metric, anomaly_type, count(*) AS n, round(max(abs(deviation))::numeric, 2) AS max_dev
               FROM anomaly_events WHERE event_time > now() - make_interval(hours => $1)
               GROUP BY 1, 2, 3 ORDER BY 1, 4 DESC""", hours)
        print(f"bất thường ({hours} giờ qua): " + ("chưa có" if not an else ""))
        for a in an:
            print(f"   {a['source']:<10} {a['metric']:<22} {a['anomaly_type']:<12} {a['n']:>4} sự kiện · "
                  f"|độ lệch| max {a['max_dev']}")
        al = await conn.fetch(
            """SELECT source, status, count(*) AS n, string_agg(DISTINCT coalesce(title, hazard_type), ', ') AS kinds
               FROM alerts WHERE status <> 'resolved' OR updated_at > now() - make_interval(hours => $1)
               GROUP BY 1, 2 ORDER BY 1, 2""", hours)
        print(f"cảnh báo (đang mở + kết thúc trong {hours} giờ): " + ("chưa có" if not al else ""))
        for a in al:
            print(f"   {a['source']:<10} {a['status']:<10} {a['n']:>3} · {a['kinds']}")
        try:
            ins = await conn.fetch(
                """SELECT source, coalesce(mode, '?') AS mode, count(*) AS n,
                          count(*) FILTER (WHERE verified) AS ok, max(created_at) AS last
                   FROM insights WHERE kind = 'alert_card' AND created_at > now() - make_interval(hours => $1)
                   GROUP BY 1, 2 ORDER BY 1, 2""", hours)
        except Exception:  # noqa: BLE001 — DB cũ chưa có cột mới
            ins = []
        print(f"insight card ({hours} giờ): " + ("chưa có" if not ins else ""))
        for r in ins:
            mode = "AI" if r["mode"] == "llm" else "theo mẫu" if r["mode"] == "template" else r["mode"]
            print(f"   {r['source'] or '?':<10} {mode:<9} {r['n']:>3} thẻ · {r['ok']} khớp số liệu · "
                  f"mới nhất {r['last']:%H:%M %d/%m} UTC")
        ok = any(r["stations"] == n_st for r in rows)
        print("\n✔ Pipeline có dữ liệu cho đủ trạm." if ok else "\n⚠ Chưa nguồn nào đủ trạm (có thể vừa khởi động).")
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--hours", type=int, default=3)
    a = p.parse_args()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    sys.exit(asyncio.run(main(a.hours)))
