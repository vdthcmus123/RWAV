// Kiểu dáng ECharts dùng chung (nền tối): lưới/trục mờ, chữ theo token, tooltip thống nhất.
import { fmtNumber } from "./metrics";

export const INK = { primary: "#e2e8f0", secondary: "#94a3b8", muted: "#64748b", grid: "rgba(148,163,184,0.12)", axis: "#334155" };
export const SURFACE = "#0f1623";

export const tooltipBase = {
  backgroundColor: "#0b1220",
  borderColor: "rgba(255,255,255,0.12)",
  borderWidth: 1,
  padding: [8, 10],
  textStyle: { color: INK.primary, fontSize: 12 },
  extraCssText: "box-shadow:0 8px 24px rgba(0,0,0,.45);border-radius:8px;",
};

export const axisBase = {
  axisLine: { lineStyle: { color: INK.axis } },
  axisTick: { show: false },
  axisLabel: { color: INK.secondary, fontSize: 11 },
  splitLine: { lineStyle: { color: INK.grid } },
  nameTextStyle: { color: INK.muted, fontSize: 11 },
};

export const legendBase = { textStyle: { color: INK.secondary, fontSize: 11 }, itemWidth: 12, itemHeight: 8, icon: "roundRect" };

const hm = new Intl.DateTimeFormat("vi-VN", { timeZone: "Asia/Ho_Chi_Minh", hour: "2-digit", minute: "2-digit" });
const dm = new Intl.DateTimeFormat("vi-VN", { timeZone: "Asia/Ho_Chi_Minh", day: "2-digit", month: "2-digit" });
const full = new Intl.DateTimeFormat("vi-VN", {
  timeZone: "Asia/Ho_Chi_Minh", weekday: "short", hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit",
});

/** Nhãn trục thời gian giờ VN: đầu ngày hiện ngày/tháng, còn lại giờ:phút. */
export function timeAxisLabel(v: number): string {
  const d = new Date(v);
  const h = hm.format(d);
  return h === "00:00" ? dm.format(d) : h;
}
export const fmtFull = (v: number | string) => full.format(new Date(v));

export function num(v: unknown, d = 1): string {
  return typeof v === "number" ? fmtNumber(v, d) : "–";
}

/** Dòng tooltip có chấm màu (chữ dùng màu chữ, không dùng màu series). */
export function tipRow(color: string, label: string, value: string): string {
  return `<div style="display:flex;align-items:center;gap:8px;justify-content:space-between;min-width:150px">
  <span style="display:flex;align-items:center;gap:6px;color:${INK.secondary}"><span style="width:8px;height:8px;border-radius:9999px;background:${color}"></span>${label}</span>
  <b style="color:${INK.primary};font-weight:600">${value}</b></div>`;
}

/** Chèn điểm rỗng khi hai điểm liền nhau cách nhau quá `maxGapMs` (VD hệ thống tắt qua đêm) để đường không
 *  nối thẳng qua khoảng thiếu dữ liệu — đường bị đứt đúng chỗ không có số liệu. */
export function breakGaps<T extends (number | null)[]>(data: T[], maxGapMs = 3 * 3600_000): (T | [number, null])[] {
  const out: (T | [number, null])[] = [];
  for (let i = 0; i < data.length; i++) {
    if (i > 0) {
      const a = data[i - 1][0] as number;
      const b = data[i][0] as number;
      if (b - a > maxGapMs) out.push([a + (b - a) / 2, null]);
    }
    out.push(data[i]);
  }
  return out;
}
