import { describe, expect, it } from "vitest";
import { aqiLevel, colorExpression, colorFor, fmtNumber, fmtValue, METRICS } from "./metrics";
import { applyObservation, backoffMs, kpis, mergeSnapshot, wsUrl, type LatestMap } from "./state";
import type { LiveMessage } from "./types";

describe("metrics", () => {
  it("nội suy màu khớp điểm mốc và chặn hai đầu", () => {
    expect(colorFor("temperature_2m", 27)).toBe("#eb6834");
    expect(colorFor("temperature_2m", -5)).toBe("#fbf3dc");
    expect(colorFor("temperature_2m", 99)).toBe("#5e1224");
    expect(colorFor("temperature_2m", null)).toBe("#6b7280");
  });
  it("AQI theo mức VN_AQI", () => {
    expect(aqiLevel(50).label).toBe("Tốt");
    expect(aqiLevel(51).label).toBe("Trung bình");
    expect(aqiLevel(151).label).toBe("Xấu");
    expect(aqiLevel(480).label).toBe("Nguy hại");
    expect(colorFor("aqi", 120)).toBe("#ff7e00");
  });
  it("biểu thức MapLibre đúng cấu trúc", () => {
    const e = colorExpression("aqi") as unknown[];
    expect(e[0]).toBe("case");
    const step = e[3] as unknown[];
    expect(step[0]).toBe("step");
    expect(step.length).toBe(3 + 2 * 5);
    const i = colorExpression("pm2_5") as unknown[];
    expect((i[3] as unknown[])[0]).toBe("interpolate");
    expect((i[3] as unknown[]).length).toBe(3 + 2 * METRICS.pm2_5.stops.length);
  });
  it("định dạng số kiểu Việt Nam", () => {
    expect(fmtNumber(1234.5, 1)).toBe("1.234,5");
    expect(fmtValue("temperature_2m", 25.25)).toBe("25,3 °C");
    expect(fmtValue("aqi", 87)).toBe("87");
    expect(fmtValue("pm2_5", null)).toBe("–");
  });
});

const obs = (id: string, t: string, metrics: Record<string, number>, source = "open_meteo"): LiveMessage => ({
  type: "observation", ts: t, data: { station_id: id, source, event_time: t, metrics, qc_flag: "ok" },
});

describe("state", () => {
  it("gộp thời tiết và bụi đến ở message khác nhau", () => {
    let s: LatestMap = {};
    s = applyObservation(s, obs("A", "2026-11-09T14:00:00Z", { temperature_2m: 20 }), 1);
    s = applyObservation(s, obs("A", "2026-11-09T13:00:00Z", { pm2_5: 40, aqi: 90 }), 2);
    expect(s.A.metrics.temperature_2m).toBe(20);
    expect(s.A.metrics.aqi).toBe(90);
    expect(s.A.event_time).toBe("2026-11-09T14:00:00Z");
    expect(s.A.aq_time).toBe("2026-11-09T13:00:00Z");
  });
  it("bỏ message cũ hơn, trả nguyên object", () => {
    const s1 = applyObservation({}, obs("A", "2026-11-09T14:00:00Z", { temperature_2m: 20 }));
    const s2 = applyObservation(s1, obs("A", "2026-11-09T13:45:00Z", { temperature_2m: 30 }));
    expect(s2).toBe(s1);
  });
  it("snapshot không ghi đè dữ liệu live mới hơn", () => {
    const live = applyObservation({}, obs("A", "2026-11-09T14:15:00Z", { temperature_2m: 21 }), 5);
    const merged = mergeSnapshot(live, [
      { station_id: "A", event_time: "2026-11-09T14:00:00Z", aq_time: null, qc_flag: "ok", metrics: { temperature_2m: 20 } },
      { station_id: "B", event_time: "2026-11-09T14:00:00Z", aq_time: null, qc_flag: "ok", metrics: { temperature_2m: 30 } },
    ]);
    expect(merged.A.metrics.temperature_2m).toBe(21);
    expect(merged.B.metrics.temperature_2m).toBe(30);
  });
  it("KPI", () => {
    let s: LatestMap = {};
    s = applyObservation(s, obs("A", "2026-11-09T14:00:00Z", { temperature_2m: 20, aqi: 160 }));
    s = applyObservation(s, obs("B", "2026-11-09T14:00:00Z", { temperature_2m: 33 }));
    const k = kpis(s, { A: "Hà Nội", B: "Vinh" });
    expect(k.reporting).toBe(2);
    expect(k.hottest?.name).toBe("Vinh");
    expect(k.worstAqi?.v).toBe(160);
  });
  it("URL WebSocket và backoff", () => {
    expect(wsUrl({ protocol: "http:", host: "localhost:5173" }, "simulator")).toBe("ws://localhost:5173/ws/live?source=simulator");
    expect(wsUrl({ protocol: "https:", host: "rwav.vn" }, "open_meteo")).toBe("wss://rwav.vn/ws/live?source=open_meteo");
    expect(backoffMs(0, 0.5)).toBe(1000);
    expect(backoffMs(10, 0.5)).toBe(30000);
  });
});
