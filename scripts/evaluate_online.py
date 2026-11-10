"""Đánh giá end-to-end trên dòng dữ liệu simulator có nhãn (tuần 9).

Chạy simulator với SIM_INJECT_PER_HOUR > 0 một thời gian (ví dụ 2–3 giờ), rồi:
  python scripts/evaluate_online.py --hours 3

So nhãn trong injected_anomalies (scenario = simulator) với:
  - sự kiện bất thường anomaly-processor đã phát (anomaly_events, source = simulator)
  - cờ QC của qc-processor trên bản ghi (observations.qc_reasons): spike/stuck/range/spatial của đúng biến
Nhãn "được phát hiện" nếu có sự kiện/cờ của đúng trạm, đúng biến trong [bắt đầu, kết thúc + 10 phút].
Sự kiện bất thường không rơi vào cửa sổ nhãn nào (± dung sai) = báo động giả (simulator vẫn có dao động AR(1)
tự nhiên nên một phần là "bất thường thật" của dữ liệu giả lập).
Kết quả in ra và lưu vào bảng detector_evaluations (split = online) để trang Bất thường hiển thị.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))

from rwav_common.settings import get_settings  # noqa: E402

TYPES = ["spike", "level_shift", "drift", "stuck", "persistent"]
AFTER = timedelta(minutes=10)
FP_BEFORE = timedelta(minutes=5)
FP_AFTER = timedelta(minutes=30)

SQL_TABLE = """
CREATE TABLE IF NOT EXISTS detector_evaluations (
    run_id TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), split TEXT NOT NULL,
    detector TEXT NOT NULL, label TEXT NOT NULL, metrics JSONB NOT NULL, meta JSONB,
    PRIMARY KEY (run_id, split, detector)
);
"""


def match(labels, anomalies, qc, ongoing=()) -> dict:
    """labels: nhãn đã kết thúc (chấm recall); ongoing: nhãn chưa kết thúc (chỉ để không tính nhầm báo động giả)."""
    an = defaultdict(list)
    for a in anomalies:
        an[(a["station_id"], a["metric"])].append(a["event_time"])
    qcm = defaultdict(list)
    for r in qc:
        for reason in r["qc_reasons"] or []:
            if ":" in reason:
                kind, metric = reason.split(":", 1)
                qcm[(r["station_id"], metric)].append((r["event_time"], kind))
    by_type = {t: {"n": 0, "anomaly": 0, "qc": 0, "either": 0, "delays": []} for t in TYPES}
    windows = defaultdict(list)
    for lab in labels:
        key = (lab["station_id"], lab["metric"])
        a, b = lab["start_time"], lab["end_time"] + AFTER
        windows[key].append((lab["start_time"] - FP_BEFORE, lab["end_time"] + FP_AFTER))
        hits = sorted(t for t in an.get(key, []) if a <= t <= b)
        qhits = [t for t, _ in qcm.get(key, []) if a <= t <= b]
        s = by_type.setdefault(lab["anomaly_type"], {"n": 0, "anomaly": 0, "qc": 0, "either": 0, "delays": []})
        s["n"] += 1
        s["anomaly"] += bool(hits)
        s["qc"] += bool(qhits)
        s["either"] += bool(hits or qhits)
        if hits:
            s["delays"].append((hits[0] - lab["start_time"]).total_seconds() / 60)
    for lab in ongoing:
        windows[(lab["station_id"], lab["metric"])].append((lab["start_time"] - FP_BEFORE, lab["end_time"] + FP_AFTER))
    fp = 0
    for (key, times) in an.items():
        for t in times:
            if not any(lo <= t <= hi for lo, hi in windows.get(key, [])):
                fp += 1
    return {"by_type": by_type, "false_events": fp, "events": sum(len(v) for v in an.values())}


async def main_async(a) -> int:
    import asyncpg

    conn = await asyncpg.connect(get_settings().database_url, timeout=15)
    try:
        now = datetime.now(UTC)
        since = now - timedelta(hours=a.hours)
        rows = await conn.fetch(
            "SELECT station_id, metric, anomaly_type, start_time, end_time, magnitude FROM injected_anomalies "
            "WHERE scenario = $1 AND end_time >= $2 ORDER BY start_time", a.scenario, since - timedelta(hours=12))
        labels = [r for r in rows if r["start_time"] >= since and r["end_time"] <= now - AFTER]
        ongoing = [r for r in rows if r not in labels]
        if not labels:
            print("Chưa có nhãn đã kết thúc. Bật simulator với SIM_INJECT_PER_HOUR (VD 6) và đợi:\n"
                  "  docker compose --profile sim up -d simulator")
            return 1
        t0 = min(r["start_time"] for r in labels)
        anomalies = await conn.fetch(
            "SELECT station_id, metric, event_time, anomaly_type FROM anomaly_events "
            "WHERE source = 'simulator' AND event_time BETWEEN $1 AND $2", t0, now)
        qc = await conn.fetch(
            "SELECT station_id, event_time, qc_reasons FROM observations WHERE source = 'simulator' "
            "AND event_time BETWEEN $1 AND $2 AND cardinality(qc_reasons) > 0", t0, now)
        n_st = await conn.fetchval("SELECT count(DISTINCT station_id) FROM observations WHERE source = 'simulator' "
                                   "AND event_time BETWEEN $1 AND $2", t0, now)
        r = match(labels, anomalies, qc, ongoing)
        days = max((now - t0).total_seconds() / 86400, 1e-9)
        print(f"Nhãn simulator {t0:%d/%m %H:%M} → {now:%H:%M} UTC: {len(labels)} nhãn · {len(anomalies)} sự kiện "
              f"bất thường · {n_st} trạm\n")
        print(f"{'Loại':<12} {'nhãn':>5} {'bất thường':>11} {'QC':>6} {'một trong hai':>14} {'trễ TB (phút)':>14}")
        tot = {"n": 0, "anomaly": 0, "qc": 0, "either": 0, "delays": []}
        for t, s in r["by_type"].items():
            for k in tot:
                tot[k] += s[k]
            if not s["n"]:
                continue
            d = sorted(s["delays"])
            med = f"{d[len(d) // 2]:.1f}" if d else "—"
            print(f"{t:<12} {s['n']:>5} {s['anomaly'] / s['n']:>10.0%} {s['qc'] / s['n']:>6.0%} "
                  f"{s['either'] / s['n']:>14.0%} {med:>14}")
        d = sorted(tot["delays"])
        rec = tot["anomaly"] / tot["n"]
        prec = (r["events"] - r["false_events"]) / r["events"] if r["events"] else 0.0
        fp_day = r["false_events"] / (max(n_st, 1) * days)
        print(f"{'tổng':<12} {tot['n']:>5} {rec:>10.0%} {tot['qc'] / tot['n']:>6.0%} "
              f"{tot['either'] / tot['n']:>14.0%} {(d[len(d) // 2] if d else 0):>14.1f}")
        print(f"\nSự kiện bất thường: {r['events']} · trùng nhãn {r['events'] - r['false_events']} "
              f"(precision {prec:.0%}) · báo động giả {r['false_events']} ≈ {fp_day:.2f} /trạm/ngày")
        metrics = {
            "event_recall": round(rec, 4), "event_precision": round(prec, 4),
            "event_f1": round(2 * prec * rec / (prec + rec), 4) if prec + rec else 0.0,
            "recall_with_qc": round(tot["either"] / tot["n"], 4),
            "delay_min": round(d[len(d) // 2], 2) if d else None, "fp_per_station_day": round(fp_day, 3),
            "events": len(labels), "alarms": r["events"], "false_alarms": r["false_events"],
            "recall_by_type": {t: (round(s["anomaly"] / s["n"], 4) if s["n"] else None)
                               for t, s in r["by_type"].items()},
            "recall_qc_by_type": {t: (round(s["qc"] / s["n"], 4) if s["n"] else None)
                                  for t, s in r["by_type"].items()},
        }
        if not a.no_db:
            await conn.execute(SQL_TABLE)
            run_id = now.strftime("online-%Y%m%dT%H%M%SZ")
            meta = {"hours": round((now - t0).total_seconds() / 3600, 2), "stations": n_st,
                    "scenario": a.scenario}
            await conn.execute(
                "INSERT INTO detector_evaluations (run_id, split, detector, label, metrics, meta) "
                "VALUES ($1, 'online', 'pipeline', 'Pipeline (simulator, end-to-end)', $2::jsonb, $3::jsonb)",
                run_id, json.dumps(metrics), json.dumps(meta))
            print(f"DB: đã lưu {run_id} vào detector_evaluations")
    finally:
        await conn.close()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hours", type=float, default=3.0, help="xét nhãn bắt đầu trong N giờ qua")
    ap.add_argument("--scenario", default="simulator")
    ap.add_argument("--no-db", action="store_true", help="không lưu kết quả")
    a = ap.parse_args()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(main_async(a))


if __name__ == "__main__":
    sys.exit(main())
