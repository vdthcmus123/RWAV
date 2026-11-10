// Nhãn và màu cho sự kiện bất thường (tuần 7, thêm D4/D6/D7 ở tuần 9).
import { METRICS, type MetricKey } from "./metrics";
import type { AnomalyItem, AnomalyType } from "./types";

export const ANOMALY_METRICS: MetricKey[] = ["temperature_2m", "relative_humidity_2m", "surface_pressure", "wind_gusts_10m", "pm2_5"];

export const TYPE_LABEL: Record<AnomalyType, string> = {
  spike: "Đột biến", level_shift: "Dịch mức", persistent: "Kéo dài", drift: "Trôi", stuck: "Kẹt", unknown: "Khác",
};
export const TYPE_HINT: Record<AnomalyType, string> = {
  spike: "Lệch mạnh ở 1–2 bản ghi",
  level_shift: "Lệch mạnh liên tục ≥ 3 bản ghi",
  persistent: "Lệch vừa (|z| > 2) cùng chiều liên tục ≥ 6 giờ",
  drift: "D4 (EWMA/CUSUM) báo trôi dần khi |z| còn dưới 3",
  stuck: "Giá trị không đổi", unknown: "",
};

// Hai chiều lệch: cao hơn bình thường (đỏ) / thấp hơn (xanh) — cặp phân kỳ dùng chung với thang nhiệt
export const UP = "#e34948";
export const DOWN = "#3987e5";
export const dirColor = (a: Pick<AnomalyItem, "deviation">) => (a.deviation >= 0 ? UP : DOWN);

export function metricLabel(m: string) {
  return METRICS[m as MetricKey]?.label ?? m;
}
export function metricUnit(m: string) {
  return METRICS[m as MetricKey]?.unit ?? "";
}

const DET_LABEL: Record<string, string> = { d1_ratio: "D1", d2_z: "D2", d3_excess: "D3", d4_score: "D4", d6_score: "D6",
  d7_score: "D7", d8_hours: "D8" };
/** Ngưỡng phiếu mặc định (config/detectors.yaml) — chỉ để quyết định chip nào sáng. */
export const ML_THRESHOLDS = { d4: 1.5, d6: 0.4, d7: 0.99 };
/** Danh sách detector đã kích hoạt, dạng ngắn để hiển thị. */
export function detectorChips(d: Record<string, number>): { key: string; text: string; title: string }[] {
  const out: { key: string; text: string; title: string }[] = [];
  if (d.d1_ratio !== undefined) out.push({ key: "d1", text: "D1", title: `Vượt ngưỡng cố định ×${d.d1_ratio.toFixed(2)}` });
  if (d.d2_z !== undefined && Math.abs(d.d2_z) > 3) out.push({ key: "d2", text: "D2", title: `z = ${d.d2_z.toFixed(2)}` });
  if (d.d3_excess !== undefined && d.d3_excess > 0) out.push({ key: "d3", text: "D3", title: `Vượt p99/p01 ${d.d3_excess.toFixed(2)} lần` });
  if (d.d4_score !== undefined && d.d4_score >= ML_THRESHOLDS.d4) out.push({ key: "d4", text: "D4", title: `EWMA/CUSUM ${d.d4_score.toFixed(2)}` });
  if (d.d6_score !== undefined && d.d6_score >= ML_THRESHOLDS.d6) out.push({ key: "d6", text: "D6", title: `Half-Space Trees ${d.d6_score.toFixed(2)}` });
  if (d.d7_score !== undefined && d.d7_score >= ML_THRESHOLDS.d7) out.push({ key: "d7", text: "D7", title: `Isolation Forest: lạ hơn ${(d.d7_score * 100).toFixed(1)} % số giờ huấn luyện` });
  if (d.d8_hours !== undefined && d.d8_hours >= 2) out.push({ key: "d8", text: `D8 ${d.d8_hours}h`, title: `|z| > 2 liên tục ${d.d8_hours} giờ` });
  return out.length ? out : Object.keys(d).map((k) => ({ key: k, text: DET_LABEL[k] ?? k, title: String(d[k]) }));
}
