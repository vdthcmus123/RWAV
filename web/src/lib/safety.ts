// "Mức an toàn thời tiết" — chấm khách quan theo các thang phân cấp đã công bố.
//
// Nguyên tắc: mỗi yếu tố dùng NGUYÊN các cấp của một tiêu chuẩn (không tự đặt mốc). Một thang có K cấp
// được quy đều ra điểm: cấp tốt nhất = 10, cấp xấu nhất = 1, cấp thứ i (0-based) = 10 − 9·i/(K−1).
// Điểm là rời rạc theo cấp, kèm tên cấp gốc để đối chiếu.
//
// Nguồn:
//  - Nóng: Heat Index, NWS (Mỹ) — Caution 80–90 °F, Extreme Caution 90–103 °F, Danger 103–124 °F, Extreme Danger ≥ 125 °F.
//  - Lạnh: QĐ 18/2021/QĐ-TTg — rét đậm: nhiệt độ TB ngày < 15 °C, rét hại: < 13 °C (không có thang quốc tế phù hợp
//          cho mức lạnh trên 0 °C của Việt Nam).
//  - Độ ẩm: thang điểm sương của NWS — ≤ 55 °F khô/dễ chịu, 55–65 °F oi/dính, ≥ 65 °F ngột ngạt.
//  - Mưa: cường độ mưa theo Glossary of Meteorology (AMS) — nhẹ ≤ 2,5, vừa ≤ 7,6, to > 7,6 mm/h; > 50 mm/h là rất to.
//  - Gió: cấp gió Beaufort (WMO) trên tốc độ gió trung bình, nhóm theo QĐ 18/2021: dưới cấp 6, cấp 6–7, 8–9, 10–11, ≥ 12.
//  - Không khí: VN_AQI (QĐ 1459/QĐ-TCMT), 6 mức như thang AQI của US EPA.
//  - PM2.5: WHO Global Air Quality Guidelines 2021, trung bình 24 giờ — AQG 15, IT-4 25, IT-3 37,5, IT-2 50, IT-1 75 µg/m³.
//  - Tia UV: Global Solar UV Index (WHO/WMO/UNEP/ICNIRP) — 0–2 thấp, 3–5 trung bình, 6–7 cao, 8–10 rất cao, ≥ 11 cực cao.
import type { Metrics } from "./types";

export interface Category {
  /** cận trên của cấp (giá trị < upTo thì thuộc cấp này; cấp cuối để Infinity) */
  upTo: number;
  name: string;
}

export interface SafetyInputs {
  m?: Metrics;
  /** nhiệt độ trung bình 24 giờ qua (°C) và số giờ có số liệu */
  tavg24?: number | null;
  tavgHours?: number;
  /** PM2.5 trung bình 24 giờ qua (µg/m³) và số giờ có số liệu */
  pm24?: number | null;
  pmHours?: number;
  /** chỉ số UV giờ hiện tại */
  uv?: number | null;
}

