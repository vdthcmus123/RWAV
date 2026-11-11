// Thông tin hiển thị và thang màu cho từng biến (không phụ thuộc thư viện ngoài -> test được bằng Node).
// Quy tắc màu: độ lớn = một tông sáng -> đậm; nhiệt độ = thang "nhiệt" có ngữ nghĩa;
// AQI = bảng màu VN_AQI chính thức (QĐ 1459/QĐ-TCMT), luôn kèm nhãn mức.

export type MetricKey =
  | "temperature_2m"
  | "relative_humidity_2m"
  | "precip_1h"
  | "wind_speed_10m"
  | "wind_gusts_10m"
  | "surface_pressure"
  | "pm2_5"
  | "aqi";

export type Stop = [number, string];

export interface MetricMeta {
  key: MetricKey;
  label: string;
  short: string;
  unit: string;
  decimals: number;
  stops: Stop[]; // với AQI: cận dưới của từng mức
  kind: "continuous" | "categorical";
  /** tên biến dùng cho API chuỗi thời gian */
  seriesMetric: string;
}

// Nhiệt độ: xanh lam (lạnh, ≤ 10 °C) -> trung tính (~25 °C) -> đỏ (nóng, ≥ 40 °C)
const HEAT: Stop[] = [
  [10, "#1c5cab"], [15, "#3987e5"], [20, "#9ec5f4"], [25, "#f3ead2"], [29, "#f2b14c"], [33, "#eb6834"], [37, "#d03b3b"], [40, "#9b1f30"],
];
const BLUE: Stop[] = [
  [0, "#1b2433"], [0.2, "#9ec5f4"], [2, "#3987e5"], [10, "#1c5cab"], [30, "#104281"], [60, "#0d366b"],
];
const HUMID: Stop[] = [[20, "#f2e3c6"], [50, "#9ec5f4"], [75, "#3987e5"], [100, "#104281"]];
const WIND: Stop[] = [[0, "#e7e4f8"], [10, "#b8b0ee"], [25, "#9085e9"], [45, "#6250d6"], [75, "#3d2f9e"], [120, "#241a66"]];
const PRESS: Stop[] = [[990, "#3d2f9e"], [1003, "#9085e9"], [1010, "#cfcde0"], [1017, "#f4a7a6"], [1025, "#d03b3b"]];
const PM: Stop[] = [[0, "#fde7dc"], [15, "#f9c3a6"], [25, "#f39a6f"], [50, "#eb6834"], [80, "#cf5222"], [150, "#a63f17"], [250, "#7a2e10"]];

export const AQI_LEVELS: { min: number; max: number; label: string; color: string; text: string }[] = [
  { min: 0, max: 50, label: "Tốt", color: "#00e400", text: "#0b0b0b" },
  { min: 51, max: 100, label: "Trung bình", color: "#ffff00", text: "#0b0b0b" },
  { min: 101, max: 150, label: "Kém", color: "#ff7e00", text: "#0b0b0b" },
  { min: 151, max: 200, label: "Xấu", color: "#ff0000", text: "#ffffff" },
  { min: 201, max: 300, label: "Rất xấu", color: "#8f3f97", text: "#ffffff" },
  { min: 301, max: 500, label: "Nguy hại", color: "#7e0023", text: "#ffffff" },
];

export const METRICS: Record<MetricKey, MetricMeta> = {
  temperature_2m: { key: "temperature_2m", label: "Nhiệt độ", short: "Nhiệt độ", unit: "°C", decimals: 1, stops: HEAT, kind: "continuous", seriesMetric: "temperature_2m" },
  relative_humidity_2m: { key: "relative_humidity_2m", label: "Độ ẩm", short: "Độ ẩm", unit: "%", decimals: 0, stops: HUMID, kind: "continuous", seriesMetric: "relative_humidity_2m" },
  precip_1h: { key: "precip_1h", label: "Mưa 1 giờ qua", short: "Mưa", unit: "mm", decimals: 1, stops: BLUE, kind: "continuous", seriesMetric: "precipitation" },
  wind_speed_10m: { key: "wind_speed_10m", label: "Tốc độ gió", short: "Gió", unit: "km/h", decimals: 0, stops: WIND, kind: "continuous", seriesMetric: "wind_speed_10m" },
  wind_gusts_10m: { key: "wind_gusts_10m", label: "Gió giật", short: "Gió giật", unit: "km/h", decimals: 0, stops: WIND, kind: "continuous", seriesMetric: "wind_gusts_10m" },
  surface_pressure: { key: "surface_pressure", label: "Áp suất", short: "Áp suất", unit: "hPa", decimals: 0, stops: PRESS, kind: "continuous", seriesMetric: "surface_pressure" },
  pm2_5: { key: "pm2_5", label: "Bụi PM2.5", short: "PM2.5", unit: "µg/m³", decimals: 0, stops: PM, kind: "continuous", seriesMetric: "pm2_5" },
  aqi: { key: "aqi", label: "VN_AQI", short: "AQI", unit: "", decimals: 0, stops: AQI_LEVELS.map((l) => [l.min, l.color] as Stop), kind: "categorical", seriesMetric: "aqi" },
};

