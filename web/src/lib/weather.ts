// Mã thời tiết WMO (Open-Meteo) -> mô tả tiếng Việt + nhóm biểu tượng.
export type WxIcon = "sun" | "partly" | "cloud" | "fog" | "drizzle" | "rain" | "heavy" | "storm";

const TABLE: [number[], string, WxIcon][] = [
  [[0], "Trời quang", "sun"],
  [[1], "Ít mây", "partly"],
  [[2], "Mây rải rác", "partly"],
  [[3], "Nhiều mây", "cloud"],
  [[45, 48], "Sương mù", "fog"],
  [[51, 53, 55, 56, 57], "Mưa phùn", "drizzle"],
  [[61, 80], "Mưa nhỏ", "rain"],
  [[63, 81, 66], "Mưa vừa", "rain"],
  [[65, 82, 67], "Mưa to", "heavy"],
  [[71, 73, 75, 77, 85, 86], "Tuyết / mưa tuyết", "cloud"],
  [[95], "Dông", "storm"],
  [[96, 99], "Dông kèm mưa đá", "storm"],
];

export function weatherInfo(code: number | null | undefined): { label: string; icon: WxIcon } {
  if (code === null || code === undefined) return { label: "–", icon: "cloud" };
  for (const [codes, label, icon] of TABLE) if (codes.includes(code)) return { label, icon };
  return { label: `Mã ${code}`, icon: "cloud" };
}

const WEEKDAY = ["CN", "T2", "T3", "T4", "T5", "T6", "T7"];
/** '2026-11-10' -> 'T3 10/11' (ngày địa phương, không đổi múi giờ). */
export function dayLabel(date: string, todayIso?: string): string {
  const [y, m, d] = date.split("-").map(Number);
  const wd = WEEKDAY[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
  if (todayIso && date === todayIso) return "Hôm nay";
  return `${wd} ${d}/${m}`;
}

/** Ngày hôm nay theo giờ Việt Nam, dạng YYYY-MM-DD. */
export function todayVN(now = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Ho_Chi_Minh" }).format(now);
}

/** Giờ hiện tại theo giờ Việt Nam dạng 'YYYY-MM-DDTHH:00' (khớp chuỗi giờ của Open-Meteo). */
export function hourVN(now = new Date()): string {
  const p = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Ho_Chi_Minh", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", hourCycle: "h23",
  }).formatToParts(now);
  const g = (t: string) => p.find((x) => x.type === t)?.value ?? "00";
  return `${g("year")}-${g("month")}-${g("day")}T${g("hour")}:00`;
}
