// Logic thuần cho trạng thái realtime (test được không cần React/zustand).
import type { LatestItem, LiveMessage } from "./types";

export type LatestMap = Record<string, LatestItem & { updated_at: number }>;

const AQ_KEYS = new Set(["pm2_5", "pm10", "aqi"]);

const ts = (iso: string | null | undefined) => (iso ? new Date(iso).getTime() : -Infinity);

/** Gộp snapshot từ REST /observations/latest: giữ bản nào mới hơn (dữ liệu live có thể đã mới hơn snapshot). */
export function mergeSnapshot(prev: LatestMap, items: LatestItem[]): LatestMap {
  const out: LatestMap = { ...prev };
  for (const it of items) {
    const cur = prev[it.station_id];
    if (!cur || (ts(it.event_time) >= ts(cur.event_time) && ts(it.aq_time) >= ts(cur.aq_time))) {
      out[it.station_id] = { ...it, updated_at: cur?.updated_at ?? 0 };
    }
  }
  return out;
}

/** Gộp một message WebSocket vào bảng giá trị mới nhất.
 * - Bỏ qua message cũ hơn dữ liệu đang có (theo event_time của đúng loại: thời tiết hoặc bụi).
 * - Chỉ ghi đè các biến có trong message (thời tiết và bụi đến ở message khác nhau).
 * Trả về object mới nếu có thay đổi, ngược lại trả về chính `prev` (để React không render lại). */
export function applyObservation(prev: LatestMap, msg: LiveMessage, now = Date.now()): LatestMap {
  if (msg.type !== "observation") return prev;
  const { station_id, event_time, metrics } = msg.data;
  if (!station_id || !event_time || !metrics) return prev;
  const isAq = Object.keys(metrics).every((k) => AQ_KEYS.has(k));
  const cur = prev[station_id];
  const curTime = cur ? (isAq ? cur.aq_time : cur.event_time) : null;
  if (ts(curTime) > ts(event_time)) return prev;
  const merged: LatestItem & { updated_at: number } = {
    station_id,
    event_time: isAq ? cur?.event_time ?? null : event_time,
    aq_time: isAq ? event_time : cur?.aq_time ?? null,
    qc_flag: isAq ? cur?.qc_flag ?? null : msg.data.qc_flag ?? null,
    metrics: { ...(cur?.metrics ?? {}), ...metrics },
    updated_at: now,
  };
  return { ...prev, [station_id]: merged };
}

/** Tổng hợp nhanh cho thanh KPI. */
export function kpis(latest: LatestMap, names: Record<string, string>) {
  let hottest: { id: string; v: number } | null = null;
  let worstAqi: { id: string; v: number } | null = null;
  let reporting = 0;
  let suspect = 0;
  for (const [id, it] of Object.entries(latest)) {
    reporting++;
    if (it.qc_flag === "suspect") suspect++;
    const t = it.metrics.temperature_2m;
    if (typeof t === "number" && (!hottest || t > hottest.v)) hottest = { id, v: t };
    const a = it.metrics.aqi;
    if (typeof a === "number" && (!worstAqi || a > worstAqi.v)) worstAqi = { id, v: a };
  }
  return {
    reporting,
    suspect,
    hottest: hottest ? { ...hottest, name: names[hottest.id] ?? hottest.id } : null,
    worstAqi: worstAqi ? { ...worstAqi, name: names[worstAqi.id] ?? worstAqi.id } : null,
  };
}

/** URL WebSocket cùng host với trang (đi qua proxy của Vite khi dev). */
export function wsUrl(loc: { protocol: string; host: string }, source: string): string {
  const proto = loc.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${loc.host}/ws/live?source=${encodeURIComponent(source)}`;
}

/** Thời gian chờ trước khi kết nối lại (lũy thừa 2, tối đa 30 s, có nhiễu). */
export function backoffMs(attempt: number, rand = Math.random()): number {
  return Math.min(30_000, 1000 * 2 ** Math.min(attempt, 5)) * (0.75 + 0.5 * rand);
}
