// "Mức an toàn thời tiết": N yếu tố (hiện 8 -> bát giác; thêm phần tử vào FACTORS là thêm cạnh), mỗi yếu tố chấm 1–10 (10 = tốt/an toàn) bằng nội suy tuyến tính theo các mốc.
// Mốc bám theo ngưỡng chính thức khi có: nắng nóng 35/37/39 °C, rét hại 13 °C (QĐ 18/2021/QĐ-TTg),
// gió giật cấp 6/8/10 (39/62/89 km/h), mức VN_AQI (QĐ 1459/QĐ-TCMT), cường độ mưa theo WMO (2,5 / 7,6 / 50 mm/h),
// chỉ số nóng (heat index, NOAA: thận trọng 27 / rất thận trọng 32 / nguy hiểm 41 / cực kỳ nguy hiểm 54 °C),
// PM2.5 trung bình 24 giờ WHO 2021 = 15, QCVN 05:2023 = 50 µg/m³ (dùng giá trị giờ để tham khảo),
// độ lệch so với khí hậu nền |z| (1 / 2 / 3 độ lệch chuẩn).
import type { Metrics } from "./types";

export type Pt = [number, number];

export interface Factor {
  key: string;
  label: string;
  unit: string;
  decimals: number;
  points: Pt[];
  /** lấy giá trị thô từ số liệu mới nhất (+ z nhiệt độ nếu có) */
  pick: (m: Metrics, z: number | null) => number | null;
  hint: string;
}

export const FACTORS: Factor[] = [
  { key: "temp", label: "Nhiệt độ", unit: "°C", decimals: 1, hint: "Dễ chịu 20–28 °C; nắng nóng từ 35 °C, rét hại ≤ 13 °C",
    points: [[5, 1], [13, 3], [17, 7], [20, 10], [28, 10], [32, 7], [35, 5], [37, 3], [39, 1.5], [41, 1]],
    pick: (m) => num(m.temperature_2m) },
  { key: "heat", label: "Cảm giác nóng", unit: "°C", decimals: 1, hint: "Chỉ số nóng (nhiệt độ + độ ẩm): thận trọng từ 27, nguy hiểm từ 41 °C",
    points: [[27, 10], [32, 8], [41, 5], [54, 2], [60, 1]],
    pick: (m) => { const t = num(m.temperature_2m); const h = num(m.relative_humidity_2m); return t === null || h === null ? null : heatIndex(t, h); } },
  { key: "rh", label: "Độ ẩm", unit: "%", decimals: 0, hint: "Dễ chịu 45–65 %; quá khô hoặc quá ẩm đều giảm điểm",
    points: [[10, 1], [25, 4], [40, 9], [45, 10], [65, 10], [75, 8], [85, 6], [95, 3], [100, 2]],
    pick: (m) => num(m.relative_humidity_2m) },
  { key: "rain", label: "Mưa", unit: "mm/h", decimals: 1, hint: "Mưa 1 giờ qua: nhỏ < 2,5 · vừa < 7,6 · to ≥ 7,6 · rất to ≥ 50 mm/h",
    points: [[0, 10], [0.5, 9], [2.5, 7.5], [7.6, 5], [16, 3], [30, 2], [50, 1]],
    pick: (m) => num(m.precip_1h) ?? (num(m.precipitation) === null ? null : 0) },
  { key: "wind", label: "Gió giật", unit: "km/h", decimals: 0, hint: "Cấp 6 từ 39 km/h, cấp 8 từ 62 km/h, cấp 10 từ 89 km/h",
    points: [[0, 10], [20, 10], [39, 7], [50, 5], [62, 3], [75, 2], [89, 1]],
    pick: (m) => num(m.wind_gusts_10m) },
  { key: "air", label: "Không khí", unit: "AQI", decimals: 0, hint: "VN_AQI: Tốt ≤ 50 · Trung bình ≤ 100 · Kém ≤ 150 · Xấu ≤ 200",
    points: [[0, 10], [25, 10], [50, 8.5], [100, 6.5], [150, 4.5], [200, 3], [300, 1.5], [400, 1]],
    pick: (m) => num(m.aqi) },
  { key: "pm", label: "Bụi PM2.5", unit: "µg/m³", decimals: 0, hint: "WHO 2021: 15 µg/m³ (24 giờ) · QCVN 05:2023: 50 µg/m³ (24 giờ)",
    points: [[0, 10], [10, 10], [15, 9], [25, 7.5], [50, 5], [80, 3], [150, 1.5], [250, 1]],
    pick: (m) => num(m.pm2_5) },
  { key: "stab", label: "Ổn định", unit: "|z|", decimals: 1, hint: "Nhiệt độ lệch bao nhiêu độ lệch chuẩn so với khí hậu nền cùng tháng, cùng giờ",
    points: [[0, 10], [0.5, 10], [1, 8.5], [1.5, 7], [2, 5], [2.5, 3.5], [3, 2], [4, 1]],
    pick: (_m, z) => (z === null ? null : Math.abs(z)) },
];

