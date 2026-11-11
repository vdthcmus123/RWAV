"""Bơm bất thường có nhãn vào dữ liệu simulator (tuần 9, mục 5.2 và 14.1 RWAV.md).

Mỗi giờ trung bình SIM_INJECT_PER_HOUR nhãn (phân phối Poisson), chọn ngẫu nhiên trạm, biến và loại:
    spike        ±(4–8)·σ ở 1 bản ghi
    level_shift  +(3–5)·σ trong 30–90 phút
    drift        cộng tuyến tính 0 → (4–6)·σ trong 1–3 giờ
    stuck        giữ nguyên giá trị trong 6,5–8 giờ (QC phát hiện "stuck" sau ≥ 6 giờ)
    persistent   +(2–3)·σ trong 6–9 giờ (D8 cần ≥ 6 giờ liên tục)
σ = độ lệch chuẩn khí hậu nền của trạm/biến/tháng/giờ (giống simulator). Biến chỉ có phía cao (gió giật,
PM2.5) bơm dương. Nhãn ghi vào bảng injected_anomalies (scenario = "simulator") để scripts/evaluate_online.py
so với sự kiện mà pipeline thật phát ra.
Thời lượng ngắn hơn bản offline vì simulator chạy theo thời gian thực.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

METRICS = {"temperature_2m": "both", "relative_humidity_2m": "both", "surface_pressure": "both",
           "wind_gusts_10m": "high", "pm2_5": "high"}
TYPES = ["spike", "level_shift", "drift", "stuck", "persistent"]


@dataclass
class Injection:
    station_id: str
    metric: str
    anomaly_type: str
    start: datetime
    end: datetime
    magnitude: float           # bội số σ, có dấu (stuck: 0)
    held: float | None = None  # giá trị bị "kẹt"
    applied: int = 0

    def factor(self, t: datetime) -> float:
        if self.anomaly_type == "drift":
            span = (self.end - self.start).total_seconds()
            return max(0.0, min(1.0, (t - self.start).total_seconds() / span)) if span > 0 else 1.0
        return 1.0


@dataclass
class Injector:
    stations: list[str]
    rate_per_hour: float
    interval_s: float
    seed: int | None = None
    active: list[Injection] = field(default_factory=list)
    created: list[Injection] = field(default_factory=list)   # nhãn mới, chờ ghi DB

    def __post_init__(self) -> None:
        self.rng = np.random.default_rng(self.seed)

    def _busy(self, sid: str, metric: str) -> bool:
        return any(a.station_id == sid and a.metric == metric for a in self.active)

    def plan(self, now: datetime) -> None:
        """Bỏ nhãn đã hết hạn, sinh nhãn mới theo tỉ lệ."""
        self.active = [a for a in self.active if a.end >= now]
        lam = self.rate_per_hour * self.interval_s / 3600
        for _ in range(int(self.rng.poisson(lam))):
            sid = self.stations[int(self.rng.integers(0, len(self.stations)))]
            metric = list(METRICS)[int(self.rng.integers(0, len(METRICS)))]
            if self._busy(sid, metric):
                continue
            typ = TYPES[int(self.rng.integers(0, len(TYPES)))]
            u = self.rng.uniform
            if typ == "spike":
                dur, mag = 0.0, u(4, 8)
            elif typ == "level_shift":
                dur, mag = u(30, 90), u(3, 5)
            elif typ == "drift":
                dur, mag = u(60, 180), u(4, 6)
            elif typ == "stuck":
                dur, mag = u(390, 480), 0.0
            else:
                dur, mag = u(360, 540), u(2, 3)
            sign = 1.0 if METRICS[metric] == "high" or self.rng.random() < 0.5 else -1.0
            inj = Injection(sid, metric, typ, now, now + timedelta(minutes=dur), round(sign * mag, 2))
            self.active.append(inj)
            self.created.append(inj)

    def apply(self, sid: str, values: dict[str, float | None], now: datetime, sigma) -> None:
        """Sửa `values` tại chỗ. sigma(metric) -> độ lệch chuẩn khí hậu nền hiện tại."""
        for a in self.active:
            if a.station_id != sid or a.metric not in values or values[a.metric] is None or now < a.start:
                continue
            v = float(values[a.metric])
            if a.anomaly_type == "stuck":
                if a.held is None:
                    a.held = v
                v = a.held
            else:
                v = v + a.magnitude * a.factor(now) * sigma(a.metric)
            if a.metric == "relative_humidity_2m":
                v = min(100.0, max(1.0, v))
            elif METRICS[a.metric] == "high":
                v = max(0.0, v)
            values[a.metric] = round(v, 2)
            a.applied += 1

    def add(self, sid: str, metric: str, typ: str, now: datetime, magnitude: float | None = None,
            minutes: float | None = None) -> Injection:
        """Bơm theo yêu cầu (trang Phát lại & Giả lập, lệnh control sim.inject). Độ lớn/thời lượng mặc định
        như bơm ngẫu nhiên."""
        if metric not in METRICS or typ not in TYPES:
            raise ValueError(f"không hỗ trợ {metric}/{typ}")
        default = {"spike": (0, 6), "level_shift": (60, 4), "drift": (120, 5), "stuck": (420, 0),
                   "persistent": (420, 2.5)}[typ]
        dur = default[0] if minutes is None else float(minutes)
        mag = default[1] if magnitude is None else float(magnitude)
        if METRICS[metric] == "high":
            mag = abs(mag)
        self.active = [a for a in self.active if not (a.station_id == sid and a.metric == metric)]
        inj = Injection(sid, metric, typ, now, now + timedelta(minutes=dur), round(0.0 if typ == "stuck" else mag, 2))
        self.active.append(inj)
        self.created.append(inj)
        return inj

    def take_created(self) -> list[Injection]:
        out, self.created = self.created, []
        return out
