// Biểu đồ chuỗi thời gian của một điểm: nhiều biến cùng đơn vị (không dùng 2 trục), tuỳ chọn dải khí hậu nền.
import { useQueries } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { useMemo } from "react";
import { api } from "../lib/api";
import { axisBase, fmtFull, INK, legendBase, num, timeAxisLabel, tipRow, tooltipBase, breakGaps } from "../lib/chart";
import { AQI_LEVELS, aqiLevel, fmtNumber } from "../lib/metrics";
import type { AnomalyItem, SeriesPoint } from "../lib/types";
import { DOWN, TYPE_LABEL, UP } from "../lib/anomaly";
import { useStore } from "../store";
import { EChart } from "./EChart";
import { Empty, ErrorBox, Skeleton } from "./ui";

export interface SeriesSpec {
  metric: string;
  label: string;
  color: string;
  type?: "line" | "bar";
  dashed?: boolean;
}

export function useSeries(stationId: string, source: string, hours: number, metrics: string[]) {
  return useQueries({
    queries: metrics.map((m) => ({
      queryKey: ["ts", stationId, m, source, hours],
      queryFn: () => api.timeseries(stationId, m, source, hours, "hour"),
      refetchInterval: 120_000,
    })),
  });
}

export function SeriesChart({ stationId, source, hours, series, unit, decimals = 1, baseline = false, aqiBands = false, height = "100%", anomalies = [] }: {
  stationId: string; source: string; hours: number; series: SeriesSpec[]; unit: string; decimals?: number;
  baseline?: boolean; aqiBands?: boolean; height?: string; anomalies?: AnomalyItem[];
}) {
  const qs = useSeries(stationId, source, hours, series.map((s) => s.metric));
  const loading = qs.some((q) => q.isLoading);
  const err = qs.find((q) => q.isError)?.error;
  const data = qs.map((q) => q.data?.points ?? []);
  const key = qs.map((q) => q.dataUpdatedAt).join(",");

  const openExplain = useStore((s) => s.openExplain);   // gọi hook trước mọi lệnh return sớm
  const option = useMemo<EChartsOption | null>(() => {
    if (!data.some((d) => d.some((p) => p.v !== null))) return null;
    const t = (p: SeriesPoint) => new Date(p.t).getTime();
    const out: NonNullable<EChartsOption["series"]> = [];
    const base = data[0];
    const hasBase = baseline && base.some((p) => p.p05 !== null && p.p95 !== null);
    if (hasBase) {
      out.push(
        { name: "_lo", type: "line", stack: "clim", symbol: "none", silent: true, lineStyle: { opacity: 0 }, data: base.map((p) => [t(p), p.p05]) },
        { name: "Khoảng p05–p95 khí hậu", type: "line", stack: "clim", symbol: "none", silent: true, lineStyle: { opacity: 0 },
          areaStyle: { color: "#94a3b8", opacity: 0.16 }, itemStyle: { color: "#475569" },
          data: base.map((p) => [t(p), p.p05 !== null && p.p95 !== null ? p.p95 - p.p05 : null]) },
        { name: "TB khí hậu cùng giờ", type: "line", symbol: "none", lineStyle: { color: "#94a3b8", width: 1.2, type: "dashed" },
          itemStyle: { color: "#94a3b8" }, data: base.map((p) => [t(p), p.mean]) },
      );
    }
    series.forEach((s, i) => {
      const pts = breakGaps(data[i].map((p) => [t(p), p.v]));
      if (s.type === "bar") {
        out.push({ name: s.label, type: "bar", data: pts, barMaxWidth: 8, itemStyle: { color: s.color, borderRadius: [3, 3, 0, 0] } });
      } else if (aqiBands) {
        out.push({ name: s.label, type: "bar", barMaxWidth: 8,
          data: data[i].map((p) => ({ value: [t(p), p.v], itemStyle: { color: p.v === null ? "transparent" : aqiLevel(p.v).color, borderRadius: [3, 3, 0, 0] } })) });
      } else {
        out.push({ name: s.label, type: "line", symbol: "none", connectNulls: false, data: pts,
          lineStyle: { color: s.color, width: 2, type: s.dashed ? "dashed" : "solid" }, itemStyle: { color: s.color } });
      }
    });
    const anoms = anomalies.filter((a) => series.some((s) => s.metric === a.metric));
    if (anoms.length) {
      out.push({
        name: "Bất thường", type: "scatter", symbol: "triangle", symbolSize: 11, z: 5,
        data: anoms.map((a) => ({ value: [new Date(a.event_time).getTime(), a.value], symbolRotate: a.deviation >= 0 ? 0 : 180,
          itemStyle: { color: a.deviation >= 0 ? UP : DOWN, borderColor: "#0f1623", borderWidth: 1.5 }, a })),
        itemStyle: { color: UP },
      });
    }
    const legendNames = [...(hasBase ? ["Khoảng p05–p95 khí hậu", "TB khí hậu cùng giờ"] : []), ...(series.length > 1 || hasBase ? series.map((s) => s.label) : []),
      ...(anoms.length ? ["Bất thường"] : [])];
    return {
      grid: { left: 46, right: aqiBands ? 74 : 14, top: legendNames.length ? 30 : 12, bottom: 24 },
      legend: legendNames.length ? { ...legendBase, top: 0, right: 0, data: legendNames } : undefined,
      tooltip: {
        ...tooltipBase, trigger: "axis",
        formatter: (ps: unknown) => {
          const arr = ps as { axisValue: number; dataIndex: number }[];
          if (!arr.length) return "";
          const idx = arr[0].dataIndex;
          const rows = series.map((s, i) => {
            const v = data[i][idx]?.v ?? null;
            const c = aqiBands && v !== null ? aqiLevel(v).color : s.color;
            return tipRow(c, s.label, v === null ? "–" : `${num(v, decimals)} ${unit}${aqiBands ? ` · ${aqiLevel(v).label}` : ""}`);
          });
          const b = base[idx];
          if (hasBase && b && b.mean !== null) {
            const v = data[0][idx]?.v;
            rows.push(tipRow("#94a3b8", "TB khí hậu", `${num(b.mean, decimals)} ${unit}`));
            if (typeof v === "number") {
              const dv = v - b.mean;
              rows.push(`<div style="color:${INK.muted};margin-top:2px">Lệch ${dv >= 0 ? "+" : ""}${fmtNumber(dv, decimals)} ${unit}${b.std ? ` (z = ${fmtNumber(dv / b.std, 1)})` : ""}</div>`);
            }
          }
          for (const p of ps as { seriesName: string; data: { a?: AnomalyItem } }[]) {
            const an = p.seriesName === "Bất thường" ? p.data?.a : undefined;
            if (an) rows.push(`<div style="margin-top:4px;color:${an.deviation >= 0 ? UP : DOWN}">▲ Bất thường · ${TYPE_LABEL[an.anomaly_type]} · z = ${fmtNumber(an.deviation, 2)}</div><div style="color:${INK.muted}">Bấm vào ▲ để AI giải thích vì sao</div>`);
          }
          return `<div style="margin-bottom:4px;color:${INK.secondary}">${fmtFull(arr[0].axisValue)}</div>${rows.join("")}`;
        },
      },
      xAxis: { type: "time", ...axisBase, splitLine: { show: false }, axisLabel: { ...axisBase.axisLabel, formatter: timeAxisLabel, hideOverlap: true } },
      yAxis: {
        type: "value", ...axisBase, scale: !series.some((s) => s.type === "bar") && !aqiBands,
        ...(unit === "%" ? { max: 100 } : {}),
        axisLabel: { ...axisBase.axisLabel, formatter: (v: number) => fmtNumber(v, decimals > 0 && Math.abs(v) < 10 ? 1 : 0) },
        ...(aqiBands ? { min: 0, max: (v: { max: number }) => Math.max(100, Math.ceil(v.max / 50) * 50) } : {}),
      },
      ...(aqiBands ? { visualMap: undefined } : {}),
      series: aqiBands ? [...out, {
        type: "line", data: [], markLine: { silent: true, symbol: "none", label: { color: INK.muted, fontSize: 10, formatter: "{b}", position: "end" },
          lineStyle: { color: INK.axis, type: "dotted" },
          data: AQI_LEVELS.slice(0, 4).map((l) => ({ yAxis: l.max, name: l.label })) },
      }] : out,
    };
  }, [key, series, unit, decimals, baseline, aqiBands, anomalies]); // eslint-disable-line react-hooks/exhaustive-deps

  if (err) return <ErrorBox error={err} />;
  if (loading) return <Skeleton className="h-full" />;
  if (!option) return <Empty title="Chưa có số liệu trong khoảng thời gian này" hint="Thử nguồn khác hoặc khoảng thời gian dài hơn" />;
  return (
    <div style={{ height }} className="h-full">
      <EChart option={option} onClick={(p) => {
        const a = (p.data as { a?: AnomalyItem } | undefined)?.a;
        if (p.seriesName === "Bất thường" && a) openExplain(a);
      }} />
    </div>
  );
}