/** Chỉ số nóng (°C) theo công thức Rothfusz của NOAA; dưới ~27 °C dùng công thức đơn giản của Steadman. */
export function heatIndex(tC: number, rh: number): number {
  const T = (tC * 9) / 5 + 32;
  let hi = 0.5 * (T + 61 + (T - 68) * 1.2 + rh * 0.094);
  if ((hi + T) / 2 >= 80) {
    hi = -42.379 + 2.04901523 * T + 10.14333127 * rh - 0.22475541 * T * rh - 6.83783e-3 * T * T
      - 5.481717e-2 * rh * rh + 1.22874e-3 * T * T * rh + 8.5282e-4 * T * rh * rh - 1.99e-6 * T * T * rh * rh;
    if (rh < 13 && T >= 80 && T <= 112) hi -= ((13 - rh) / 4) * Math.sqrt((17 - Math.abs(T - 95)) / 17);
    else if (rh > 85 && T >= 80 && T <= 87) hi += ((rh - 85) / 10) * ((87 - T) / 5);
  }
  return ((hi - 32) * 5) / 9;
}

function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** Nội suy tuyến tính trên các mốc, chặn hai đầu, kết quả trong [1, 10]. */
export function scoreOf(points: Pt[], x: number): number {
  let s: number;
  if (x <= points[0][0]) s = points[0][1];
  else if (x >= points[points.length - 1][0]) s = points[points.length - 1][1];
  else {
    s = points[points.length - 1][1];
    for (let i = 0; i < points.length - 1; i++) {
      const [x0, y0] = points[i];
      const [x1, y1] = points[i + 1];
      if (x >= x0 && x <= x1) {
        s = y0 + ((y1 - y0) * (x - x0)) / (x1 - x0);
        break;
      }
    }
  }
  return Math.min(10, Math.max(1, Math.round(s * 10) / 10));
}

export interface SafetyResult {
  factors: { key: string; label: string; value: number | null; score: number | null }[];
  /** trung bình điểm các yếu tố có số liệu */
  mean: number | null;
  /** diện tích đa giác so với đa giác tối đa (tất cả = 10), chỉ tính khi đủ mọi yếu tố */
  area: number | null;
  missing: number;
}

export function safety(m: Metrics | undefined, z: number | null): SafetyResult {
  const factors = FACTORS.map((f) => {
    const value = m ? f.pick(m, z) : null;
    return { key: f.key, label: f.label, value, score: value === null ? null : scoreOf(f.points, value) };
  });
  const scores = factors.map((f) => f.score).filter((s): s is number => s !== null);
  const missing = factors.length - scores.length;
  const mean = scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : null;
  // đa giác đều N cạnh: diện tích ∝ Σ r_i·r_{i+1}
  const area = missing ? null
    : factors.reduce((a, f, i) => a + f.score! * factors[(i + 1) % factors.length].score!, 0) / (factors.length * 100);
  return { factors, mean, area, missing };
}

export function safetyLabel(mean: number | null): { label: string; color: string } {
  if (mean === null) return { label: "Chưa đủ số liệu", color: "#64748b" };
  if (mean >= 8.5) return { label: "Rất tốt", color: "#34d399" };
  if (mean >= 7) return { label: "Tốt", color: "#a3e635" };
  if (mean >= 5.5) return { label: "Trung bình", color: "#facc15" };
  if (mean >= 4) return { label: "Kém", color: "#fb923c" };
  return { label: "Nguy hiểm", color: "#f87171" };
}
