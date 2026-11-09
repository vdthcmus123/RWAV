import { create } from "zustand";
import type { MetricKey } from "./lib/metrics";
import { applyObservation, mergeSnapshot, type LatestMap } from "./lib/state";
import type { LatestItem, LiveMessage, Source } from "./lib/types";

export type WsStatus = "connecting" | "open" | "closed";

interface State {
  source: Source;
  metric: MetricKey;
  selected: string | null;
  latest: LatestMap;
  ws: WsStatus;
  lastMessageAt: number | null;
  messages: number;
  setSource: (s: Source) => void;
  setMetric: (m: MetricKey) => void;
  select: (id: string | null) => void;
  loadSnapshot: (items: LatestItem[]) => void;
  receive: (msg: LiveMessage) => void;
  setWs: (s: WsStatus) => void;
}

export const useStore = create<State>((set) => ({
  source: "open_meteo",
  metric: "temperature_2m",
  selected: null,
  latest: {},
  ws: "connecting",
  lastMessageAt: null,
  messages: 0,
  setSource: (source) => set({ source, latest: {}, messages: 0 }),
  setMetric: (metric) => set({ metric }),
  select: (selected) => set({ selected }),
  loadSnapshot: (items) => set((s) => ({ latest: mergeSnapshot(s.latest, items) })),
  receive: (msg) =>
    set((s) => {
      if (msg.type !== "observation") return { lastMessageAt: Date.now() };
      if (msg.data.source && msg.data.source !== s.source) return {};
      const latest = applyObservation(s.latest, msg);
      return { latest, lastMessageAt: Date.now(), messages: s.messages + 1 };
    }),
  setWs: (ws) => set({ ws }),
}));
