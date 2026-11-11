"""Detector tuần 9: D4 (EWMA + CUSUM), D6 (Half-Space Trees, online), đặc trưng đa biến, ensemble.

Logic thuần (numpy), không Kafka/DB -> test được và dùng chung cho anomaly-processor lẫn script đánh giá.
D7 (Isolation Forest): huấn luyện offline bằng scikit-learn (evaluation.py, scripts/evaluate_detectors.py), xuất ra
data/models/iforest.npz; anomaly-processor chấm điểm online bằng numpy (IForestScorer) nếu có file.

Đặc trưng (mục 8.2 RWAV.md), tính cho mỗi (nguồn, trạm, biến) tại thời điểm t:
    z      độ lệch so với khí hậu nền cùng tháng, giờ (giá trị hiện tại đã chuẩn hoá theo trạm/mùa/giờ)
    dz1    z(t) − z(t − 1 giờ)      dz3   z(t) − z(t − 3 giờ)      dz24   z(t) − z(t − 24 giờ)
    dnb    z(t) − trung vị z của tối đa 5 trạm lân cận (cùng nguồn, cùng biến, số liệu ≤ 90 phút)
    sin/cos giờ trong ngày, sin/cos ngày trong năm (chỉ D7 dùng; z đã khử mùa và giờ)
Thiếu số liệu quá khứ hoặc lân cận -> 0 (trung tính).

D4  r = z − m,  m là trung bình trượt chậm của z (hằng số thời gian 7 ngày) -> bỏ phần "thời tiết đang lạnh/nóng
    cả tuần", giữ thay đổi mới. EWMA nhanh của r (τ 3 giờ) và CUSUM hai phía trên r (k, h). Điểm =
    max(|EWMA| / giới hạn, CUSUM / h); ≥ 1 là bất thường. Mọi hệ số theo thời gian thực nên dữ liệu 10 giây
    hay 1 giờ cho cùng hành vi. Hợp cho level shift và trôi dần (drift).
D6  Half-Space Trees (Tan, Ting & Liu, IJCAI 2011) — cùng thuật toán với `river.anomaly.HalfSpaceTrees`, cài lại
    bằng numpy (vector hoá theo cây) để image nhẹ và kết quả tái lập được bằng seed. Một mô hình cho mỗi
    (nguồn, biến), dùng chung giữa các trạm vì đặc trưng đã chuẩn hoá theo trạm. Học liên tục: khối lượng
    "tham chiếu" là cửa sổ trước, cửa sổ hiện tại đang đếm; đổi vai mỗi `window` bản ghi.
    Điểm ∈ [0, 1] = min(1, log2(cửa sổ · 2^h / (khối lượng · 2^độ sâu)) / h) — càng cao càng lạ (bản ghi bình
    thường ~0,1; bản ghi lạ bị cô lập ở nhánh nông, khối lượng nhỏ -> gần 1).
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

VN_OFFSET = timedelta(hours=7)
FEATURES = ["z", "dz1", "dz3", "dz24", "dnb"]
TIME_FEATURES = ["hsin", "hcos", "dsin", "dcos"]


# ---------------------------------------------------------------- đặc trưng
@dataclass
class _ZHistory:
    """Lịch sử z theo giờ (giá trị cuối của mỗi giờ) để tính chênh lệch 1/3/24 giờ."""

    by_hour: dict[int, float] = field(default_factory=dict)
    order: deque = field(default_factory=deque)

    def put(self, hour: int, z: float) -> None:
        if hour not in self.by_hour:
            self.order.append(hour)
        self.by_hour[hour] = z
        while self.order and self.order[0] < hour - 26:
            self.by_hour.pop(self.order.popleft(), None)

    def lag(self, hour: int, k: int) -> float | None:
        return self.by_hour.get(hour - k)


class FeatureBuilder:
    """Tính vector đặc trưng; giữ lịch sử z theo khoá và z mới nhất của từng trạm để so với lân cận."""

    def __init__(self, neighbors: dict[str, list[str]] | None = None, max_age: timedelta = timedelta(minutes=90)):
        self.neighbors = neighbors or {}
        self.max_age = max_age
        self.hist: dict[tuple[str, str, str], _ZHistory] = {}
        self.latest: dict[tuple[str, str, str], tuple[datetime, float]] = {}

    def build(self, source: str, station: str, metric: str, t: datetime, z: float) -> np.ndarray:
        hour = int(t.timestamp() // 3600)
        key = (source, station, metric)
        h = self.hist.setdefault(key, _ZHistory())
        lags = []
        for k in (1, 3, 24):
            old = h.lag(hour, k)
            lags.append(0.0 if old is None else z - old)
        h.put(hour, z)
        self.latest[key] = (t, z)
        nb = []
        for other in self.neighbors.get(station, []):
            got = self.latest.get((source, other, metric))
            if got is not None and abs((t - got[0]).total_seconds()) <= self.max_age.total_seconds():
                nb.append(got[1])
        dnb = z - _median(nb) if nb else 0.0
        return np.array([z, *lags, dnb], dtype=np.float64)


def _median(xs: list[float]) -> float:
    """Trung vị cho danh sách nhỏ (≤ 5 lân cận) — nhanh hơn np.median ~15 lần ở cỡ này."""
    s = sorted(xs)
    n = len(s)
    return float(s[n // 2]) if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def time_features(t: datetime) -> np.ndarray:
    local = t + VN_OFFSET
    hr = 2 * math.pi * (local.hour + local.minute / 60) / 24
    doy = 2 * math.pi * (local.timetuple().tm_yday - 1) / 365.25
    return np.array([math.sin(hr), math.cos(hr), math.sin(doy), math.cos(doy)])


def nearest_neighbors(coords: dict[str, tuple[float, float]], k: int = 5,
                      max_km: float = 300.0) -> dict[str, list[str]]:
    """k trạm gần nhất (haversine) trong bán kính max_km."""
    ids = list(coords)
    out: dict[str, list[str]] = {}
    for a in ids:
        la1, lo1 = map(math.radians, coords[a])
        dist = []
        for b in ids:
            if b == a:
                continue
            la2, lo2 = map(math.radians, coords[b])
            h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
            d = 2 * 6371 * math.asin(math.sqrt(h))
            if d <= max_km:
                dist.append((d, b))
        out[a] = [b for _, b in sorted(dist)[:k]]
    return out


# ---------------------------------------------------------------- D4 EWMA + CUSUM
@dataclass(frozen=True)
class D4Config:
    slow_tau_h: float = 168.0      # trung bình nền chậm của z (7 ngày)
    fast_tau_h: float = 3.0        # EWMA nhanh của phần dư
    ewma_limit: float = 1.6        # giới hạn kiểm soát của EWMA (đơn vị z)
    cusum_k: float = 0.75          # độ lệch cho phép mỗi giờ
    cusum_h: float = 10.0          # ngưỡng tích luỹ (z·giờ)
    reset_gap_h: float = 6.0       # khoảng trống dài hơn -> khởi động lại trạng thái
    warmup_h: float = 24.0         # chưa đủ lịch sử để có nền chậm thì chưa chấm điểm


@dataclass
class D4State:
    t: datetime | None = None
    age_h: float = 0.0
    slow: float = 0.0
    fast: float = 0.0
    pos: float = 0.0
    neg: float = 0.0


def d4_update(st: D4State, t: datetime, z: float, cfg: D4Config) -> float | None:
    """Cập nhật trạng thái, trả về điểm D4 (≥ 1: bất thường) hoặc None khi đang khởi động."""
    if st.t is None or (t - st.t).total_seconds() / 3600 > cfg.reset_gap_h or t < st.t:
        if st.t is None or t >= st.t:
            st.t, st.age_h, st.slow, st.fast, st.pos, st.neg = t, 0.0, z, 0.0, 0.0, 0.0
        return None
    dt = (t - st.t).total_seconds() / 3600
    st.t = t
    if dt <= 0:
        return None
    st.age_h += dt
    r = z - st.slow                                         # phần dư so với nền chậm TRƯỚC khi cập nhật nền
    st.slow += (1 - math.exp(-dt / cfg.slow_tau_h)) * (z - st.slow)
    st.fast += (1 - math.exp(-dt / cfg.fast_tau_h)) * (r - st.fast)
    w = min(dt, 1.0)                                        # CUSUM theo giờ: dữ liệu dày không cộng dồn nhanh hơn
    st.pos = max(0.0, st.pos + w * (r - cfg.cusum_k))
    st.neg = max(0.0, st.neg + w * (-r - cfg.cusum_k))
    if st.age_h < cfg.warmup_h:
        return None
    score = max(abs(st.fast) / cfg.ewma_limit, max(st.pos, st.neg) / cfg.cusum_h)
    if max(st.pos, st.neg) >= cfg.cusum_h:                  # báo động -> đặt lại CUSUM (chuẩn của biểu đồ CUSUM)
        st.pos = st.neg = 0.0
    return score


def d4_sign(st: D4State) -> int:
    if st.pos > st.neg:
        return 1
    if st.neg > st.pos:
        return -1
    return 1 if st.fast >= 0 else -1


# ---------------------------------------------------------------- D6 Half-Space Trees
@dataclass(frozen=True)
class HSTConfig:
    n_trees: int = 25
    height: int = 8
    window: int = 1000
    size_limit: float = 0.1        # dừng khi khối lượng < size_limit · window (như bài báo gốc)
    squash: float = 4.0            # đưa đặc trưng về (0, 1) bằng 0,5 + 0,5·tanh(x / squash)
    seed: int = 42


class HalfSpaceTrees:
    def __init__(self, n_features: int, cfg: HSTConfig | None = None) -> None:
        self.cfg = cfg or HSTConfig()
        c = self.cfg
        rng = np.random.default_rng(c.seed)
        n_nodes = 2 ** (c.height + 1) - 1
        n_internal = 2 ** c.height - 1
        self.dim = np.zeros((c.n_trees, n_internal), dtype=np.int64)
        self.thr = np.zeros((c.n_trees, n_internal))
        for t in range(c.n_trees):
            s = rng.uniform(0, 1, n_features)
            span = 2 * np.maximum(s, 1 - s)
            lo, hi = s - span, s + span
            self._grow(t, 0, lo.copy(), hi.copy(), rng)
        self.ref = np.zeros((c.n_trees, n_nodes))
        self.latest = np.zeros((c.n_trees, n_nodes))
        self.count = 0
        self.ready = False
        self._rows = np.arange(c.n_trees)

    def _grow(self, t: int, node: int, lo: np.ndarray, hi: np.ndarray, rng) -> None:
        if node >= self.dim.shape[1]:
            return
        q = int(rng.integers(0, len(lo)))
        mid = (lo[q] + hi[q]) / 2
        self.dim[t, node], self.thr[t, node] = q, mid
        hl, lh = hi.copy(), lo.copy()
        hl[q] = mid
        lh[q] = mid
        self._grow(t, 2 * node + 1, lo, hl, rng)
        self._grow(t, 2 * node + 2, lh, hi, rng)

    def _scale(self, x: np.ndarray) -> np.ndarray:
        return 0.5 + 0.5 * np.tanh(x / self.cfg.squash)

    def _path(self, x: np.ndarray) -> np.ndarray:
        h = self.cfg.height
        path = np.zeros((self.cfg.n_trees, h + 1), dtype=np.int64)
        node = np.zeros(self.cfg.n_trees, dtype=np.int64)
        for d in range(h):
            right = x[self.dim[self._rows, node]] > self.thr[self._rows, node]
            node = 2 * node + 1 + right
            path[:, d + 1] = node
        return path

    def score_learn(self, x: np.ndarray) -> float | None:
        """Chấm điểm theo khối lượng tham chiếu rồi học bản ghi; None khi chưa có cửa sổ tham chiếu đầu tiên."""
        c = self.cfg
        path = self._path(self._scale(np.asarray(x, dtype=np.float64)))
        score = None
        if self.ready:
            mass = self.ref[self._rows[:, None], path]                       # (cây, độ sâu)
            small = mass < c.size_limit * c.window
            small[:, -1] = True                                                # dừng muộn nhất ở lá
            stop = small.argmax(axis=1)
            m = mass[self._rows, stop]
            s = float(np.mean((m + 1.0) * 2.0 ** stop))
            top = c.window * 2.0 ** c.height
            score = min(1.0, max(0.0, math.log2(top / s)) / c.height)
        self.latest[self._rows[:, None], path] += 1
        self.count += 1
        if self.count % c.window == 0:
            self.ref, self.latest = self.latest, np.zeros_like(self.latest)
            self.ready = True
        return score


# ---------------------------------------------------------------- D7 Isolation Forest (chấm điểm online)
def _avg_path(n: np.ndarray) -> np.ndarray:
    """c(n) — độ dài đường đi trung bình của cây tìm kiếm nhị phân không thành công (Liu et al., 2008)."""
    n = np.asarray(n, dtype=np.float64)
    out = np.zeros_like(n)
    m = n > 2
    out[m] = 2.0 * (np.log(n[m] - 1.0) + np.euler_gamma) - 2.0 * (n[m] - 1.0) / n[m]
    out[n == 2] = 1.0
    return out


class IForestScorer:
    """Chấm điểm Isolation Forest bằng numpy từ mô hình đã huấn luyện offline (scripts/evaluate_detectors.py).

    File .npz chứa, cho mỗi biến m: m/feature, m/threshold, m/left, m/right, m/n (mảng [cây, nút], −1 = lá),
    m/max_samples, m/ref (phân vị điểm trên dữ liệu huấn luyện). Không cần scikit-learn khi chạy online.
    Điểm trả về là phân vị so với dữ liệu huấn luyện (0–1): 0,999 nghĩa là lạ hơn 99,9 % số giờ bình thường.
    """

    def __init__(self, arrays: dict[str, np.ndarray]) -> None:
        self.models: dict[str, dict[str, np.ndarray]] = {}
        for key, arr in arrays.items():
            metric, name = key.split("/", 1)
            self.models.setdefault(metric, {})[name] = arr
        for m in self.models.values():
            m["rows"] = np.arange(m["feature"].shape[0])
            m["depth_max"] = int(np.ceil(np.log2(max(int(m["max_samples"]), 2)))) + 1
            m["c"] = float(_avg_path(np.array([float(m["max_samples"])]))[0])

    @classmethod
    def load(cls, path) -> IForestScorer:
        with np.load(path) as z:
            return cls({k: z[k] for k in z.files})

    def __contains__(self, metric: str) -> bool:
        return metric in self.models

    def raw(self, metric: str, x: np.ndarray) -> float:
        m = self.models[metric]
        x = np.asarray(x, dtype=np.float32)              # scikit-learn so sánh trên float32
        rows = m["rows"]
        node = np.zeros(len(rows), dtype=np.int64)
        depth = np.zeros(len(rows))
        for _ in range(m["depth_max"]):
            left = m["left"][rows, node]
            leaf = left < 0
            if leaf.all():
                break
            go_left = x[np.maximum(m["feature"][rows, node], 0)] <= m["threshold"][rows, node]
            nxt = np.where(go_left, left, m["right"][rows, node])
            node = np.where(leaf, node, nxt)
            depth += ~leaf
        h = depth + _avg_path(m["n"][rows, node])
        return float(2.0 ** (-h.mean() / m["c"]))

    def score(self, metric: str, x: np.ndarray) -> float:
        ref = self.models[metric]["ref"]
        return float(np.searchsorted(ref, self.raw(metric, x), side="right") / len(ref))


def d7_vector(features: np.ndarray, t: datetime) -> np.ndarray:
    return np.concatenate([np.clip(features, -8, 8), time_features(t)])


# ---------------------------------------------------------------- ensemble
DETECTORS = ["d1", "d2", "d3", "d4", "d6", "d7", "d8"]


@dataclass(frozen=True)
class EnsembleConfig:
    """Bất thường khi tổng phiếu có trọng số ≥ vote, hoặc một detector có điểm rất cao (mục 8.2)."""

    weights: dict[str, float] = field(default_factory=lambda: {"d1": 1.0, "d2": 0.5, "d3": 0.0, "d4": 0.5,
                                                                "d6": 1.5, "d7": 1.0, "d8": 0.5})
    vote: float = 2.0
    d4_threshold: float = 1.5      # phiếu D4
    z_strong: float = 99.0         # |z| (chỉ biến gần chuẩn); 99 = tắt
    d4_strong: float = 99.0
    d6_threshold: float = 0.4      # phiếu D6
    d6_strong: float = 0.6
    d7_threshold: float = 0.99     # phiếu D7 (phân vị so với dữ liệu huấn luyện)
    d7_strong: float = 0.999
    d8_strong: bool = False        # D8 một mình đủ để báo (sự kiện `persistent` vẫn phát theo nhánh riêng)


def ensemble_votes(flags: dict[str, bool], cfg: EnsembleConfig) -> float:
    return sum(cfg.weights.get(k, 0.0) for k, v in flags.items() if v)


def ensemble_decide(flags: dict[str, bool], strong: bool, cfg: EnsembleConfig) -> bool:
    return strong or ensemble_votes(flags, cfg) >= cfg.vote
