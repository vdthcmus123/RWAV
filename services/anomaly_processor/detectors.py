"""Phát hiện bất thường — tầng 2 của mục 8 RWAV.md (logic thuần, không Kafka/DB -> test được).

| #  | Detector            | Điều kiện                                                  | Điểm (score)          |
|----|---------------------|------------------------------------------------------------|-----------------------|
| D1 | Ngưỡng cố định      | vượt ngưỡng tuyệt đối của biến (RULES)                     | giá trị / ngưỡng      |
| D2 | Climatology z-score | z = (x − mean[tháng, giờ]) / max(std, sàn); |z| > 3          | |z|                   |
| D3 | Percentile          | x > p99 hoặc x < p01 của khí hậu nền (cùng tháng, giờ)      | vượt × (p99 − p50)    |
| D8 | Bất thường kéo dài  | z trung bình theo giờ cùng dấu, |z| > 2, liên tục ≥ N giờ   | số giờ                |
| D4 | EWMA + CUSUM        | trên z trừ nền chậm 7 ngày (ml.py)                          | ≥ 1 là vượt           |
| D6 | Half-Space Trees    | mô hình online trên 5 đặc trưng (ml.py)                     | 0–1                   |
| D7 | Isolation Forest    | huấn luyện offline, chấm online bằng numpy (ml.py)          | phân vị 0–1           |

Hai chế độ quyết định (config/detectors.yaml, `mode`):
  rules     (tuần 7)  bất thường ⇔ D1 ∨ D8 ∨ (D2 ∧ D3 ở ≥ 2 bản ghi liên tiếp) ∨ |z| ≥ 4 (chỉ biến gần chuẩn)
  ensemble  (tuần 9)  tổng phiếu có trọng số của D1, D2, D3, D4, D6, D7, D8 ≥ ngưỡng, hoặc một detector rất mạnh
                      (D1, |z| ≥ 4, D4/D6/D7 vượt ngưỡng cao). Trọng số và ngưỡng chọn bằng thực nghiệm
                      (scripts/evaluate_detectors.py). D4/D6/D7 luôn được tính và ghi vào `detectors`.

Phân loại (mục 8.3): `persistent` nếu D8; `drift` nếu D4 báo mà |z| còn dưới ngưỡng (trôi dần);
`level_shift` nếu đã ≥ 3 bản ghi liên tiếp bất thường cùng dấu; còn lại `spike`.
Chống lặp: cùng (nguồn, trạm, biến, loại, dấu) chỉ phát lại sau COOLDOWN hoặc khi độ lệch
tăng thêm ≥ 1 đơn vị z; `persistent` phát ở mốc N, 2N, 3N… giờ.

Giữ an toàn trước dữ liệu lỗi: biến bị QC gắn lý do (range/spike/stuck/spatial) thì bỏ qua — tầng 1 (QC)
phải loại lỗi cảm biến trước để không biến thành "bất thường khí tượng".
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from rwav_common.schemas import AnomalyEvent, Observation
from services.anomaly_processor.ml import (
    FEATURES,
    D4Config,
    D4State,
    EnsembleConfig,
    FeatureBuilder,
    HalfSpaceTrees,
    HSTConfig,
    IForestScorer,
    d4_sign,
    d4_update,
    d7_vector,
    ensemble_decide,
)

VN_OFFSET = timedelta(hours=7)
NAMESPACE = uuid.UUID("6f1c2a52-6d3e-4f0e-9f8e-52a7a1e0b7a1")


@dataclass(frozen=True)
class MetricRule:
    """Cấu hình detector cho một biến."""

    d1_high: float | None = None   # ngưỡng tuyệt đối phía cao
    d1_low: float | None = None    # ngưỡng tuyệt đối phía thấp
    clim: bool = True              # dùng D2/D3/D8
    sides: str = "both"            # "both" | "high" (biến lệch phải: chỉ xét phía cao)
    std_floor: float = 0.5         # sàn độ lệch chuẩn (tránh chia cho std quá nhỏ khi ít năm dữ liệu)


# D1: ngưỡng tuyệt đối theo văn bản (QĐ 18/2021: nắng nóng đặc biệt gay gắt ≥ 39 °C; gió giật cấp 8 ≥ 62 km/h;
# PM2.5 trung bình giờ ≥ 150 µg/m³ ứng với VN_AQI ≥ 200 – mức "Rất xấu").
# Lượng mưa chưa đưa vào: giá trị realtime là tổng theo bước 15 phút/1 giờ, không so được trực tiếp với
# khí hậu nền theo giờ; cảnh báo mưa dùng tổng 24 giờ ở alert-manager (tuần 8).
RULES: dict[str, MetricRule] = {
    "temperature_2m": MetricRule(d1_high=39.0, d1_low=4.0, std_floor=0.8),
    "relative_humidity_2m": MetricRule(std_floor=4.0),
    "surface_pressure": MetricRule(std_floor=0.8),
    "wind_gusts_10m": MetricRule(d1_high=62.0, sides="high", std_floor=3.0),
    "pm2_5": MetricRule(d1_high=150.0, sides="high", std_floor=5.0),
}


@dataclass
class Config:
    z_threshold: float = 3.0
    z_strong: float = 4.0
    persist_z: float = 2.0
    persist_hours: int = 6
    min_samples: int = 20          # số mẫu tối thiểu của ô khí hậu nền (tháng, giờ)
    cooldown: timedelta = timedelta(hours=1)
    level_shift_count: int = 3
    confirm_count: int = 2         # số bản ghi liên tiếp cần cho D2 ∧ D3 (chế độ rules)
    mode: str = "rules"            # "rules" | "ensemble"
    ml: bool = True                # tính D4, D6
    d4: D4Config = field(default_factory=D4Config)
    hst: HSTConfig = field(default_factory=HSTConfig)
    ensemble: EnsembleConfig = field(default_factory=EnsembleConfig)


@dataclass(frozen=True)
class ClimStats:
    mean: float
    std: float
    p01: float | None
    p50: float | None
    p99: float | None
    n: int


class Climatology:
    """(trạm, biến, tháng, giờ VN) -> thống kê khí hậu nền."""

    def __init__(self, table: dict[tuple[str, str, int, int], ClimStats] | None = None) -> None:
        self.table = table or {}

    @classmethod
    def from_rows(cls, rows) -> Climatology:
        t: dict[tuple[str, str, int, int], ClimStats] = {}
        for r in rows:
            if r["mean"] is None or r["metric"] not in RULES:
                continue
            t[(r["station_id"], r["metric"], int(r["month"]), int(r["hour"]))] = ClimStats(
                float(r["mean"]), float(r["std"] or 0.0),
                None if r["p01"] is None else float(r["p01"]), None if r["p50"] is None else float(r["p50"]),
                None if r["p99"] is None else float(r["p99"]), int(r["n_samples"] or 0))
        return cls(t)

    def __len__(self) -> int:
        return len(self.table)

    def get(self, station_id: str, metric: str, t: datetime) -> ClimStats | None:
        local = t + VN_OFFSET
        return self.table.get((station_id, metric, local.month, local.hour))


@dataclass
class Detection:
    """Kết quả các detector cho một (bản ghi, biến)."""

    value: float
    expected: float | None = None
    z: float | None = None
    d1: float | None = None          # tỉ lệ so với ngưỡng (≥ 1 là vượt)
    d3: float | None = None          # vượt percentile bao nhiêu lần (p99−p50); > 0 là vượt
    persist_h: int = 0
    d4: float | None = None          # điểm EWMA/CUSUM (≥ 1 là vượt)
    d4_sign: int = 0
    d6: float | None = None          # điểm Half-Space Trees 0–1
    d7: float | None = None          # điểm Isolation Forest (phân vị 0–1), khi có mô hình
    features: object = None          # vector đặc trưng (numpy) khi có z
    point_rules: bool = False        # quyết định theo chế độ rules
    point_ensemble: bool = False     # quyết định theo ensemble
    metric: str = ""

    def sign(self) -> int:
        if self.z is not None and self.z != 0:
            return 1 if self.z > 0 else -1
        return 1 if (self.expected is None or self.value >= self.expected) else -1


def evaluate(metric: str, value: float, clim: ClimStats | None, cfg: Config) -> Detection:
    """Chạy D1, D2, D3 cho một giá trị (D8 cần trạng thái -> ở AnomalyEngine)."""
    rule = RULES[metric]
    det = Detection(value=value)
    if rule.d1_high is not None and value >= rule.d1_high:
        det.d1 = value / rule.d1_high
    elif rule.d1_low is not None and value <= rule.d1_low:
        det.d1 = (rule.d1_low + 10) / (value + 10)  # > 1 khi càng lạnh (dịch +10 để tránh chia 0)
    if rule.clim and clim is not None and clim.n >= cfg.min_samples:
        det.expected = clim.mean
        z = (value - clim.mean) / max(clim.std, rule.std_floor)
        if rule.sides == "high":
            z = max(z, 0.0)
        det.z = z
        if clim.p99 is not None and clim.p50 is not None and value > clim.p99:
            det.d3 = (value - clim.p99) / max(clim.p99 - clim.p50, rule.std_floor)
        elif rule.sides == "both" and clim.p01 is not None and clim.p50 is not None and value < clim.p01:
            det.d3 = (clim.p01 - value) / max(clim.p50 - clim.p01, rule.std_floor)
    elif rule.d1_high is not None:
        det.expected = rule.d1_high if det.d1 else None
    return det


@dataclass
class _HourTrack:
    """Theo dõi trung bình z theo từng giờ để tính chuỗi giờ bất thường liên tục (D8)."""

    hour: int | None = None          # epoch giờ đang gom
    zsum: float = 0.0
    zn: int = 0
    streak: int = 0                  # số giờ ĐÃ ĐÓNG liên tiếp có |z̄| > ngưỡng, cùng dấu
    streak_sign: int = 0
    last_emit_level: int = 0

    def add(self, hour: int, z: float, thr: float) -> int:
        """Thêm z của bản ghi thuộc giờ `hour`; trả về số giờ liên tục (kể cả giờ hiện tại nếu đang vượt)."""
        if self.hour is None:
            self.hour = hour
        if hour > self.hour:
            self._close(thr)
            if hour - self.hour > 1:  # thiếu giờ: chuỗi liên tục bị cắt
                self.streak, self.streak_sign, self.last_emit_level = 0, 0, 0
            self.hour = hour
        elif hour < self.hour:  # bản ghi đến trễ của giờ cũ: không tính lại chuỗi
            return self.current(thr)
        self.zsum += z
        self.zn += 1
        return self.current(thr)

    def _close(self, thr: float) -> None:
        zbar = self.zsum / self.zn if self.zn else 0.0
        sign = 1 if zbar > 0 else -1
        if abs(zbar) > thr and (self.streak == 0 or sign == self.streak_sign):
            self.streak += 1
        elif abs(zbar) > thr:
            self.streak = 1  # đổi dấu: bắt đầu chuỗi mới
            self.last_emit_level = 0
        else:
            self.streak = 0
            self.last_emit_level = 0
        self.streak_sign = sign if abs(zbar) > thr else 0
        self.zsum, self.zn = 0.0, 0

    def current(self, thr: float) -> int:
        zbar = self.zsum / self.zn if self.zn else 0.0
        sign = 1 if zbar > 0 else -1
        if abs(zbar) > thr and (self.streak == 0 or sign == self.streak_sign):
            return self.streak + 1
        return self.streak

    def sign(self) -> int:
        if self.zn:
            return 1 if self.zsum > 0 else -1
        return self.streak_sign


@dataclass
class _KeyState:
    track: _HourTrack = field(default_factory=_HourTrack)
    run: int = 0                     # số bản ghi liên tiếp bất thường (D2/D3/D1)
    run_sign: int = 0
    d4: D4State = field(default_factory=D4State)
    last_emit: dict[tuple[str, int], tuple[datetime, float]] = field(default_factory=dict)


class AnomalyEngine:
    """Giữ trạng thái theo (nguồn, trạm, biến) và trả về các AnomalyEvent cần phát cho một Observation."""

    def __init__(self, clim: Climatology, cfg: Config | None = None,
                 neighbors: dict[str, list[str]] | None = None, record: bool = False,
                 iforest: IForestScorer | None = None) -> None:
        self.clim = clim
        self.cfg = cfg or Config()
        self.state: dict[tuple[str, str, str], _KeyState] = {}
        self.features = FeatureBuilder(neighbors)
        self.hst: dict[tuple[str, str], HalfSpaceTrees] = {}
        self.iforest = iforest             # D7, nạp từ data/models/iforest.npz nếu có
        self.record = record               # giữ chi tiết từng biến (dùng cho đánh giá)
        self.details: list[Detection] = []

    def _ml(self, obs: Observation, metric: str, det: Detection, st: _KeyState) -> None:
        if det.z is None or not self.cfg.ml:
            return
        x = self.features.build(obs.source, obs.station_id, metric, obs.event_time, det.z)
        det.features = x
        det.d4 = d4_update(st.d4, obs.event_time, det.z, self.cfg.d4)
        det.d4_sign = d4_sign(st.d4)
        model = self.hst.get((obs.source, metric))
        if model is None:
            model = self.hst[(obs.source, metric)] = HalfSpaceTrees(len(FEATURES), self.cfg.hst)
        det.d6 = model.score_learn(x)
        if self.iforest is not None and metric in self.iforest:
            det.d7 = self.iforest.score(metric, d7_vector(x, obs.event_time))

    def _ensemble(self, metric: str, det: Detection, use_d8: bool = True) -> bool:
        c, e = self.cfg, self.cfg.ensemble
        z = det.z
        flags = {
            "d1": bool(det.d1),
            "d2": z is not None and abs(z) > c.z_threshold,
            "d3": (det.d3 or 0) > 0,
            "d4": (det.d4 or 0) >= e.d4_threshold,
            "d6": (det.d6 or 0) >= e.d6_threshold,
            "d7": (det.d7 or 0) >= e.d7_threshold,
            "d8": use_d8 and det.persist_h >= c.persist_hours,
        }
        strong = (flags["d1"] or (e.d8_strong and flags["d8"]) or (det.d4 or 0) >= e.d4_strong
                  or (det.d6 or 0) >= e.d6_strong or (det.d7 or 0) >= e.d7_strong
                  or (z is not None and abs(z) >= e.z_strong and RULES[metric].sides == "both"))
        return ensemble_decide(flags, strong, e)

    def reset_source(self, source: str) -> int:
        """Quên trạng thái detector của một nguồn (replay bắt đầu lại từ đầu)."""
        from rwav_common.clock import drop_source_keys

        return sum(drop_source_keys(d, source) for d in (self.state, self.hst, self.features.hist,
                                                          self.features.latest))

    def process(self, obs: Observation) -> list[AnomalyEvent]:
        out: list[AnomalyEvent] = []
        bad_metrics = {r.split(":", 1)[1] for r in obs.qc_reasons if ":" in r}
        hour = int(obs.event_time.timestamp() // 3600)
        if self.record:
            self.details = []
        for metric, value in obs.metrics.items():
            if metric not in RULES or value is None or not math.isfinite(value) or metric in bad_metrics:
                continue
            det = evaluate(metric, value, self.clim.get(obs.station_id, metric, obs.event_time), self.cfg)
            st = self.state.setdefault((obs.source, obs.station_id, metric), _KeyState())
            if det.z is not None:
                det.persist_h = st.track.add(hour, det.z, self.cfg.persist_z)
            self._ml(obs, metric, det, st)

            d2 = det.z is not None and abs(det.z) > self.cfg.z_threshold
            flagged = d2 and (det.d3 or 0) > 0
            # |z| rất lớn chỉ đủ một mình với biến gần chuẩn; biến lệch phải (bụi, gió giật) cần D2 ∧ D3
            strong = det.z is not None and abs(det.z) >= self.cfg.z_strong and RULES[metric].sides == "both"
            sgn = det.sign()
            if flagged or strong or det.d1:
                st.run = st.run + 1 if st.run_sign == sgn else 1
                st.run_sign = sgn
            else:
                st.run, st.run_sign = 0, 0
            # D2 ∧ D3 phải lặp lại ở ≥ 2 bản ghi liên tiếp (giảm báo động giả do nhiễu; hiện tượng thật kéo dài);
            # D1 hoặc |z| rất lớn thì phát ngay
            det.point_rules = bool(det.d1) or strong or (flagged and st.run >= self.cfg.confirm_count)
            det.point_ensemble = self._ensemble(metric, det)
            persistent = det.persist_h >= self.cfg.persist_hours
            if self.cfg.mode == "ensemble":
                # D8 là một phiếu của ensemble (đánh giá theo điểm), nhưng sự kiện `persistent` phát theo
                # nhánh riêng bên dưới -> sự kiện điểm chỉ xét các detector còn lại
                point = det.point_ensemble and self._ensemble(metric, det, use_d8=False)
            else:
                point = det.point_rules
            if self.record:
                det.metric = metric
                self.details.append(det)
            if persistent and not point:
                sgn = st.track.sign()

            if persistent:
                level = det.persist_h // self.cfg.persist_hours
                if level > st.track.last_emit_level:
                    st.track.last_emit_level = level
                    out.append(self._event(obs, metric, det, "persistent", sgn))
                    continue
            if point:
                drift = (det.d4 or 0) >= 1.0 and abs(det.z or 0) <= self.cfg.z_threshold and not det.d1
                if drift:
                    sgn = det.d4_sign or sgn
                typ = ("drift" if drift else
                       "level_shift" if st.run >= self.cfg.level_shift_count else "spike")
                if self._cooldown_ok(st, typ, sgn, obs.event_time, self._strength(det)):
                    out.append(self._event(obs, metric, det, typ, sgn))
        return out

    @staticmethod
    def _strength(det: Detection) -> float:
        if det.z is not None:
            return abs(det.z)
        return 3.0 * (det.d1 or 0.0)

    def _cooldown_ok(self, st: _KeyState, typ: str, sgn: int, t: datetime, strength: float) -> bool:
        key = (typ, sgn)
        last = st.last_emit.get(key)
        if last is not None and t - last[0] < self.cfg.cooldown and strength < last[1] + 1.0:
            return False
        st.last_emit[key] = (t, strength)
        return True

    def _event(self, obs: Observation, metric: str, det: Detection, typ: str, sgn: int) -> AnomalyEvent:
        detectors: dict[str, float] = {}
        if det.d1 is not None:
            detectors["d1_ratio"] = round(det.d1, 3)
        if det.z is not None:
            detectors["d2_z"] = round(det.z, 3)
        if det.d3 is not None:
            detectors["d3_excess"] = round(det.d3, 3)
        if det.persist_h:
            detectors["d8_hours"] = float(det.persist_h)
        if det.d4 is not None:
            detectors["d4_score"] = round(det.d4, 3)
        if det.d6 is not None:
            detectors["d6_score"] = round(det.d6, 3)
        if det.d7 is not None:
            detectors["d7_score"] = round(det.d7, 4)
        deviation = det.z if det.z is not None else sgn * (det.d1 or 0.0)
        aid = uuid.uuid5(NAMESPACE, f"{obs.source}|{obs.station_id}|{metric}|{obs.event_time.isoformat()}|{typ}")
        return AnomalyEvent(
            anomaly_id=aid, station_id=obs.station_id, source=obs.source, event_time=obs.event_time,
            metric=metric, value=round(det.value, 3),
            expected=round(det.expected if det.expected is not None else det.value, 3),
            deviation=round(deviation, 3), score=round(self._strength(det), 3),
            detectors=detectors, anomaly_type=typ, trace_id=obs.trace_id,
        )
