import { describe, expect, it } from "vitest";
import { aqiDistribution, dominantDirection, groupBy, regionStats, topN, windRose } from "./aggregate";
import { rampExpression, stateColorExpression } from "./metrics";
import type { LatestMap } from "./state";
import type { Station } from "./types";
import { dayLabel, hourVN, todayVN, weatherInfo } from "./weather";

const st = (id: string, province: string, region_code: string): Station => ({
  station_id: id, name: id, province, region: "", region_code, lat: 0, lon: 0, elevation_m: 0, kind: "province_center",
});
const item = (metrics: Record<string, number | null>) => ({ station_id: "", event_time: null, aq_time: null, qc_flag: null, metrics, updated_at: 0 });
const STATIONS = [st("A", "Hà Nội", "dbbb"), st("B", "Hà Nội", "dbbb"), st("C", "Huế", "ttb"), st("D", "Cà Mau", "nb")];
const LATEST: LatestMap = {
  A: item({ temperature_2m: 20, aqi: 120, wind_direction_10m: 45, wind_speed_10m: 12, precip_1h: 0 }),
  B: item({ temperature_2m: 22, aqi: 60, wind_direction_10m: 50, wind_speed_10m: 30, precip_1h: 2.5 }),
  C: item({ temperature_2m: 26, aqi: 40, wind_direction_10m: 180, wind_speed_10m: 0.5 }),
};

describe("tổng hợp cho Dashboard", () => {
  it("theo tỉnh: trung bình, AQI lấy lớn nhất, đếm điểm thiếu số liệu", () => {
    const t = groupBy(STATIONS, LATEST, "temperature_2m", "province");
    expect(t["Hà Nội"].value).toBe(21);
    expect(t["Hà Nội"].min).toBe(20);
    expect(t["Cà Mau"].n).toBe(0);
    expect(t["Cà Mau"].total).toBe(1);
    expect(t["Cà Mau"].value).toBe(null);
    expect(groupBy(STATIONS, LATEST, "aqi", "province")["Hà Nội"].value).toBe(120);
  });
  it("theo vùng giữ thứ tự Bắc -> Nam", () => {
    expect(regionStats(STATIONS, LATEST, "temperature_2m").map((r) => r.key)).toEqual(["dbbb", "ttb", "nb"]);
  });
  it("phân bố AQI đủ 6 mức", () => {
    const d = aqiDistribution(LATEST);
    expect(d.total).toBe(3);
    expect(d.counts.map((c) => c.n)).toEqual([1, 1, 1, 0, 0, 0]); // 40 Tốt · 60 Trung bình · 120 Kém
  });
  it("top N bỏ điểm thiếu số liệu", () => {
    expect(topN(STATIONS, LATEST, "precip_1h", 5).map((x) => x.station.station_id)).toEqual(["B", "A"]);
    expect(topN(STATIONS, LATEST, "temperature_2m", 1, "asc")[0].v).toBe(20);
  });
  it("hoa gió: lặng gió đếm riêng, hướng ĐB chiếm ưu thế", () => {
    const r = windRose(LATEST);
    expect(r.n).toBe(3);
    expect(r.calm).toBe(1);
    expect(r.grid[1][1] + r.grid[3][1]).toBe(2); // 12 km/h và 30 km/h, hướng ĐB
    expect(dominantDirection(r.grid)).toEqual({ dir: "ĐB", share: 1 });
  });
  it("biểu thức màu theo feature-state", () => {
    const e = stateColorExpression("temperature_2m") as unknown[];
    expect(e[0]).toBe("case");
    expect((rampExpression("aqi", ["get", "v"]) as unknown[])[0]).toBe("step");
  });
});

describe("thời tiết", () => {
  it("mã WMO -> mô tả", () => {
    expect(weatherInfo(0).label).toBe("Trời quang");
    expect(weatherInfo(95).icon).toBe("storm");
    expect(weatherInfo(null).label).toBe("–");
  });
  it("nhãn ngày và giờ VN", () => {
    expect(dayLabel("2026-11-10")).toBe("T3 10/11");
    expect(dayLabel("2026-11-10", "2026-11-10")).toBe("Hôm nay");
    expect(todayVN(new Date("2026-11-09T18:30:00Z"))).toBe("2026-11-10");
    expect(hourVN(new Date("2026-11-09T18:30:00Z"))).toBe("2026-11-10T01:00");
  });
});

describe("mức an toàn thời tiết", () => {
  it("chấm điểm theo mốc, chặn 1–10", async () => {
    const { scoreOf, FACTORS } = await import("./safety");
    const temp = FACTORS.find((f) => f.key === "temp")!.points;
    expect(scoreOf(temp, 25)).toBe(10);
    expect(scoreOf(temp, 35)).toBe(5);
    expect(scoreOf(temp, 36)).toBe(4);
    expect(scoreOf(temp, 50)).toBe(1);
    expect(scoreOf(temp, -10)).toBe(1);
  });
  it("chỉ số nóng gần bảng NOAA (30 °C, 70% ≈ 35 °C)", async () => {
    const { heatIndex } = await import("./safety");
    expect(heatIndex(30, 70)).toBeCloseTo(35.0, 0);
    expect(heatIndex(20, 50)).toBeLessThan(21);
  });
  it("tổng hợp: điểm TB, diện tích, thiếu yếu tố", async () => {
    const { safety, FACTORS } = await import("./safety");
    const perfect = safety({ temperature_2m: 24, relative_humidity_2m: 55, precip_1h: 0, wind_gusts_10m: 10, aqi: 20, pm2_5: 5 }, 0);
    expect(perfect.missing).toBe(0);
    expect(perfect.mean).toBe(10);
    expect(perfect.area).toBe(1);
    expect(perfect.factors).toHaveLength(FACTORS.length);
    const noClim = safety({ temperature_2m: 24 }, null);
    expect(noClim.area).toBe(null);
    expect(noClim.missing).toBe(FACTORS.length - 1); // chỉ có nhiệt độ (cảm giác nóng cần thêm độ ẩm)
  });
});
