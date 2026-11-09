import { useQuery } from "@tanstack/react-query";
import * as echarts from "echarts/core";
import { LineChart } from "echarts/charts";
import { GridComponent, LegendComponent, TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useMemo, useRef } from "react";
import { api } from "../lib/api";
import { aqiLevel, colorFor, fmtNumber, fmtTime, fmtValue, METRIC_ORDER, METRICS, type MetricKey } from "../lib/metrics";
import type { SeriesPoint, Station } from "../lib/types";
import { useStore } from "../store";

echarts.use([LineChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer]);

const hourFmt = new Intl.DateTimeFormat("vi-VN", { timeZone: "Asia/Ho_Chi_Minh", hour: "2-digit", day: "2-digit", month: "2-digit" });

export function StationPanel({ station }: { station: Station }) {
  const { source, metric, latest, select, setMetric } = useStore();
  const it = latest[station.station_id];
  const meta = METRICS[metric];
  const series = useQuery({
    queryKey: ["series", station.station_id, meta.seriesMetric, source],
    queryFn: () => api.timeseries(station.station_id, meta.seriesMetric, source, 72, "hour"),
    refetchInterval: 60_000,
  });

  return (
    <aside className="pointer-events-auto flex h-full w-full flex-col overflow-hidden border-l border-white/10 bg-ink-900/95 backdrop-blur sm:w-[420px]"
           aria-label={`Chi tiết ${station.name}`}>
      <div className="flex items-start justify-between border-b border-white/10 px-4 py-3">
        <div>
          <h2 className="text-lg font-semibold text-white">{station.name}</h2>
          <p className="text-xs text-slate-400">
            {station.province} · {station.region}
            {station.elevation_m ? ` · ${fmtNumber(station.elevation_m, 0)} m` : ""}
          </p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            Cập nhật {fmtTime(it?.event_time)} {it?.qc_flag === "suspect" && <span className="text-amber-400">· QC: nghi vấn</span>}
          </p>
        </div>
        <button onClick={() => select(null)} className="rounded p-1 text-slate-400 hover:bg-white/10 hover:text-white"
                aria-label="Đóng">✕</button>
      </div>

      <div className="grid grid-cols-2 gap-px bg-white/5">
        {METRIC_ORDER.map((m) => {
          const v = it?.metrics[m];
          const val = typeof v === "number" ? v : null;
          return (
            <button key={m} onClick={() => setMetric(m)}
                    className={`flex items-center justify-between bg-ink-900 px-4 py-2 text-left transition hover:bg-white/5 ${m === metric ? "ring-1 ring-inset ring-sky-400/60" : ""}`}>
              <span className="text-xs text-slate-400">{METRICS[m].label}</span>
              <span className="flex items-center gap-1.5 text-sm font-medium tabular-nums text-white">
                {val !== null && <span className="h-2 w-2 rounded-full" style={{ background: colorFor(m, val) }} />}
                {m === "aqi" && val !== null ? `${fmtNumber(val, 0)} · ${aqiLevel(val).label}` : fmtValue(m, val)}
              </span>
            </button>
          );
        })}
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-3">
        <div className="mb-1 flex items-baseline justify-between">
          <h3 className="text-sm font-medium text-slate-200">{meta.label} · 72 giờ qua</h3>
          <span className="text-[11px] text-slate-500">trung bình theo giờ</span>
        </div>
        {series.isLoading && <div className="h-56 animate-pulse rounded bg-white/5" />}
        {series.isError && <p className="text-sm text-rose-400">Không tải được chuỗi thời gian.</p>}
        {series.data && series.data.points.length === 0 && (
          <p className="py-8 text-center text-sm text-slate-500">Chưa có dữ liệu cho biến này.</p>
        )}
        {series.data && series.data.points.length > 0 && (
          <SeriesChart points={series.data.points} metric={metric} baseline={series.data.baseline} />
        )}
        {series.data?.baseline && (
          <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
            Dải xanh: khí hậu nền cùng tháng, cùng giờ (p05–p95, ERA5). Đường đứt: trung bình nền. Giá trị nằm ngoài dải là
            bất thường so với chính nơi này, thời điểm này.
          </p>
        )}
      </div>
    </aside>
  );
}

function SeriesChart({ points, metric, baseline }: { points: SeriesPoint[]; metric: MetricKey; baseline: boolean }) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const meta = METRICS[metric];
  const lineColor = metric === "aqi" ? "#f59e0b" : colorFor(metric, meta.stops[Math.floor(meta.stops.length * 0.7)][0]);

  const option = useMemo(() => {
    const t = points.map((p) => p.t);
    const band = baseline && points.some((p) => p.p05 !== null);
    return {
      animation: false,
      grid: { left: 40, right: 12, top: 16, bottom: 28 },
      tooltip: {
        trigger: "axis",
        backgroundColor: "#0f172a",
        borderColor: "rgba(255,255,255,0.1)",
        textStyle: { color: "#e2e8f0", fontSize: 12 },
        formatter: (ps: { dataIndex: number }[]) => {
          const p = points[ps[0].dataIndex];
          const base = band && p.mean !== null
            ? `<br/><span style="color:#94a3b8">Nền: ${fmtValue(metric, p.mean)} (p05–p95 ${fmtNumber(p.p05, meta.decimals)}–${fmtNumber(p.p95, meta.decimals)})</span>`
            : "";
          return `${fmtTime(p.t)}<br/><b>${fmtValue(metric, p.v)}</b>${base}`;
        },
      },
      xAxis: {
        type: "category", data: t, boundaryGap: false,
        axisLabel: { color: "#94a3b8", fontSize: 10, formatter: (v: string) => hourFmt.format(new Date(v)), interval: "auto" },
        axisLine: { lineStyle: { color: "#334155" } }, axisTick: { show: false },
      },
      yAxis: {
        type: "value", scale: true,
        axisLabel: { color: "#94a3b8", fontSize: 10 },
        splitLine: { lineStyle: { color: "rgba(255,255,255,0.06)" } },
      },
      series: [
        ...(band
          ? [
              { name: "p05", type: "line", data: points.map((p) => p.p05), stack: "band", symbol: "none",
                lineStyle: { opacity: 0 }, silent: true },
              { name: "dải nền", type: "line", data: points.map((p) => (p.p95 !== null && p.p05 !== null ? p.p95 - p.p05 : null)),
                stack: "band", symbol: "none", lineStyle: { opacity: 0 }, areaStyle: { color: "rgba(56,135,229,0.22)" }, silent: true },
              { name: "nền", type: "line", data: points.map((p) => p.mean), symbol: "none",
                lineStyle: { color: "#60a5fa", width: 1, type: "dashed" }, silent: true },
            ]
          : []),
        { name: meta.label, type: "line", data: points.map((p) => p.v), symbol: "none", connectNulls: false,
          lineStyle: { color: lineColor, width: 2 } },
      ],
    };
  }, [points, metric, baseline, meta, lineColor]);

  useEffect(() => {
    if (!el.current) return;
    chart.current = echarts.init(el.current, undefined, { renderer: "canvas" });
    const ro = new ResizeObserver(() => chart.current?.resize());
    ro.observe(el.current);
    return () => {
      ro.disconnect();
      chart.current?.dispose();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    chart.current?.setOption(option, true);
  }, [option]);

  return <div ref={el} className="h-56 w-full" />;
}
