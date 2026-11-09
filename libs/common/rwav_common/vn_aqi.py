"""VN_AQI theo Quyết định 1459/QĐ-TCMT (12/11/2019) cho bụi PM2.5 và PM10.

AQI giờ của bụi dùng giá trị NowCast tính từ 12 giá trị trung bình 1 giờ gần nhất:
  c1 = giờ hiện tại, c2 = giờ trước, ..., c12.
  w* = c_min / c_max  (trên các giờ có số liệu);  w = w* nếu w* > 1/2, ngược lại w = 1/2.
  NowCast = Σ w^(i−1)·c_i / Σ w^(i−1)   (giờ thiếu số liệu có trọng số 0).
  Chỉ tính được khi có ít nhất 2 trong 3 giá trị c1, c2, c3.
  (Khi w = 1/2 và đủ 12 giờ, công thức chuẩn hoá này ≈ Σ (1/2)^i·c_i như trong văn bản.)
AQI thông số = nội suy tuyến tính theo bảng BP_i; VN_AQI = max các thông số.

Ghi chú: bản PDF trích xuất được không giữ nguyên công thức cho trường hợp w* ≤ 1/2;
mã này dùng w = 1/2 theo phương pháp NowCast chuẩn — cần đối chiếu văn bản gốc khi viết báo cáo.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

I_BREAKS = (0, 50, 100, 150, 200, 300, 400, 500)
BP = {
    "pm2_5": (0, 25, 50, 80, 150, 250, 350, 500),
    "pm10": (0, 50, 150, 250, 350, 420, 500, 600),
}
LEVELS = (  # (cận trên, nhãn, màu)
    (50, "Tốt", "#00e400"),
    (100, "Trung bình", "#ffff00"),
    (150, "Kém", "#ff7e00"),
    (200, "Xấu", "#ff0000"),
    (300, "Rất xấu", "#8f3f97"),
    (500, "Nguy hại", "#7e0023"),
)


def sub_index(conc: float | None, pollutant: str) -> int | None:
    """AQI của một thông số từ nồng độ (µg/m³). Vượt BP cao nhất -> 500."""
    if conc is None or not math.isfinite(conc) or conc < 0:
        return None
    bp = BP[pollutant]
    if conc >= bp[-1]:
        return 500
    for i in range(len(bp) - 1):
        if bp[i] <= conc <= bp[i + 1]:
            lo, hi = bp[i], bp[i + 1]
            return round((I_BREAKS[i + 1] - I_BREAKS[i]) / (hi - lo) * (conc - lo) + I_BREAKS[i])
    return None


def nowcast(hourly: Sequence[float | None]) -> float | None:
    """`hourly` = [c1, c2, ..., c12] (c1 = giờ hiện tại), None = thiếu số liệu."""
    c = list(hourly[:12]) + [None] * max(0, 12 - len(hourly))
    if sum(v is not None for v in c[:3]) < 2:
        return None
    present = [v for v in c if v is not None]
    cmax, cmin = max(present), min(present)
    w_star = cmin / cmax if cmax > 0 else 1.0
    w = w_star if w_star > 0.5 else 0.5
    num = sum(w ** i * v for i, v in enumerate(c) if v is not None)
    den = sum(w ** i for i, v in enumerate(c) if v is not None)
    return num / den


def aqi_hour(pm25_hourly: Sequence[float | None] | None, pm10_hourly: Sequence[float | None] | None) -> int | None:
    parts = []
    if pm25_hourly is not None:
        parts.append(sub_index(nowcast(pm25_hourly), "pm2_5"))
    if pm10_hourly is not None:
        parts.append(sub_index(nowcast(pm10_hourly), "pm10"))
    parts = [p for p in parts if p is not None]
    return max(parts) if parts else None


def level(aqi: float | None) -> tuple[str, str] | None:
    if aqi is None:
        return None
    for hi, label, color in LEVELS:
        if aqi <= hi:
            return label, color
    return LEVELS[-1][1], LEVELS[-1][2]


class HourlyBuckets:
    """Trung bình theo giờ của một chuỗi (dùng để có c1..c12 khi dữ liệu đến dày hơn 1 giờ/lần)."""

    def __init__(self, keep_hours: int = 13) -> None:
        self.keep = keep_hours
        self.sums: dict[int, list[float]] = {}  # hour_epoch -> [tổng, số mẫu]

    def add(self, epoch_s: float, value: float | None) -> None:
        if value is None:
            return
        h = int(epoch_s // 3600)
        s = self.sums.setdefault(h, [0.0, 0])
        s[0] += value
        s[1] += 1
        for old in [k for k in self.sums if k <= h - self.keep]:
            del self.sums[old]

    def set_hour(self, hour_epoch: int, mean: float, n: int = 1) -> None:
        self.sums[hour_epoch] = [mean * n, n]

    def series(self, epoch_s: float) -> list[float | None]:
        """[c1..c12] kết thúc ở giờ chứa `epoch_s`."""
        h = int(epoch_s // 3600)
        out = []
        for k in range(12):
            s = self.sums.get(h - k)
            out.append(s[0] / s[1] if s and s[1] else None)
        return out
