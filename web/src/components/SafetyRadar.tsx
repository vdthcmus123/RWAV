// Biểu đồ đa giác "Mức an toàn thời tiết" (radar): mỗi đỉnh một yếu tố, điểm 1–10 theo cấp của tiêu chuẩn.
import { useQueries } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { useMemo } from "react";
import { api } from "../lib/api";
import { INK, legendBase, tooltipBase } from "../lib/chart";
import { fmtNumber } from "../lib/metrics";
import { FACTORS, type SafetyInputs, type SafetyResult } from "../lib/safety";
import type { SeriesPoint } from "../lib/types";
import { hourVN } from "../lib/weather";
import { EChart } from "./EChart";

/** Trung bình các giờ có số liệu trong 24 giờ qua (kèm số giờ; đủ chuẩn khi ≥ 18/24 giờ). */
const mean24 = (pts: SeriesPoint[] | undefined) => {
  const vs = (pts ?? []).map((p) => p.v).filter((v): v is number => v !== null);
  return { v: vs.length ? vs.reduce((a, b) => a + b, 0) / vs.length : null, n: vs.length };
};

/** Số liệu phụ cho chấm điểm: nhiệt độ TB 24 giờ, PM2.5 TB 24 giờ (DB) và chỉ số UV giờ hiện tại (Open-Meteo, cache 30 phút). */
export function useSafetyExtras(stationIds: string[], source: string): Record<string, Omit<SafetyInputs, "m">> {
  const ts = useQueries({
    queries: stationIds.flatMap((id) => ["temperature_2m", "pm2_5"].map((metric) => ({
      queryKey: ["ts", id, metric, source, 24],
      queryFn: () => api.timeseries(id, metric, source, 24, "hour"),
      refetchInterval: 300_000,
    }))),
  });
  const fc = useQueries({
    queries: stationIds.map((id) => ({ queryKey: ["forecast", id], queryFn: () => api.forecast(id), staleTime: 15 * 60_000, retry: 1 })),
  });
  const key = [...ts, ...fc].map((q) => q.dataUpdatedAt).join(",");
  return useMemo(() => {
    const now = hourVN();
    const out: Record<string, Omit<SafetyInputs, "m">> = {};
    stationIds.forEach((id, i) => {
      const uvRow = fc[i]?.data?.hourly.find((h) => h.t === now);
      const t = mean24(ts[2 * i]?.data?.points);
      const p = mean24(ts[2 * i + 1]?.data?.points);
      out[id] = { tavg24: t.v, tavgHours: t.n, pm24: p.v, pmHours: p.n, uv: typeof uvRow?.uv_index === "number" ? uvRow.uv_index : null };
    });
    return out;
  }, [key, stationIds.join()]); // eslint-disable-line react-hooks/exhaustive-deps
}

export interface RadarSeries {
  name: string;
  color: string;
  result: SafetyResult;
}

export function SafetyRadar({ series, showValues = false }: { series: RadarSeries[]; showValues?: boolean }) {
  const option = useMemo<EChartsOption>(() => ({
    legend: series.length > 1 ? { ...legendBase, bottom: 0, icon: "circle", itemWidth: 8, data: series.map((s) => s.name) } : undefined,
    tooltip: {
      ...tooltipBase, trigger: "item",
      formatter: (p: unknown) => {
        const s = series.find((x) => x.name === (p as { name: string }).name);
        if (!s) return "";
        const rows = s.result.factors.map((f, i) => {
          const meta = FACTORS[i];
          return `<div style="display:flex;justify-content:space-between;gap:14px"><span style="color:${INK.secondary}">${f.label}</span>
            <span>${f.value === null ? "–" : `${fmtNumber(f.value, meta.decimals)} · ${f.category}`} · <b>${f.score === null ? "–" : fmtNumber(f.score, 1)}</b></span></div>`;
        }).join("");
        return `<div style="margin-bottom:4px;font-weight:600">${s.name}</div>${rows}`;
      },
    },
    radar: {
      indicator: FACTORS.map((f, i) => ({
        name: series.length === 1 && series[0].result.factors[i].score === null ? `${f.label} (chưa có)` : f.label, min: 0, max: 10,
      })),
      shape: "polygon", splitNumber: 5, startAngle: 90,
      radius: series.length > 1 ? "64%" : "70%", center: ["50%", series.length > 1 ? "48%" : "52%"],
      axisName: { color: INK.secondary, fontSize: 11.5 },
      axisLine: { lineStyle: { color: "rgba(148,163,184,0.2)" } },
      splitLine: { lineStyle: { color: "rgba(148,163,184,0.2)" } },
      splitArea: { areaStyle: { color: ["rgba(255,255,255,0.012)", "rgba(255,255,255,0.035)"] } },
    },
    series: [{
      type: "radar",
      emphasis: { lineStyle: { width: 3 }, areaStyle: { opacity: 0.35 } },
      data: series.map((s) => ({
        name: s.name,
        value: s.result.factors.map((f) => f.score ?? 0),
        symbol: "circle", symbolSize: 6,
        lineStyle: { color: s.color, width: 2 },
        itemStyle: { color: s.color, borderColor: "#0f1623", borderWidth: 1.5 },
        areaStyle: { color: s.color, opacity: series.length > 1 ? 0.1 : 0.22 },
        label: showValues ? { show: true, color: INK.primary, fontSize: 10.5, position: "inside", distance: 0, offset: [0, 12],
          formatter: (p: { value: unknown }) => fmtNumber(p.value as number, 1) } : undefined,
      })),
    }],
  }), [series, showValues]);
  return <EChart option={option} ariaLabel="Biểu đồ đa giác mức an toàn thời tiết" />;
}