export interface Factor {
  key: string;
  label: string;
  unit: string;
  decimals: number;
  source: string;
  /** cấp xếp từ tốt nhất tới xấu nhất */
  categories: Category[];
  /** thang tăng = xấu dần (mặc định) hoặc giảm = xấu dần (lạnh) */
  descending?: boolean;
  pick: (x: SafetyInputs) => number | null;
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const fToC = (f: number) => ((f - 32) * 5) / 9;

/** Heat Index (°C) theo NWS: công thức đơn giản của Steadman, nếu ≥ 80 °F dùng hồi quy Rothfusz + hiệu chỉnh. */
export function heatIndex(tC: number, rh: number): number {
  const T = (tC * 9) / 5 + 32;
  let hi = 0.5 * (T + 61 + (T - 68) * 1.2 + rh * 0.094);
  if ((hi + T) / 2 >= 80) {
    hi = -42.379 + 2.04901523 * T + 10.14333127 * rh - 0.22475541 * T * rh - 6.83783e-3 * T * T
      - 5.481717e-2 * rh * rh + 1.22874e-3 * T * T * rh + 8.5282e-4 * T * rh * rh - 1.99e-6 * T * T * rh * rh;
    if (rh < 13 && T >= 80 && T <= 112) hi -= ((13 - rh) / 4) * Math.sqrt((17 - Math.abs(T - 95)) / 17);
    else if (rh > 85 && T >= 80 && T <= 87) hi += ((rh - 85) / 10) * ((87 - T) / 5);
  }
  return fToC(hi);
}

/** Điểm sương (°C) theo công thức Magnus. */
export function dewPoint(tC: number, rh: number): number {
  const a = 17.625, b = 243.04;
  const g = Math.log(Math.max(rh, 1) / 100) + (a * tC) / (b + tC);
  return (b * g) / (a - g);
}

export const FACTORS: Factor[] = [
  { key: "heat", label: "Nóng", unit: "°C", decimals: 1, source: "Heat Index — NWS",
    categories: [
      { upTo: fToC(80), name: "Không đáng lo" }, { upTo: fToC(90), name: "Thận trọng" },
      { upTo: fToC(103), name: "Rất thận trọng" }, { upTo: fToC(125), name: "Nguy hiểm" }, { upTo: Infinity, name: "Cực kỳ nguy hiểm" },
    ],
    pick: ({ m }) => { const t = num(m?.temperature_2m); const h = num(m?.relative_humidity_2m); return t === null || h === null ? null : heatIndex(t, h); } },
  { key: "cold", label: "Lạnh", unit: "°C TB 24h", decimals: 1, source: "QĐ 18/2021/QĐ-TTg", descending: true,
    categories: [{ upTo: 15, name: "Không rét đậm" }, { upTo: 13, name: "Rét đậm" }, { upTo: -Infinity, name: "Rét hại" }],
    pick: ({ tavg24 }) => num(tavg24) },
  { key: "humid", label: "Độ ẩm", unit: "°C điểm sương", decimals: 1, source: "Thang điểm sương — NWS",
    categories: [{ upTo: fToC(55), name: "Khô, dễ chịu" }, { upTo: fToC(65), name: "Oi, dính" }, { upTo: Infinity, name: "Ngột ngạt" }],
    pick: ({ m }) => { const t = num(m?.temperature_2m); const h = num(m?.relative_humidity_2m); return t === null || h === null ? null : dewPoint(t, h); } },
  { key: "rain", label: "Mưa", unit: "mm/h", decimals: 1, source: "Cường độ mưa — AMS Glossary",
    categories: [
      { upTo: 0.1, name: "Không mưa" }, { upTo: 2.6, name: "Mưa nhỏ" }, { upTo: 7.7, name: "Mưa vừa" },
      { upTo: 50, name: "Mưa to" }, { upTo: Infinity, name: "Mưa rất to" },
    ],
    pick: ({ m }) => num(m?.precip_1h) },
  { key: "wind", label: "Gió", unit: "km/h", decimals: 0, source: "Cấp Beaufort (WMO), nhóm theo QĐ 18/2021",
    categories: [
      { upTo: 39, name: "Dưới cấp 6" }, { upTo: 62, name: "Cấp 6–7" }, { upTo: 89, name: "Cấp 8–9" },
      { upTo: 118, name: "Cấp 10–11" }, { upTo: Infinity, name: "Từ cấp 12" },
    ],
    pick: ({ m }) => num(m?.wind_speed_10m) },
  { key: "aqi", label: "Không khí", unit: "AQI", decimals: 0, source: "VN_AQI — QĐ 1459/QĐ-TCMT",
    categories: [
      { upTo: 51, name: "Tốt" }, { upTo: 101, name: "Trung bình" }, { upTo: 151, name: "Kém" },
      { upTo: 201, name: "Xấu" }, { upTo: 301, name: "Rất xấu" }, { upTo: Infinity, name: "Nguy hại" },
    ],
    pick: ({ m }) => num(m?.aqi) },
  { key: "pm", label: "Bụi PM2.5", unit: "µg/m³ TB 24h", decimals: 0, source: "WHO AQG 2021 (24 giờ)",
    categories: [
      { upTo: 15.0001, name: "Đạt AQG (≤ 15)" }, { upTo: 25.0001, name: "IT-4 (≤ 25)" }, { upTo: 37.5001, name: "IT-3 (≤ 37,5)" },
      { upTo: 50.0001, name: "IT-2 (≤ 50)" }, { upTo: 75.0001, name: "IT-1 (≤ 75)" }, { upTo: Infinity, name: "Vượt IT-1 (> 75)" },
    ],
    pick: ({ pm24 }) => num(pm24) },
  { key: "uv", label: "Tia UV", unit: "UVI", decimals: 0, source: "Global Solar UV Index — WHO",
    categories: [
      { upTo: 3, name: "Thấp" }, { upTo: 6, name: "Trung bình" }, { upTo: 8, name: "Cao" },
      { upTo: 11, name: "Rất cao" }, { upTo: Infinity, name: "Cực cao" },
    ],
    pick: ({ uv }) => { const v = num(uv); return v === null ? null : Math.round(v); } },
];

/** Thang chỉ về cảm giác tiện nghi (không phải ngưỡng nguy hiểm) -> không dùng để hạ nhãn an toàn. */
export const COMFORT_ONLY = new Set(["humid"]);

/** Chỉ số cấp (0 = tốt nhất) của một giá trị trong thang. */
export function categoryIndex(f: Pick<Factor, "categories" | "descending">, x: number): number {
  const c = f.categories;
  for (let i = 0; i < c.length - 1; i++) {
    if (f.descending ? x >= c[i].upTo : x < c[i].upTo) return i;
  }
  return c.length - 1;
}

/** Điểm của cấp i trong thang K cấp: chia đều từ 10 (tốt nhất) tới 1 (xấu nhất). */
export const categoryScore = (i: number, k: number) => Math.round((10 - (9 * i) / (k - 1)) * 100) / 100;

export interface FactorResult {
  key: string;
  label: string;
  value: number | null;
  score: number | null;
  category: string | null;
  level: number | null;
  levels: number;
}

export interface SafetyResult {
  factors: FactorResult[];
  mean: number | null;
  /** diện tích đa giác so với tối đa (mọi yếu tố 10 điểm); chỉ tính khi đủ mọi yếu tố */
  area: number | null;
  missing: number;
  /** yếu tố điểm thấp nhất trong các thang về sức khoẻ/nguy hiểm (không tính thang tiện nghi độ ẩm) */
  worst: FactorResult | null;
}

export function safety(x: SafetyInputs): SafetyResult {
  const factors: FactorResult[] = FACTORS.map((f) => {
    const value = f.pick(x);
    if (value === null) return { key: f.key, label: f.label, value, score: null, category: null, level: null, levels: f.categories.length };
    const i = categoryIndex(f, value);
    return { key: f.key, label: f.label, value, score: categoryScore(i, f.categories.length), category: f.categories[i].name, level: i, levels: f.categories.length };
  });
  const have = factors.filter((f) => f.score !== null);
  const missing = factors.length - have.length;
  const mean = have.length ? have.reduce((a, f) => a + f.score!, 0) / have.length : null;
  const area = missing ? null
    : factors.reduce((a, f, i) => a + f.score! * factors[(i + 1) % factors.length].score!, 0) / (factors.length * 100);
  const hazard = have.filter((f) => !COMFORT_ONLY.has(f.key));
  const worst = hazard.length ? hazard.reduce((w, f) => (f.score! < w.score! ? f : w)) : null;
  return { factors, mean, area, missing, worst };
}

/** Nhãn tổng: theo điểm trung bình, nhưng không tốt hơn mức của yếu tố xấu nhất
 * (một yếu tố ở cấp nguy hiểm thì cả điểm đo không thể là "an toàn"). */
export function safetyLabel(r: Pick<SafetyResult, "mean" | "worst">): { label: string; color: string; capped: boolean } {
  const LV = [
    { min: 8.5, label: "Rất tốt", color: "#34d399" },
    { min: 7, label: "Tốt", color: "#a3e635" },
    { min: 5.5, label: "Trung bình", color: "#facc15" },
    { min: 4, label: "Kém", color: "#fb923c" },
    { min: -Infinity, label: "Nguy hiểm", color: "#f87171" },
  ];
  if (r.mean === null) return { label: "Chưa đủ số liệu", color: "#64748b", capped: false };
  const byMean = LV.findIndex((l) => r.mean! >= l.min);
  const w = r.worst?.score ?? 10;
  // yếu tố ở cấp xấu nhất của thang (1 điểm) -> "Nguy hiểm"; dưới 4 điểm -> tối đa "Kém"
  const cap = w <= 1 ? 4 : w < 4 ? 3 : 0;
  const idx = Math.max(byMean, cap);
  return { ...LV[idx], capped: idx > byMean };
}
