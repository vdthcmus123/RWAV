import { create } from "zustand";
import { setClockOffset, type MetricKey } from "./lib/metrics";
import { applyObservation, mergeSnapshot, type LatestMap } from "./lib/state";
import type { AlertItem, AnomalyItem, LatestItem, LiveMessage, ReplayState, Source } from "./lib/types";

export type WsStatus = "connecting" | "open" | "closed";
export type MapMode = "province" | "station";

export interface RecentUpdate {
  station_id: string;
  at: number;
  kind: "weather" | "air";
  qc_flag: string | null;
}

interface State {
  source: Source;
  metric: MetricKey;
  mapMode: MapMode;
  province: string | null;
  latest: LatestMap;
  ws: WsStatus;
  lastMessageAt: number | null;
  messages: number;
  recent: RecentUpdate[];
  /** bất thường nhận qua WebSocket từ khi mở trang (mới nhất trước) */
  liveAnomalies: AnomalyItem[];
  /** tăng mỗi khi có cảnh báo qua WebSocket -> các trang tải lại danh sách */
  alertTick: number;
  toasts: { id: number; alert: AlertItem }[];
  alertSeen: Record<string, string>;
  dismissToast: (id: number) => void;
  /** sự kiện bất thường đang mở ngăn "Vì sao bất thường?" (tuần 11) */
  explain: AnomalyItem | null;
  openExplain: (a: AnomalyItem) => void;
  closeExplain: () => void;
  sidebarCollapsed: boolean;
  /** trạng thái replayer (tuần 12) — đồng hồ của sự kiện đang phát */
  replay: ReplayState | null;
  setReplay: (r: ReplayState | null, clock?: string | null) => void;
  setSource: (s: Source) => void;
  setMetric: (m: MetricKey) => void;
  setMapMode: (m: MapMode) => void;
  setProvince: (p: string | null) => void;
  loadSnapshot: (items: LatestItem[]) => void;
  receive: (msg: LiveMessage) => void;
  setWs: (s: WsStatus) => void;
  toggleSidebar: () => void;
  setSidebar: (collapsed: boolean) => void;
}

const RECENT_MAX = 30;

/** Nguồn phát lại: "bây giờ" = giờ cuối cùng đã phát của sự kiện. */
function syncClock(source: Source, clock: string | null) {
  setClockOffset(source === "replay" && clock ? new Date(clock).getTime() - Date.now() : 0);
}

export const useStore = create<State>((set) => ({
  source: "open_meteo",
  metric: "temperature_2m",
  mapMode: "province",
  province: null,
  latest: {},
  ws: "connecting",
  lastMessageAt: null,
  messages: 0,
  recent: [],
  liveAnomalies: [],
  alertTick: 0,
  toasts: [],
  alertSeen: {},
  dismissToast: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  explain: null,
  openExplain: (explain) => set({ explain }),
  closeExplain: () => set({ explain: null }),
  sidebarCollapsed: typeof window !== "undefined" && window.innerWidth < 1400,   // laptop 1280–1366 px trở xuống: thu gọn sẵn
  replay: null,
  setReplay: (replay, clock) =>
    set((s) => {
      syncClock(s.source, replay?.clock ?? clock ?? null);
      return { replay: replay ? { ...replay, clock: replay.clock ?? clock ?? null } : null };
    }),
  setSource: (source) =>
    set((s) => {
      syncClock(source, s.replay?.clock ?? null);
      return { source, latest: {}, messages: 0, recent: [], liveAnomalies: [], toasts: [] };
    }),
  setMetric: (metric) => set({ metric }),
  setMapMode: (mapMode) => set({ mapMode }),
  setProvince: (province) => set({ province }),
  loadSnapshot: (items) => set((s) => ({ latest: mergeSnapshot(s.latest, items) })),
  receive: (msg) =>
    set((s) => {
      if (msg.type === "alert") {
        const a = msg.data as unknown as AlertItem;
        if (a.source && a.source !== s.source) return {};
        // toast chỉ cho thay đổi trạng thái/mức đáng chú ý; cập nhật danh sách điểm thì chỉ tải lại
        const sig = `${a.status}|${a.severity}`;
        const notable = s.alertSeen[a.alert_id] !== sig;
        const toasts = notable
          ? [...s.toasts.filter((t) => t.alert.alert_id !== a.alert_id), { id: Date.now() + Math.random(), alert: a }].slice(-4)
          : s.toasts;
        return { alertTick: s.alertTick + 1, toasts, alertSeen: { ...s.alertSeen, [a.alert_id]: sig }, lastMessageAt: Date.now() };
      }
      if (msg.type === "insight") {
        // thẻ mới cho một cảnh báo -> trang Cảnh báo tải lại chi tiết
        if (msg.data.source && msg.data.source !== s.source) return {};
        return { alertTick: s.alertTick + 1, lastMessageAt: Date.now() };
      }
      if (msg.type === "anomaly") {
        const a = msg.data as unknown as AnomalyItem;
        if (a.source && a.source !== s.source) return {};
        if (s.liveAnomalies.some((x) => x.anomaly_id === a.anomaly_id)) return {};
        return { liveAnomalies: [a, ...s.liveAnomalies].slice(0, 200), lastMessageAt: Date.now() };
      }
      if (msg.type === "replay") {
        const r = msg.data as unknown as ReplayState;
        syncClock(s.source, r.clock ?? null);
        return { replay: r, alertTick: r.status === "loading" ? s.alertTick + 1 : s.alertTick };
      }
      if (msg.type !== "observation") return { lastMessageAt: Date.now() };
      if (msg.data.source && msg.data.source !== s.source) return {};
      const latest = applyObservation(s.latest, msg);
      if (latest === s.latest) return { lastMessageAt: Date.now() };
      const keys = Object.keys(msg.data.metrics ?? {});
      const kind = keys.length && keys.every((k) => ["pm2_5", "pm10", "aqi"].includes(k)) ? "air" : "weather";
      const recent = [
        { station_id: msg.data.station_id!, at: Date.now(), kind, qc_flag: msg.data.qc_flag ?? null } as RecentUpdate,
        ...s.recent,
      ].slice(0, RECENT_MAX);
      return { latest, recent, lastMessageAt: Date.now(), messages: s.messages + 1 };
    }),
  setWs: (ws) => set({ ws }),
  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
  setSidebar: (sidebarCollapsed) => set({ sidebarCollapsed }),
}));
