// Tổng hợp thuần (không phụ thuộc React) cho Dashboard: theo tỉnh, theo vùng, phân bố AQI, hoa gió.
import { AQI_LEVELS, aqiLevel, type MetricKey } from "./metrics";
import { REGION_ORDER } from "./regions";
import type { LatestMap } from "./state";
import type { Station } from "./types";

export const val = (latest: LatestMap, id: string, metric: string): number | null => {
  const v = latest[id]?.metrics?.[metric];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
};

export interface StationValue {
  station: Station;
  v: number;
}

export interface GroupStat {
  key: string;
  n: number;
  total: number;
  mean: number | null;
  min: number | null;
  max: number | null;
  /** giá trị đại diện để tô màu: trung bình (AQI: lớn nhất) */
  value: number | null;
  items: StationValue[];
}

function stat(key: string, total: number, items: StationValue[], useMax: boolean): GroupStat {
  if (!items.length) return { key, n: 0, total, mean: null, min: null, max: null, value: null, items };
  const vs = items.map((i) => i.v);
  const mean = vs.reduce((a, b) => a + b, 0) / vs.length;
  const max = Math.max(...vs);
  return { key, n: vs.length, total, mean, min: Math.min(...vs), max, value: useMax ? max : mean, items };
}

/** Thống kê theo nhóm (tỉnh hoặc vùng). AQI lấy giá trị lớn nhất (cảnh báo theo điểm xấu nhất). */
export function groupBy(stations: Station[], latest: LatestMap, metric: MetricKey, by: "province" | "region_code") {
  const buckets = new Map<string, { total: number; items: StationValue[] }>();
  for (const s of stations) {
    const k = s[by];
    const b = buckets.get(k) ?? { total: 0, items: [] };
    b.total++;
    const v = val(latest, s.station_id, metric);
    if (v !== null) b.items.push({ station: s, v });
    buckets.set(k, b);
  }
  const out: Record<string, GroupStat> = {};
  for (const [k, b] of buckets) out[k] = stat(k, b.total, b.items.sort((a, c) => c.v - a.v), metric === "aqi");
  return out;
}

export function regionStats(stations: Station[], latest: LatestMap, metric: MetricKey): GroupStat[] {
  const g = groupBy(stations, latest, metric, "region_code");
  return REGION_ORDER.filter((r) => g[r]).map((r) => g[r]);
}

/** Số điểm theo mức VN_AQI (đủ 6 mức, kể cả mức 0 điểm). */
export function aqiDistribution(latest: LatestMap) {
  const counts = AQI_LEVELS.map((l) => ({ ...l, n: 0 }));
  let total = 0;
  for (const it of Object.values(latest)) {
    const a = it.metrics.aqi;
    if (typeof a !== "number") continue;
    total++;
    counts[AQI_LEVELS.indexOf(aqiLevel(a))].n++;
  }
  return { counts, total };
}

export function topN(stations: Station[], latest: LatestMap, metric: string, n: number, dir: "desc" | "asc" = "desc") {
  const xs: StationValue[] = [];
  for (const s of stations) {
    const v = val(latest, s.station_id, metric);
    if (v !== null) xs.push({ station: s, v });
  }
  xs.sort((a, b) => (dir === "desc" ? b.v - a.v : a.v - b.v));
  return xs.slice(0, n);
}

export const COMPASS_8 = ["B", "ĐB", "Đ", "ĐN", "N", "TN", "T", "TB"];
export const WIND_CLASSES: { label: string; max: number }[] = [
  { label: "< 5", max: 5 },
  { label: "5–15", max: 15 },
  { label: "15–25", max: 25 },
  { label: "25–40", max: 40 },
  { label: "≥ 40", max: Infinity },
];

/** Hoa gió: số điểm theo 8 hướng gió thổi tới (B = gió Bắc) × cấp tốc độ (km/h). Gió lặng (< 1 km/h) đếm riêng. */
export function windRose(latest: LatestMap) {
  const grid = WIND_CLASSES.map(() => COMPASS_8.map(() => 0));
  let calm = 0;
  let n = 0;
  for (const it of Object.values(latest)) {
    const d = it.metrics.wind_direction_10m;
    const s = it.metrics.wind_speed_10m;
    if (typeof d !== "number" || typeof s !== "number") continue;
    n++;
    if (s < 1) {
      calm++;
      continue;
    }
    const sector = Math.round((((d % 360) + 360) % 360) / 45) % 8;
    const cls = WIND_CLASSES.findIndex((c) => s < c.max);
    grid[cls][sector]++;
  }
  return { grid, calm, n };
}

/** Hướng gió chiếm ưu thế (để viết tiêu đề từ dữ liệu). */
export function dominantDirection(grid: number[][]): { dir: string; share: number } | null {
  const tot = COMPASS_8.map((_, j) => grid.reduce((a, row) => a + row[j], 0));
  const sum = tot.reduce((a, b) => a + b, 0);
  if (!sum) return null;
  const j = tot.indexOf(Math.max(...tot));
  return { dir: COMPASS_8[j], share: tot[j] / sum };
}
