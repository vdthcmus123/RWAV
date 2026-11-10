"""Đánh giá detector trên dữ liệu thật + bất thường bơm có nhãn (mục 14.1 RWAV.md). Logic thuần (numpy/pandas).

Bơm nhãn (giá trị gốc là số liệu ERA5/CAMS thật, σ = độ lệch chuẩn khí hậu nền của ô tháng × giờ):
    spike       ±(4–8)·σ tại 1 giờ
    level_shift +(3–5)·σ không đổi trong 12–48 giờ
    drift       cộng tuyến tính 0 → (4–6)·σ trong 24–72 giờ
    stuck       giữ nguyên giá trị đầu trong 6–24 giờ (lỗi cảm biến; thuộc tầng QC — báo để tham khảo)
    persistent  +(2–3)·σ liên tục 2–5 ngày (đợt nóng/lạnh, ô nhiễm kéo dài)
Biến chỉ xét phía cao (gió giật, PM2.5) chỉ bơm dương; độ ẩm bị chặn [1, 100] nên chọn dấu còn chỗ.

Chỉ số:
    theo điểm   precision / recall / F1 trên từng giờ (giờ nằm trong cửa sổ nhãn là dương)
    theo sự kiện  nhãn được phát hiện nếu có cờ trong [bắt đầu, kết thúc + 2 giờ]; cờ liên tiếp (cách ≤ 3 giờ)
                  gộp thành một "báo động", báo động không chạm cửa sổ nhãn (± dung sai) là báo động giả
    trễ phát hiện  số giờ từ lúc bắt đầu nhãn tới cờ đầu tiên (trung vị, trên các nhãn được phát hiện)
    FP/trạm/ngày   số báo động giả / (số trạm × số ngày)
Lưu ý: số liệu thật có những đợt thời tiết cực đoan thật; detector báo chúng sẽ bị tính là báo động giả,
nên precision ở đây là cận dưới.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

TYPES = ["spike", "level_shift", "drift", "stuck", "persistent"]
TOL_BEFORE_H = 1
TOL_AFTER_H = 2
MERGE_GAP_H = 3


@dataclass(frozen=True)
class InjectConfig:
    every_days: float = 20.0       # trung bình 1 nhãn / chuỗi (trạm × biến) mỗi N ngày
    min_gap_h: int = 72            # khoảng cách tối thiểu giữa hai nhãn của cùng chuỗi
    warmup_days: int = 14          # không bơm (và không chấm) trong thời gian mô hình online khởi động
    seed: int = 7


def inject(values: np.ndarray, sigma: np.ndarray, sides: str, metric: str, rng: np.random.Generator,
           cfg: InjectConfig) -> tuple[np.ndarray, list[dict]]:
    """Bơm nhãn vào một chuỗi giờ liên tục. Trả về (chuỗi mới, danh sách nhãn {type, start, end, magnitude})."""
    x = values.astype(np.float64).copy()
    n = len(x)
    labels: list[dict] = []
    t = cfg.warmup_days * 24 + int(rng.integers(0, int(cfg.every_days * 24)))
    while t < n - 1:
        typ = TYPES[int(rng.integers(0, len(TYPES)))]
        if typ == "spike":
            dur, mag = 1, rng.uniform(4, 8)
        elif typ == "level_shift":
            dur, mag = int(rng.integers(12, 49)), rng.uniform(3, 5)
        elif typ == "drift":
            dur, mag = int(rng.integers(24, 73)), rng.uniform(4, 6)
        elif typ == "stuck":
            dur, mag = int(rng.integers(6, 25)), 0.0
        else:
            dur, mag = int(rng.integers(48, 121)), rng.uniform(2, 3)
        end = min(n, t + dur)
        seg = slice(t, end)
        if np.isnan(x[seg]).any() or np.isnan(sigma[seg]).any():
            t = end + cfg.min_gap_h
            continue
        sign = 1.0
        if sides == "both":
            sign = 1.0 if rng.random() < 0.5 else -1.0
            if metric == "relative_humidity_2m":
                sign = -1.0 if np.nanmean(x[seg]) > 60 else 1.0
        if typ == "stuck":
            x[seg] = x[t]
        elif typ == "drift":
            ramp = np.linspace(1.0 / (end - t), 1.0, end - t)
            x[seg] = x[seg] + sign * mag * sigma[seg] * ramp
        else:
            x[seg] = x[seg] + sign * mag * sigma[seg]
        if metric == "relative_humidity_2m":
            x[seg] = np.clip(x[seg], 1, 100)
        elif sides == "high":
            x[seg] = np.maximum(x[seg], 0)
        labels.append({"type": typ, "start": t, "end": end - 1, "magnitude": round(float(sign * mag), 2)})
        t = end + cfg.min_gap_h + int(rng.exponential(cfg.every_days * 24))
    return x, labels


# ---------------------------------------------------------------- chấm điểm một chuỗi
def _runs(flags: np.ndarray, gap: int) -> list[tuple[int, int]]:
    """Gộp các vị trí True cách nhau ≤ gap thành (đầu, cuối)."""
    idx = np.flatnonzero(flags)
    if len(idx) == 0:
        return []
    out = []
    s = p = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - p > gap:
            out.append((s, p))
            s = i
        p = i
    out.append((s, p))
    return out


def score_series(flags: np.ndarray, labels: list[dict], valid: np.ndarray) -> dict:
    """Đếm TP/FP/FN theo điểm và theo sự kiện cho một chuỗi. `valid` = giờ được chấm (ngoài khởi động, có dữ liệu)."""
    n = len(flags)
    f = flags & valid
    truth = np.zeros(n, dtype=bool)
    for lab in labels:
        truth[lab["start"]:lab["end"] + 1] = True
    tp = int((f & truth).sum())
    fp = int((f & ~truth).sum())
    fn = int((~f & truth & valid).sum())
    zone = np.zeros(n, dtype=bool)
    det_by_type: dict[str, list[int]] = {k: [0, 0] for k in TYPES}
    delays: list[float] = []
    ev_tp = 0
    for lab in labels:
        a, b = lab["start"], min(n - 1, lab["end"] + TOL_AFTER_H)
        zone[max(0, lab["start"] - TOL_BEFORE_H):b + 1] = True
        hit = np.flatnonzero(f[a:b + 1])
        det_by_type[lab["type"]][1] += 1
        if len(hit):
            ev_tp += 1
            det_by_type[lab["type"]][0] += 1
            delays.append(float(hit[0]))
    alarms = _runs(f, MERGE_GAP_H)
    false_alarms = sum(1 for s, e in alarms if not zone[s:e + 1].any())
    return {"tp": tp, "fp": fp, "fn": fn, "ev_tp": ev_tp, "ev_n": len(labels), "alarms": len(alarms),
            "false_alarms": false_alarms, "delays": delays, "by_type": det_by_type}


def summarize(parts: list[dict], station_days: float) -> dict:
    tp = sum(p["tp"] for p in parts)
    fp = sum(p["fp"] for p in parts)
    fn = sum(p["fn"] for p in parts)
    ev_tp = sum(p["ev_tp"] for p in parts)
    ev_n = sum(p["ev_n"] for p in parts)
    alarms = sum(p["alarms"] for p in parts)
    fa = sum(p["false_alarms"] for p in parts)
    delays = [d for p in parts for d in p["delays"]]
    by_type: dict[str, list[int]] = {k: [0, 0] for k in TYPES}
    for p in parts:
        for k, (a, b) in p["by_type"].items():
            by_type[k][0] += a
            by_type[k][1] += b
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    ev_rec = ev_tp / ev_n if ev_n else 0.0
    ev_prec = (alarms - fa) / alarms if alarms else 0.0
    return {
        "precision": round(prec, 4), "recall": round(rec, 4), "f1": round(_f1(prec, rec), 4),
        "event_precision": round(ev_prec, 4), "event_recall": round(ev_rec, 4),
        "event_f1": round(_f1(ev_prec, ev_rec), 4),
        "delay_h": round(float(np.median(delays)), 2) if delays else None,
        "fp_per_station_day": round(fa / station_days, 4) if station_days else None,
        "alarms": alarms, "false_alarms": fa, "events": ev_n, "events_detected": ev_tp,
        "recall_by_type": {k: (round(a / b, 4) if b else None) for k, (a, b) in by_type.items()},
    }


def _f1(p: float, r: float) -> float:
    return 2 * p * r / (p + r) if p + r else 0.0


# ---------------------------------------------------------------- ensemble dạng vector (khớp ml.ensemble_decide)
def ensemble_vector(df: pd.DataFrame, p: dict) -> np.ndarray:
    """Khớp DetectorEngine._ensemble. df cần cột z, d1, d3, d4, d6, d7 (tuỳ), persist_h, both."""
    z = df["z"].abs().fillna(0).to_numpy()
    d4 = df["d4"].fillna(0).to_numpy()
    d6 = df["d6"].fillna(0).to_numpy()
    d7 = df["d7"].fillna(0).to_numpy() if "d7" in df else np.zeros(len(df))
    flags = {
        "d1": df["d1"].notna().to_numpy(),
        "d2": z > p["z_thr"],
        "d3": (df["d3"].fillna(0) > 0).to_numpy(),
        "d4": d4 >= p["ens_d4_thr"],
        "d6": d6 >= p["ens_d6_thr"],
        "d7": d7 >= p["ens_d7_thr"],
        "d8": (df["persist_h"] >= p["persist_h"]).to_numpy(),
    }
    votes = sum(p["weights"].get(k, 0.0) * v.astype(float) for k, v in flags.items())
    strong = (flags["d1"] | (d4 >= p["d4_strong"]) | (d6 >= p["d6_strong"]) | (d7 >= p["d7_strong"])
              | ((z >= p["z_strong"]) & df["both"].to_numpy()))
    if p.get("d8_strong"):
        strong |= flags["d8"]
    return strong | (votes >= p["vote"])


# ---------------------------------------------------------------- D7 Isolation Forest
class IForestDetector:
    """Một Isolation Forest cho mỗi biến, huấn luyện trên đặc trưng của một năm (không dùng nhãn)."""

    def __init__(self, n_estimators: int = 200, seed: int = 0) -> None:
        self.n_estimators = n_estimators
        self.seed = seed
        self.models: dict[str, object] = {}
        self.ref: dict[str, np.ndarray] = {}

    def fit(self, metric: str, X: np.ndarray) -> None:
        from sklearn.ensemble import IsolationForest

        m = IsolationForest(n_estimators=self.n_estimators, max_samples=512, random_state=self.seed)
        m.fit(X)
        self.models[metric] = m
        self.ref[metric] = np.sort(-m.score_samples(X))

    def score(self, metric: str, X: np.ndarray) -> np.ndarray:
        """Điểm = phân vị của độ bất thường so với dữ liệu huấn luyện (0–1)."""
        raw = -self.models[metric].score_samples(X)
        ref = self.ref[metric]
        return np.searchsorted(ref, raw, side="right") / len(ref)

    def export(self) -> dict[str, np.ndarray]:
        """Mảng numpy cho ml.IForestScorer (chấm online không cần scikit-learn)."""
        out: dict[str, np.ndarray] = {}
        for metric, model in self.models.items():
            trees = [e.tree_ for e in model.estimators_]
            feats = model.estimators_features_
            width = max(t.node_count for t in trees)
            shape = (len(trees), width)
            feature = np.full(shape, -1, dtype=np.int16)
            thr = np.zeros(shape, dtype=np.float64)
            left = np.full(shape, -1, dtype=np.int32)
            right = np.full(shape, -1, dtype=np.int32)
            n = np.zeros(shape, dtype=np.int32)
            for i, (t, fmap) in enumerate(zip(trees, feats, strict=True)):
                k = t.node_count
                f = t.feature[:k]
                feature[i, :k] = np.where(f >= 0, np.asarray(fmap)[np.maximum(f, 0)], -1)
                thr[i, :k] = t.threshold[:k]
                left[i, :k] = t.children_left[:k]
                right[i, :k] = t.children_right[:k]
                n[i, :k] = t.n_node_samples[:k]
            out[f"{metric}/feature"] = feature
            out[f"{metric}/threshold"] = thr
            out[f"{metric}/left"] = left
            out[f"{metric}/right"] = right
            out[f"{metric}/n"] = n
            out[f"{metric}/max_samples"] = np.array(model.max_samples_)
            ref = self.ref[metric]                      # = 2^(−E[h]/c) trên dữ liệu huấn luyện, đã sắp xếp
            q = np.linspace(0, 1, min(len(ref), 20001))
            out[f"{metric}/ref"] = np.quantile(ref, q)
        return out