export const METRIC_ORDER: MetricKey[] = [
  "temperature_2m", "aqi", "precip_1h", "wind_gusts_10m", "relative_humidity_2m", "pm2_5", "surface_pressure", "wind_speed_10m",
];

function hexToRgb(h: string): [number, number, number] {
  const n = parseInt(h.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function rgbToHex([r, g, b]: [number, number, number]): string {
  return "#" + [r, g, b].map((x) => Math.round(x).toString(16).padStart(2, "0")).join("");
}

/** Màu của một giá trị (giống hệt biểu thức MapLibre để chú giải, popup và bản đồ khớp nhau). */
export function colorFor(metric: MetricKey, v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "#6b7280";
  const meta = METRICS[metric];
  if (meta.kind === "categorical") return aqiLevel(v).color;
  const s = meta.stops;
  if (v <= s[0][0]) return s[0][1];
  if (v >= s[s.length - 1][0]) return s[s.length - 1][1];
  for (let i = 0; i < s.length - 1; i++) {
    const [x0, c0] = s[i];
    const [x1, c1] = s[i + 1];
    if (v >= x0 && v <= x1) {
      const t = (v - x0) / (x1 - x0);
      const a = hexToRgb(c0);
      const b = hexToRgb(c1);
      return rgbToHex([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]);
    }
  }
  return s[s.length - 1][1];
}

export function aqiLevel(v: number) {
  return AQI_LEVELS.find((l) => v <= l.max) ?? AQI_LEVELS[AQI_LEVELS.length - 1];
}

/** Thang màu dạng biểu thức MapLibre trên một đầu vào bất kỳ (["get","v"] hoặc ["feature-state","v"]). */
export function rampExpression(metric: MetricKey, input: unknown[]): unknown[] {
  const meta = METRICS[metric];
  if (meta.kind === "categorical") {
    const step: unknown[] = ["step", input, AQI_LEVELS[0].color];
    for (const l of AQI_LEVELS.slice(1)) step.push(l.min - 0.5, l.color);
    return step;
  }
  const interp: unknown[] = ["interpolate", ["linear"], input];
  for (const [x, c] of meta.stops) interp.push(x, c);
  return interp;
}

/** Biểu thức màu cho MapLibre (thuộc tính `v` của feature), xám khi thiếu số liệu. */
export function colorExpression(metric: MetricKey): unknown[] {
  return ["case", ["!", ["has", "v"]], "#6b7280", rampExpression(metric, ["get", "v"])];
}

/** Như trên nhưng đọc feature-state (tô màu tỉnh không cần dựng lại nguồn dữ liệu). */
export function stateColorExpression(metric: MetricKey, missing = "#1a2333"): unknown[] {
  return ["case", ["==", ["typeof", ["feature-state", "v"]], "number"],
    rampExpression(metric, ["to-number", ["feature-state", "v"]]), missing];
}

const nf = new Map<number, Intl.NumberFormat>();
export function fmtNumber(v: number | null | undefined, decimals = 1): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  if (!nf.has(decimals)) nf.set(decimals, new Intl.NumberFormat("vi-VN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals }));
  return nf.get(decimals)!.format(v);
}

export function fmtValue(metric: MetricKey, v: number | null | undefined): string {
  const m = METRICS[metric];
  const s = fmtNumber(v, m.decimals);
  return s === "–" || !m.unit ? s : `${s} ${m.unit}`;
}

const timeFmt = new Intl.DateTimeFormat("vi-VN", {
  timeZone: "Asia/Ho_Chi_Minh", hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit",
});
export function fmtTime(iso: string | null | undefined): string {
  return iso ? timeFmt.format(new Date(iso)) : "–";
}

/** Lệch giữa "bây giờ" của nguồn đang xem và giờ máy: khác 0 khi xem dữ liệu phát lại (đồng hồ của sự kiện). */
let clockOffset = 0;
export function setClockOffset(ms: number) {
  clockOffset = ms;
}
export function nowMs(): number {
  return Date.now() + clockOffset;
}

export function ago(iso: string | null | undefined, now = nowMs()): string {
  if (!iso) return "–";
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (s < 60) return `${s} giây trước`;
  if (s < 3600) return `${Math.round(s / 60)} phút trước`;
  return `${Math.round(s / 3600)} giờ trước`;
}
