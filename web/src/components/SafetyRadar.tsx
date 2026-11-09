// Biểu đồ đa giác "Mức an toàn thời tiết" (radar): mỗi đỉnh một yếu tố, điểm 1–10, diện tích càng lớn càng an toàn.
import { useQueries } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { useMemo } from "react";
import { api } from "../lib/api";
import { INK, legendBase, tooltipBase } from "../lib/chart";
import { fmtNumber } from "../lib/metrics";
import { FACTORS, type SafetyResult } from "../lib/safety";
import type { SeriesPoint } from "../lib/types";
import { EChart } from "./EChart";

/** z-score nhiệt độ giờ gần nhất so với khí hậu nền (cùng tháng, cùng giờ) cho từng điểm. */
export function useTempZ(stationIds: string[], source: string): Record<string, number | null> {
  const qs = useQueries({
    queries: stationIds.map((id) => ({
      queryKey: ["ts", id, "temperature_2m", source, 6],
      queryFn: () => api.timeseries(id, "temperature_2m", source, 6, "hour"),
      refetchInterval: 120_000,
    })),
  });
  const key = qs.map((q) => q.dataUpdatedAt).join(",");
  return useMemo(() => {
    const out: Record<string, number | null> = {};
    stationIds.forEach((id, i) => {
      const pts: SeriesPoint[] = qs[i]?.data?.points ?? [];
      const p = [...pts].reverse().find((x) => x.v !== null && x.mean !== null && x.std);
      out[id] = p ? (p.v! - p.mean!) / p.std! : null;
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
            <span>${f.value === null ? "–" : `${fmtNumber(f.value, meta.decimals)} ${meta.unit}`} · <b>${f.score === null ? "–" : fmtNumber(f.score, 1)}</b></span></div>`;
        }).join("");
        return `<div style="margin-bottom:4px;font-weight:600">${s.name}</div>${rows}`;
      },
    },
    radar: {
      indicator: FACTORS.map((f) => ({ name: f.label, min: 0, max: 10 })),
      shape: "polygon", splitNumber: 5, radius: series.length > 1 ? "64%" : "70%", center: ["50%", series.length > 1 ? "48%" : "52%"], startAngle: 90,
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
        label: showValues ? { show: true, color: INK.primary, fontSize: 10.5, position: "inside", distance: 0, offset: [0, 12], formatter: (p: { value: unknown }) => fmtNumber(p.value as number, 1) } : undefined,
      })),
    }],
  }), [series, showValues]);
  return <EChart option={option} ariaLabel="Biểu đồ đa giác mức an toàn thời tiết" />;
}
