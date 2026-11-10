"""Đánh giá và so sánh detector bất thường (tuần 9, mục 14.1 RWAV.md).

Quy trình (tái lập được bằng seed):
  1. Trạm có ERA5 đủ nhiều năm (mặc định ≥ 10 năm trước năm kiểm tra). Khí hậu nền tính lại TỪ DỮ LIỆU TRƯỚC năm
     kiểm tra (ERA5 1995 → năm-1; CAMS bỏ năm kiểm tra) để không "nhìn trộm" năm được chấm.
  2. Hai năm: năm validation (mặc định 2023) để chọn ngưỡng/trọng số, năm test (2024) để báo cáo.
     Mỗi năm: số liệu thật theo giờ của 5 biến + bơm bất thường có nhãn (services/anomaly_processor/evaluation.py).
  3. Cho dữ liệu chạy qua đúng AnomalyEngine của anomaly-processor theo thứ tự thời gian (mọi trạm đan xen,
     để đặc trưng "lệch so với trạm lân cận" đúng như online). Ghi điểm của D1, D2, D3, D4, D6, D8.
  4. D7 Isolation Forest: huấn luyện trên đặc trưng năm validation (không dùng nhãn), chấm năm test.
  5. Ngưỡng D4/D6/D7 và trọng số ensemble chọn để tối đa F1 theo sự kiện trên năm validation; áp nguyên cho test.

Kết quả: bảng in ra màn hình + data/eval/detector_eval.json, data/eval/detector_eval.csv, data/eval/labels_<năm>.csv
và bảng `detector_evaluations` trong TimescaleDB (bỏ qua bằng --no-db) để trang Bất thường hiển thị.

  pip install scikit-learn            # một lần (cho D7)
  python scripts/evaluate_detectors.py
  python scripts/evaluate_detectors.py --stations VN-HN-001,VN-DN-001 --no-db   # nhanh hơn
  python scripts/evaluate_detectors.py --load-json        # chỉ nạp data/eval/detector_eval.json có sẵn vào DB
Thời gian chạy: ~6–10 phút cho 15 trạm (3 lượt chạy engine + chọn ngưỡng); --stations để chạy nhanh.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))
sys.path.insert(0, str(REPO))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from rwav_common.climatology import compute_climatology  # noqa: E402
from rwav_common.schemas import Observation  # noqa: E402
from rwav_common.stations import load_stations  # noqa: E402
from services.anomaly_processor.detectors import RULES, AnomalyEngine, Climatology, ClimStats, Config  # noqa: E402
from services.anomaly_processor.evaluation import (  # noqa: E402
    IForestDetector,
    InjectConfig,
    ensemble_vector,
    inject,
    score_series,
    summarize,
)
from services.anomaly_processor.ml import (  # noqa: E402
    FEATURES,
    D4Config,
    EnsembleConfig,
    HalfSpaceTrees,
    HSTConfig,
    IForestScorer,
    d4_update,
    nearest_neighbors,
    time_features,
)

DATA = Path(os.environ.get("RWAV_DATA_DIR") or REPO / "data")
HISTORY = DATA / "history"
OUT = DATA / "eval"
MODELS = DATA / "models"
METRICS = list(RULES)                    # temperature_2m, relative_humidity_2m, surface_pressure, wind_gusts_10m, pm2_5
SOURCE = "replay"

# Detector đơn lẻ trong bảng (tên hiển thị); "rules" = quyết định tuần 7, "ensemble" = tuần 9
DETECTORS = [
    ("d1", "D1 Ngưỡng cố định"),
    ("d2", "D2 Climatology z-score"),
    ("d3", "D3 Percentile"),
    ("d4", "D4 EWMA/CUSUM"),
    ("d6", "D6 Half-Space Trees"),
    ("d7", "D7 Isolation Forest"),
    ("d8", "D8 Bất thường kéo dài"),
    ("rules", "Luật tuần 7"),
    ("ensemble", "Ensemble (tuần 9)"),
]


# ---------------------------------------------------------------- dữ liệu
def load_dataset(name: str, sid: str) -> pd.DataFrame | None:
    folder = HISTORY / name / sid
    files = sorted(folder.glob("*.parquet")) if folder.exists() else []
    if not files:
        return None
    df = pd.concat([pd.read_parquet(f) for f in files]).sort_index()
    idx = pd.DatetimeIndex(df.index)
    df.index = idx.tz_convert("UTC") if idx.tz else idx.tz_localize("UTC")
    return df[~df.index.duplicated()]


def era5_years(sid: str) -> set[int]:
    folder = HISTORY / "era5" / sid
    return {int(f.stem) for f in folder.glob("*.parquet") if f.stem.isdigit()} if folder.exists() else set()


def climatology_for(sid: str, era5: pd.DataFrame, cams: pd.DataFrame | None, test_year: int) -> pd.DataFrame:
    parts = [compute_climatology(era5[era5.index.year < test_year], sid, min_samples=20)]
    if cams is not None:
        base = cams[(cams.index + pd.Timedelta(hours=7)).year != test_year]
        if len(base):
            parts.append(compute_climatology(base, sid, min_samples=20))
    c = pd.concat(parts)
    return c[c["metric"].isin(METRICS)]


def to_engine_clim(frames: list[pd.DataFrame]) -> Climatology:
    t = {}
    for c in frames:
        for r in c.itertuples(index=False):
            t[(r.station_id, r.metric, int(r.month), int(r.hour))] = ClimStats(
                float(r.mean), float(r.std), float(r.p01), float(r.p50), float(r.p99), int(r.n_samples))
    return Climatology(t)


def year_frame(era5: pd.DataFrame, cams: pd.DataFrame | None, year: int) -> pd.DataFrame:
    """Chuỗi giờ đầy đủ của năm (giờ VN) cho 5 biến; thiếu -> NaN."""
    start = pd.Timestamp(f"{year}-01-01", tz="UTC") - pd.Timedelta(hours=7)
    idx = pd.date_range(start, start + pd.DateOffset(years=1) - pd.Timedelta(hours=1), freq="h")
    out = pd.DataFrame(index=idx)
    for m in METRICS:
        src = cams if m in ("pm2_5", "pm10") else era5
        out[m] = src[m].reindex(idx) if src is not None and m in src else np.nan
    return out


def sigma_series(clim: Climatology, sid: str, metric: str, idx: pd.DatetimeIndex) -> np.ndarray:
    floor = RULES[metric].std_floor
    out = np.full(len(idx), np.nan)
    for i, t in enumerate(idx):
        s = clim.get(sid, metric, t.to_pydatetime())
        if s is not None:
            out[i] = max(s.std, floor)
    return out


# ---------------------------------------------------------------- chạy một năm
def run_year(year: int, stations, clim: Climatology, frames: dict[str, pd.DataFrame], neighbors, cfg: Config,
             inj: InjectConfig) -> tuple[pd.DataFrame, dict, pd.DataFrame]:
    rng = np.random.default_rng(inj.seed + year)
    data, labels, lab_rows = {}, {}, []
    for st in stations:
        df = frames[st.station_id].copy()
        for m in METRICS:
            sig = sigma_series(clim, st.station_id, m, df.index)
            x, labs = inject(df[m].to_numpy(), sig, RULES[m].sides, m, rng, inj)
            df[m] = x
            labels[(st.station_id, m)] = labs
            for lab in labs:
                lab_rows.append({"station_id": st.station_id, "metric": m, "anomaly_type": lab["type"],
                                 "start_time": df.index[lab["start"]], "end_time": df.index[lab["end"]],
                                 "magnitude": lab["magnitude"]})
        data[st.station_id] = df
    idx = next(iter(data.values())).index
    engine = AnomalyEngine(clim, cfg, neighbors=neighbors, record=True)
    rows = []
    t0 = time.perf_counter()
    for i, t in enumerate(idx):
        tp = t.to_pydatetime()
        for st in stations:
            vals = data[st.station_id].iloc[i]
            metrics = {m: float(vals[m]) for m in METRICS if not math.isnan(vals[m])}
            if not metrics:
                continue
            obs = Observation(station_id=st.station_id, source=SOURCE, event_time=tp, lat=st.lat, lon=st.lon,
                              metrics=metrics)
            engine.process(obs)
            for det in engine.details:
                rows.append((st.station_id, det.metric, i, det.z, det.d1, det.d3, det.d4, det.d6, det.persist_h,
                             det.point_rules, None if det.features is None else det.features))
    elapsed = time.perf_counter() - t0
    res = pd.DataFrame(rows, columns=["station_id", "metric", "i", "z", "d1", "d3", "d4", "d6", "persist_h",
                                      "rules", "features"])
    res["both"] = res["metric"].map(lambda m: RULES[m].sides == "both")
    res["time"] = idx[res["i"].to_numpy()]
    meta = {"records": len(idx) * len(stations), "metric_evals": len(res), "seconds": round(elapsed, 1),
            "labels": labels, "n_hours": len(idx)}
    return res, meta, pd.DataFrame(lab_rows)


def train_production_model(year: int, stations, clim, raw, neighbors, cfg: Config) -> Path:
    """Huấn luyện D7 trên số liệu THẬT (không bơm nhãn) của một năm và xuất .npz cho anomaly-processor."""
    frames = {st.station_id: year_frame(*raw[st.station_id], year) for st in stations}
    res, _, _ = run_year(year, stations, clim, frames, neighbors, cfg, InjectConfig(every_days=1e9))
    ifd = IForestDetector()
    for m in METRICS:
        ok = (res["metric"] == m) & res["z"].notna()
        if ok.sum() > 1000:
            ifd.fit(m, d7_matrix(res[ok]))
    path = MODELS / "iforest.npz"
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, **ifd.export())
    return path


def d7_matrix(res: pd.DataFrame) -> np.ndarray:
    """Giống ml.d7_vector: 5 đặc trưng (cắt ±8) + sin/cos giờ và ngày trong năm."""
    feats = np.stack([f if f is not None else np.zeros(len(FEATURES)) for f in res["features"]])
    tf = np.stack([time_features(t.to_pydatetime()) for t in res["time"]])
    return np.hstack([np.clip(feats, -8, 8), tf])


# ---------------------------------------------------------------- chấm điểm
def flags_for(res: pd.DataFrame, det: str, p: dict) -> np.ndarray:
    z = res["z"].abs().fillna(0).to_numpy()
    if det == "d1":
        return res["d1"].notna().to_numpy()
    if det == "d2":
        return z > p["z_thr"]
    if det == "d3":
        return (res["d3"].fillna(0) > 0).to_numpy()
    if det == "d4":
        return (res["d4"].fillna(0) >= p["d4_thr"]).to_numpy()
    if det == "d6":
        return (res["d6"].fillna(0) >= p["d6_thr"]).to_numpy()
    if det == "d7":
        return (res["d7"].fillna(0) >= p["d7_thr"]).to_numpy()
    if det == "d8":
        return (res["persist_h"] >= p["persist_h"]).to_numpy()
    if det == "rules":
        return res["rules"].to_numpy(dtype=bool)
    if det == "ensemble":
        return ensemble_vector(res, p)
    raise KeyError(det)


def evaluate(res: pd.DataFrame, meta: dict, flags: np.ndarray, warmup_h: int, n_stations: int) -> dict:
    parts = []
    n = meta["n_hours"]
    if "groups" not in meta:  # (trạm, biến) -> (vị trí dòng, chỉ số giờ, mặt nạ hợp lệ), tính một lần
        meta["groups"] = []
        for (sid, m), g in res.groupby(["station_id", "metric"], sort=False):
            ii = g["i"].to_numpy()
            valid = np.zeros(n, dtype=bool)
            valid[ii] = True
            valid[:warmup_h] = False
            meta["groups"].append((sid, m, g.index.to_numpy(), ii, valid))
    for sid, m, rows, ii, valid in meta["groups"]:
        f = np.zeros(n, dtype=bool)
        f[ii] = flags[rows]
        parts.append(score_series(f, meta["labels"].get((sid, m), []), valid))
    days = (n - warmup_h) / 24
    return summarize(parts, n_stations * days)


def tune(res: pd.DataFrame, meta: dict, base: dict, warmup_h: int, n_st: int) -> dict:
    """Chọn ngưỡng từng detector và cấu hình ensemble tối đa F1 theo sự kiện trên năm validation."""
    p = dict(base)

    def best(det: str, key: str, grid) -> None:
        scored = []
        for v in grid:
            q = {**p, key: v}
            s = evaluate(res, meta, flags_for(res, det, q), warmup_h, n_st)
            scored.append((s["event_f1"], -v if det != "d7" else v, v))
        p[key] = max(scored)[2]
        print(f"   chọn {key} = {p[key]} (F1 sự kiện {max(scored)[0]:.3f})")

    best("d4", "d4_thr", [0.8, 1.0, 1.2, 1.5, 2.0, 2.5])
    best("d6", "d6_thr", [0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.6])
    has7 = "d7" in res
    if has7:
        best("d7", "d7_thr", [0.95, 0.97, 0.98, 0.99, 0.995, 0.998, 0.999])
    p["ens_d4_thr"], p["ens_d6_thr"], p["ens_d7_thr"] = p["d4_thr"], p["d6_thr"], p["d7_thr"]
    # Ensemble: leo đồi theo từng tham số (coordinate ascent), mục tiêu F1 sự kiện rồi F1 theo giờ
    space: dict[str, list] = {
        "w_d2": [0.5, 1.0, 1.5], "w_d3": [0.0, 0.5, 1.0], "w_d4": [0.0, 0.5, 1.0, 1.5], "w_d6": [0.0, 0.5, 1.0, 1.5],
        "w_d7": [0.0, 1.0, 1.5, 2.0, 2.5] if has7 else [0.0], "w_d8": [0.0, 0.5, 1.0],
        "vote": [1.5, 2.0, 2.5, 3.0], "ens_d4_thr": [1.0, 1.5, 2.0], "ens_d6_thr": [0.3, 0.35, 0.4, 0.5],
        "ens_d7_thr": [0.98, 0.99, 0.995] if has7 else [p["d7_thr"]],
        "z_strong": [4.0, 5.0, 99.0], "d4_strong": [2.0, 3.0, 99.0], "d6_strong": [0.6, 0.7, 2.0],
        "d7_strong": [0.999, 0.9995, 2.0], "d8_strong": [False, True],
    }
    cur = {"w_d2": 1.0, "w_d3": 0.5, "w_d4": 0.5, "w_d6": 0.5, "w_d7": 1.5 if has7 else 0.0, "w_d8": 0.5,
           "vote": 2.0, "ens_d4_thr": p["ens_d4_thr"], "ens_d6_thr": p["ens_d6_thr"], "ens_d7_thr": p["ens_d7_thr"],
           "z_strong": p["z_strong"], "d4_strong": p["d4_strong"], "d6_strong": p["d6_strong"],
           "d7_strong": p["d7_strong"], "d8_strong": False}

    def params_of(c: dict) -> dict:
        w = {"d1": 1.0, **{k[2:]: v for k, v in c.items() if k.startswith("w_")}}
        return {**p, **{k: v for k, v in c.items() if not k.startswith("w_")}, "weights": w}

    cache: dict[tuple, tuple[float, float]] = {}

    def obj(c: dict) -> tuple[float, float]:
        key = tuple(sorted(c.items()))
        if key not in cache:
            s = evaluate(res, meta, flags_for(res, "ensemble", params_of(c)), warmup_h, n_st)
            cache[key] = (s["event_f1"], s["f1"])
        return cache[key]

    best_val = obj(cur)
    for _ in range(4):
        improved = False
        for k, opts in space.items():
            for v in opts:
                cand = {**cur, k: v}
                val = obj(cand)
                if val > best_val:
                    cur, best_val, improved = cand, val, True
        if not improved:
            break
    p.update(params_of(cur))
    print(f"   ensemble ({len(cache)} cấu hình): trọng số {p['weights']}, ngưỡng phiếu {p['vote']}, "
          f"D4/D6/D7 ≥ {p['ens_d4_thr']}/{p['ens_d6_thr']}/{p['ens_d7_thr']}, rất mạnh: |z| ≥ {p['z_strong']}, "
          f"D4 ≥ {p['d4_strong']}, D6 ≥ {p['d6_strong']}, D7 ≥ {p['d7_strong']}, D8 một mình: {p['d8_strong']} "
          f"(F1 sự kiện {best_val[0]:.3f}, theo giờ {best_val[1]:.3f})")
    return p


def throughput(cfg: Config, n: int = 20000) -> dict:
    """Bản ghi (biến) mỗi giây của từng detector — đo trên dữ liệu ngẫu nhiên."""
    from datetime import timedelta

    from services.anomaly_processor.detectors import evaluate as d123
    rng = np.random.default_rng(0)
    clim = ClimStats(25.0, 2.0, 20.0, 25.0, 30.0, 900)
    xs = rng.normal(25, 2, n)
    out = {}
    t0 = time.perf_counter()
    for x in xs:
        d123("temperature_2m", float(x), clim, cfg)
    out["d1"] = out["d2"] = out["d3"] = n / (time.perf_counter() - t0)
    from services.anomaly_processor.ml import D4State
    st = D4State()
    base = datetime(2024, 1, 1, tzinfo=UTC)
    t0 = time.perf_counter()
    for i, x in enumerate(xs):
        d4_update(st, base + timedelta(hours=i), float(x - 25) / 2, cfg.d4)
    out["d4"] = n / (time.perf_counter() - t0)
    hst = HalfSpaceTrees(len(FEATURES), cfg.hst)
    X = rng.normal(0, 1, (n, len(FEATURES)))
    t0 = time.perf_counter()
    for x in X:
        hst.score_learn(x)
    out["d6"] = n / (time.perf_counter() - t0)
    try:
        ifd = IForestDetector()
        Xf = rng.normal(0, 1, (5000, len(FEATURES) + 4))
        ifd.fit("m", Xf)
        scorer = IForestScorer(ifd.export())       # cách anomaly-processor chấm online (numpy, từng bản ghi)
        Xs = rng.normal(0, 1, (3000, len(FEATURES) + 4))
        t0 = time.perf_counter()
        for x in Xs:
            scorer.score("m", x)
        out["d7"] = len(Xs) / (time.perf_counter() - t0)
    except ImportError:
        pass
    return {k: round(v) for k, v in out.items()}


# ---------------------------------------------------------------- DB
SQL_TABLE = """
CREATE TABLE IF NOT EXISTS detector_evaluations (
    run_id     TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    split      TEXT NOT NULL,
    detector   TEXT NOT NULL,
    label      TEXT NOT NULL,
    metrics    JSONB NOT NULL,
    meta       JSONB,
    PRIMARY KEY (run_id, split, detector)
);
"""


async def save_db(run_id: str, result: dict) -> None:
    import asyncpg

    from rwav_common.settings import get_settings

    conn = await asyncpg.connect(get_settings().database_url, timeout=15)
    try:
        await conn.execute(SQL_TABLE)
        rows = []
        for split in ("validation", "test"):
            for r in result[split]:
                rows.append((run_id, split, r["detector"], r["label"], json.dumps(r["metrics"]),
                             json.dumps(result["meta"] if split == "test" else {})))
        await conn.executemany(
            "INSERT INTO detector_evaluations (run_id, split, detector, label, metrics, meta) "
            "VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb) ON CONFLICT (run_id, split, detector) DO UPDATE "
            "SET metrics = EXCLUDED.metrics, meta = EXCLUDED.meta, created_at = now()", rows)
    finally:
        await conn.close()


# ---------------------------------------------------------------- main
def fmt(v, pct=True):
    if v is None:
        return "—"
    return f"{v * 100:5.1f}" if pct else f"{v:.2f}"


def print_table(title: str, rows: list[dict]) -> None:
    print(f"\n{title}")
    print(f"{'Detector':<42} {'P':>6} {'R':>6} {'F1':>6} │ {'P sk':>6} {'R sk':>6} {'F1 sk':>6} │ "
          f"{'trễ (h)':>7} {'FP/trạm/ngày':>12}")
    for r in rows:
        m = r["metrics"]
        print(f"{r['label']:<42} {fmt(m['precision'])} {fmt(m['recall'])} {fmt(m['f1'])} │ "
              f"{fmt(m['event_precision'])} {fmt(m['event_recall'])} {fmt(m['event_f1'])} │ "
              f"{fmt(m['delay_h'], False):>7} {fmt(m['fp_per_station_day'], False):>12}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--val-year", type=int, default=2023)
    ap.add_argument("--test-year", type=int, default=2024)
    ap.add_argument("--min-years", type=int, default=10, help="số năm ERA5 tối thiểu trước năm validation")
    ap.add_argument("--stations", help="danh sách station_id, cách nhau bằng dấu phẩy")
    ap.add_argument("--every-days", type=float, default=20.0, help="mật độ nhãn: 1 nhãn / chuỗi mỗi N ngày")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--no-db", action="store_true")
    ap.add_argument("--no-d7", action="store_true", help="bỏ D7 (khi chưa cài scikit-learn)")
    ap.add_argument("--no-model", action="store_true", help="không xuất mô hình D7 cho anomaly-processor")
    ap.add_argument("--load-json", action="store_true", help="không tính lại: nạp data/eval/detector_eval.json vào DB")
    a = ap.parse_args()
    if a.load_json:
        path = OUT / "detector_eval.json"
        result = json.loads(path.read_text(encoding="utf-8"))
        asyncio.run(save_db(result["meta"]["run_id"], result))
        print(f"DB: đã nạp lượt {result['meta']['run_id']} từ {path}")
        return 0

    want = set(a.stations.split(",")) if a.stations else None
    stations = []
    for st in load_stations():
        if want and st.station_id not in want:
            continue
        yrs = era5_years(st.station_id)
        if a.test_year in yrs and a.val_year in yrs and len([y for y in yrs if y < a.val_year]) >= a.min_years:
            stations.append(st)
    if not stations:
        print("Không có trạm đủ dữ liệu ERA5. Chạy backfill_history.py hoặc giảm --min-years.")
        return 1
    print(f"Đánh giá {len(stations)} trạm · validation {a.val_year} · test {a.test_year} · "
          f"1 nhãn / chuỗi mỗi ~{a.every_days:g} ngày")

    clim_frames, raw = [], {}
    for st in stations:
        era5 = load_dataset("era5", st.station_id)
        cams = load_dataset("cams", st.station_id)
        raw[st.station_id] = (era5, cams)
        clim_frames.append(climatology_for(st.station_id, era5, cams, a.test_year))
    clim = to_engine_clim(clim_frames)
    print(f"Khí hậu nền (trước {a.test_year}): {len(clim):,} ô")
    neighbors = nearest_neighbors({s.station_id: (s.lat, s.lon) for s in stations})

    cfg = Config(mode="rules", min_samples=20)
    inj = InjectConfig(every_days=a.every_days, seed=a.seed)
    warmup_h = inj.warmup_days * 24
    base = {"z_thr": cfg.z_threshold, "z_strong": cfg.ensemble.z_strong, "d4_strong": cfg.ensemble.d4_strong,
            "d6_strong": cfg.ensemble.d6_strong, "persist_h": cfg.persist_hours, "d4_thr": 1.0,
            "d6_thr": cfg.ensemble.d6_threshold, "d7_thr": cfg.ensemble.d7_threshold,
            "d7_strong": cfg.ensemble.d7_strong,
            "weights": dict(cfg.ensemble.weights), "vote": cfg.ensemble.vote, "d8_strong": cfg.ensemble.d8_strong}

    runs = {}
    for split, year in (("validation", a.val_year), ("test", a.test_year)):
        frames = {st.station_id: year_frame(*raw[st.station_id], year) for st in stations}
        print(f"\n[{split} {year}] chạy AnomalyEngine…", flush=True)
        res, meta, labs = run_year(year, stations, clim, frames, neighbors, cfg, inj)
        n_lab = sum(len(v) for v in meta["labels"].values())
        print(f"   {meta['records']:,} bản ghi · {meta['metric_evals']:,} lượt (trạm × biến) · {n_lab} nhãn · "
              f"{meta['seconds']} s ({meta['metric_evals'] / max(meta['seconds'], 1e-9):,.0f} lượt/s)")
        runs[split] = (res, meta, labs)

    model_path = None
    if not a.no_d7:
        try:
            ifd = IForestDetector()
            res_v, res_t = runs["validation"][0], runs["test"][0]
            for m in METRICS:
                mv, mt = res_v["metric"] == m, res_t["metric"] == m
                okv = mv & res_v["z"].notna()
                ifd.fit(m, d7_matrix(res_v[okv]))
                for res, mask in ((res_v, mv & res_v["z"].notna()), (res_t, mt & res_t["z"].notna())):
                    res.loc[mask, "d7"] = ifd.score(m, d7_matrix(res[mask]))
            print("\nD7 Isolation Forest: huấn luyện trên đặc trưng năm validation (không nhãn), chấm năm test")
            if not a.no_model:
                model_path = train_production_model(a.val_year, stations, clim, raw, neighbors, cfg)
        except ImportError:
            print("\n(bỏ D7: chưa cài scikit-learn -> pip install scikit-learn)")

    print("\nChọn ngưỡng trên năm validation:")
    res_v, meta_v, _ = runs["validation"]
    params = tune(res_v, meta_v, base, warmup_h, len(stations))

    result: dict = {"meta": {}, "validation": [], "test": []}
    for split in ("validation", "test"):
        res, meta, labs = runs[split]
        for det, label in DETECTORS:
            if det == "d7" and "d7" not in res:
                continue
            m = evaluate(res, meta, flags_for(res, det, params), warmup_h, len(stations))
            result[split].append({"detector": det, "label": label, "metrics": m})
        print_table(f"== {split} {a.val_year if split == 'validation' else a.test_year} "
                    f"(P/R/F1 theo giờ │ theo sự kiện)", result[split])

    tp = throughput(replace(cfg, hst=HSTConfig()))
    res_t, meta_t, labs_t = runs["test"]
    print("\nRecall theo loại nhãn (test):")
    types = ["spike", "level_shift", "drift", "stuck", "persistent"]
    print(f"{'Detector':<42} " + " ".join(f"{t:>11}" for t in types))
    for r in result["test"]:
        rb = r["metrics"]["recall_by_type"]
        print(f"{r['label']:<42} " + " ".join(f"{fmt(rb[t]):>11}" for t in types))
    print("\nThông lượng (lượt trạm × biến / giây, 1 luồng):", tp)

    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    engine_rate = round(meta_t["metric_evals"] / max(meta_t["seconds"], 1e-9))   # cả engine (mọi detector)
    ens = EnsembleConfig(weights=params["weights"], vote=params["vote"], d4_threshold=params["ens_d4_thr"],
                         d6_threshold=params["ens_d6_thr"], d7_threshold=params["ens_d7_thr"],
                         z_strong=params["z_strong"], d4_strong=params["d4_strong"], d6_strong=params["d6_strong"],
                         d7_strong=params["d7_strong"], d8_strong=params["d8_strong"])
    result["meta"] = {
        "run_id": run_id, "val_year": a.val_year, "test_year": a.test_year,
        "stations": [s.station_id for s in stations], "metrics": METRICS, "seed": a.seed,
        "every_days": a.every_days, "labels_test": int(len(labs_t)),
        "label_counts": labs_t["anomaly_type"].value_counts().to_dict() if len(labs_t) else {},
        "records_test": meta_t["records"], "throughput": {**tp, "engine": engine_rate},
        "thresholds": {k: params[k] for k in ("d4_thr", "d6_thr", "d7_thr", "z_thr", "persist_h")},
        "model": str(model_path) if model_path else None,
        "ensemble": asdict(ens), "d4": asdict(D4Config()), "hst": asdict(HSTConfig()),
    }
    for r in result["test"]:
        r["metrics"]["throughput"] = tp.get(r["detector"], engine_rate)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "detector_eval.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str),
                                            encoding="utf-8")
    flat = [{"split": s, "detector": r["detector"], "label": r["label"],
             **{k: v for k, v in r["metrics"].items() if k != "recall_by_type"},
             **{f"recall_{k}": v for k, v in r["metrics"]["recall_by_type"].items()}}
            for s in ("validation", "test") for r in result[s]]
    pd.DataFrame(flat).to_csv(OUT / "detector_eval.csv", index=False)
    for split in ("validation", "test"):
        labs = runs[split][2]
        if len(labs):
            labs.to_csv(OUT / f"labels_{a.val_year if split == 'validation' else a.test_year}.csv", index=False)
    print(f"\nĐã ghi {OUT / 'detector_eval.json'} và detector_eval.csv")
    if model_path is not None:
        print(f"D7: đã lưu mô hình cho anomaly-processor -> {model_path} "
              "(docker compose restart anomaly-processor để nạp)")
    print("Cấu hình ensemble đề xuất (chép vào config/detectors.yaml, mục ensemble):")
    print("ensemble:\n" + "\n".join(f"  {k}: {json.dumps(v)}" for k, v in asdict(ens).items()))
    if not a.no_db:
        try:
            asyncio.run(save_db(run_id, result))
            print(f"DB: đã lưu lượt đánh giá {run_id} vào bảng detector_evaluations")
        except Exception as e:  # noqa: BLE001
            print(f"DB: không lưu được ({e}); dùng --no-db để bỏ qua")
    return 0


if __name__ == "__main__":
    sys.exit(main())
