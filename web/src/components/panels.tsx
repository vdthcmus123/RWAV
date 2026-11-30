// Các khối biểu đồ dùng ở trang Tổng quan, Phân tích và Hệ thống.
import { useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { useMemo, useState } from "react";
import { EChart } from "./EChart";
import { AqiPill, Empty, ErrorBox, Kpi, Panel, Segmented, Skeleton } from "./ui";
import {
  aqiDistribution, COMPASS_8, dominantDirection, groupBy, regionStats, topN, val, windRose, WIND_CLASSES,
} from "../lib/aggregate";
import { api } from "../lib/api";
import { axisBase, fmtFull, INK, legendBase, num, timeAxisLabel, tipRow, tooltipBase, breakGaps } from "../lib/chart";
import { useNow } from "../lib/hooks";
import { ago, colorFor, fmtNumber, fmtValue, METRICS, type MetricKey } from "../lib/metrics";
import { MACRO_COLOR, MACRO_ORDER, REGION_NAME, REGION_TO_MACRO } from "../lib/regions";
import { SEVERITY } from "../lib/alerts";
import { navigate } from "../lib/router";
import type { LatestMap } from "../lib/state";
import type { AlertItem, NationalPoint, Station } from "../lib/types";
import { useStore } from "../store";

// ------------------------------------------------------------------ KPI
// 5 thẻ KPI: một hàng ở màn rất rộng (2xl); hẹp hơn thì 3 + 2 lấp kín chiều ngang, không chừa ô trống.
const KPI3 = "md:col-span-2 2xl:col-span-1";
const KPI2 = "md:col-span-3 2xl:col-span-1";
export function KpiRow({ stations, latest }: { stations: Station[]; latest: LatestMap }) {
  const k = useMemo(() => {
    const ids = stations.map((s) => s.station_id);
    const reporting = ids.filter((id) => latest[id]).length;
    const suspect = ids.filter((id) => latest[id]?.qc_flag === "suspect").length;
    const temps = ids.map((id) => val(latest, id, "temperature_2m")).filter((v): v is number => v !== null);
    const [hot] = topN(stations, latest, "temperature_2m", 1);
    const [cold] = topN(stations, latest, "temperature_2m", 1, "asc");
    const [aqi] = topN(stations, latest, "aqi", 1);
    const [rain] = topN(stations, latest, "precip_1h", 1);
    const [gust] = topN(stations, latest, "wind_gusts_10m", 1);
    const raining = ids.filter((id) => (val(latest, id, "precip_1h") ?? 0) >= 0.1).length;
    const poorAir = ids.filter((id) => (val(latest, id, "aqi") ?? 0) > 100).length;
    return { reporting, suspect, mean: temps.length ? temps.reduce((a, b) => a + b, 0) / temps.length : null, hot, cold, aqi, rain, gust, raining, poorAir };
  }, [stations, latest]);
  const source = useStore((s) => s.source);
  const tick = useStore((s) => s.alertTick);
  const al = useQuery({ queryKey: ["alerts", source, "active", tick], queryFn: () => api.alerts(source, "active"), refetchInterval: 60_000 });
  const active = al.data?.items ?? [];
  const top = active.reduce<AlertItem | null>((m, a) => (!m || SEVERITY[a.severity].rank > SEVERITY[m.severity].rank ? a : m), null);
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-6 2xl:grid-cols-5">
      <a href="#/alerts" className={`block ${KPI3}`}>
        <Kpi label="Cảnh báo đang mở" value={active.length} accent={top ? SEVERITY[top.severity].color : undefined}
          sub={top ? <span style={{ color: SEVERITY[top.severity].color }}>{top.title} · {REGION_NAME[top.region] ?? top.region}</span>
            : <>Không có cảnh báo · {k.reporting}/{stations.length} điểm có số liệu{k.suspect ? `, ${k.suspect} QC nghi vấn` : ""}</>} />
      </a>
      <div className={KPI3}><Kpi label="Nhiệt độ" value={fmtNumber(k.hot?.v, 1)} unit="°C" accent={colorFor("temperature_2m", k.hot?.v)}
        sub={k.hot ? <>Nóng nhất {k.hot.station.name} · TB {fmtNumber(k.mean, 1)}° · thấp nhất {fmtNumber(k.cold?.v, 1)}°</> : "–"} /></div>
      <div className={KPI3}><Kpi label="AQI cao nhất" value={fmtNumber(k.aqi?.v, 0)} accent={colorFor("aqi", k.aqi?.v)}
        sub={k.aqi ? <>{k.aqi.station.name} · {k.poorAir} điểm từ mức Kém</> : "–"} /></div>
      <div className={KPI2}><Kpi label="Mưa 1 giờ qua" value={fmtNumber(k.rain?.v ?? 0, 1)} unit="mm" accent={k.rain && k.rain.v > 0 ? colorFor("precip_1h", Math.max(2, k.rain.v)) : undefined}
        sub={k.raining ? <>{k.raining} điểm có mưa · lớn nhất {k.rain?.station.name}</> : "Không nơi nào có mưa"} /></div>
      <div className={`col-span-2 ${KPI2}`}><Kpi label="Gió giật mạnh nhất" value={fmtNumber(k.gust?.v, 0)} unit="km/h" accent={colorFor("wind_gusts_10m", k.gust?.v)}
        sub={k.gust ? <>{k.gust.station.name}{k.gust.v >= 62 ? " · ≥ cấp 8" : ""}</> : "–"} /></div>
    </div>
  );
}

// ------------------------------------------------------------------ Diễn biến 48 giờ toàn quốc
/** Thang nhiệt: xanh dương (lạnh) → xanh ngọc → vàng → cam → đỏ (nóng). */
const HEAT = ["#3987e5", "#22b3b3", "#e0b31f", "#eb6834", "#e0393e"];
function heatColor(f: number): string {
  const x = Math.min(1, Math.max(0, f)) * (HEAT.length - 1);
  const i = Math.min(HEAT.length - 2, Math.floor(x)), k = x - i;
  const c = (h: string) => [1, 3, 5].map((j) => parseInt(h.slice(j, j + 2), 16));
  const a = c(HEAT[i]), b = c(HEAT[i + 1]);
  return "#" + a.map((v, j) => Math.round(v + (b[j] - v) * k).toString(16).padStart(2, "0")).join("");
}
const NAT: Partial<Record<MetricKey, { mean: string; min?: string; max: string; d: number }>> = {
  temperature_2m: { mean: "temp_mean", min: "temp_min", max: "temp_max", d: 1 },
  relative_humidity_2m: { mean: "rh_mean", min: "rh_min", max: "rh_max", d: 0 },
  precip_1h: { mean: "precip_mean", max: "precip_max", d: 1 },
  wind_gusts_10m: { mean: "gust_mean", max: "gust_max", d: 0 },
  wind_speed_10m: { mean: "wind_mean", max: "wind_max", d: 0 },
  surface_pressure: { mean: "pres_mean", min: "pres_min", max: "pres_max", d: 1 },
  pm2_5: { mean: "pm25_mean", max: "pm25_max", d: 0 },
  aqi: { mean: "aqi_mean", max: "aqi_max", d: 0 },
};
const natMetric = (m: MetricKey): MetricKey => (NAT[m] ? m : "temperature_2m");

/** Diễn biến 48 giờ toàn quốc. Mặc định chỉ đường trung bình với trục co sát dữ liệu để thấy rõ biến thiên nhỏ;
 * chế độ "Kèm min–max" thêm dải thấp nhất – cao nhất qua mọi điểm (trục rộng hơn). */
export function NationalTrendPanel({ source, metric, className = "" }: { source: string; metric: MetricKey; className?: string }) {
  const [mode, setMode] = useState<"mean" | "range">("mean");
  const m = natMetric(metric);
  const meta = METRICS[m];
  return (
    <Panel className={className} title={`${meta.label} toàn quốc · 48 giờ qua`}
      subtitle={mode === "mean" ? `${meta.unit || "Chỉ số"} · trung bình các điểm theo giờ — trục co theo dữ liệu để thấy rõ biến thiên${m === "temperature_2m" ? " · màu: xanh mát → đỏ nóng" : ""}`
        : `${meta.unit || "Chỉ số"} · đường: trung bình · dải/đường đứt: thấp nhất – cao nhất qua mọi điểm`}
      actions={<Segmented size="xs" label="Chế độ" value={mode} onChange={setMode}
        options={[{ key: "mean", label: "Trung bình" }, { key: "range", label: "Kèm min–max" }]} />}>
      <NationalTrend source={source} metric={metric} mode={mode} />
    </Panel>
  );
}

function NationalTrend({ source, metric, mode }: { source: string; metric: MetricKey; mode: "mean" | "range" }) {
  const q = useQuery({ queryKey: ["national", source], queryFn: () => api.national(source, 48), refetchInterval: 120_000 });
  const m = natMetric(metric);
  const spec = NAT[m]!;
  const meta = METRICS[m];
  const option = useMemo<EChartsOption | null>(() => {
    const pts = q.data?.points ?? [];
    if (!pts.length) return null;
    const get = (p: NationalPoint, k?: string) => (k && typeof p[k] === "number" ? (p[k] as number) : null);
    const t = (p: NationalPoint) => new Date(p.t).getTime();
    const color = m === "aqi" ? "#c98500" : m === "pm2_5" ? "#d95926" : m === "precip_1h" ? "#3987e5" : m === "relative_humidity_2m" ? "#199e70" : m === "wind_gusts_10m" || m === "wind_speed_10m" ? "#9085e9" : m === "surface_pressure" ? "#5b8def" : "#eb6834";
    const means = pts.map((p) => get(p, spec.mean)).filter((v): v is number => v !== null);
    const lo = Math.min(...means), hi = Math.max(...means);
    const pad = Math.max((hi - lo) * 0.18, m === "temperature_2m" ? 0.3 : 0.5);
    const series: EChartsOption["series"] = [];
    // Nhiệt độ: tô màu đường theo giá trị — lạnh (xanh) → nóng (đỏ), thang co theo khoảng dữ liệu đang xem
    const heat = m === "temperature_2m" && hi > lo;
    if (mode === "range" && spec.min) {
      series.push(
        { name: "lo", type: "line", stack: "band", data: breakGaps(pts.map((p) => [t(p), get(p, spec.min)])), lineStyle: { opacity: 0 }, symbol: "none", silent: true },
        { name: "Dải", type: "line", stack: "band", symbol: "none", silent: true, lineStyle: { opacity: 0 },
          areaStyle: { color, opacity: 0.18 },
          data: breakGaps(pts.map((p) => { const a = get(p, spec.min); const b = get(p, spec.max); return [t(p), a !== null && b !== null ? b - a : null]; })) },
      );
    } else if (mode === "range") {
      series.push({ name: "Cao nhất", type: "line", symbol: "none", data: breakGaps(pts.map((p) => [t(p), get(p, spec.max)])),
        lineStyle: { width: 1.5, type: "dashed", color, opacity: 0.6 }, itemStyle: { color } });
    }
    series.push({
      name: "Trung bình", type: "line", symbol: "none", smooth: 0.25, data: breakGaps(pts.map((p) => [t(p), get(p, spec.mean)])),
      lineStyle: heat ? { width: 2.6 } : { width: 2.2, color }, itemStyle: heat ? undefined : { color },
      areaStyle: mode !== "mean" ? undefined : heat ? { opacity: 0.12 } : { color: { type: "linear", x: 0, y: 0, x2: 0, y2: 1,
        colorStops: [{ offset: 0, color: color + "55" }, { offset: 1, color: color + "00" }] } },
      markPoint: mode === "mean" ? {
        symbol: "circle", symbolSize: 7, itemStyle: { color, borderColor: "#0f1623", borderWidth: 2 },
        label: { color: INK.primary, fontSize: 11, position: "top", distance: 6, formatter: (p: { value: unknown }) => fmtNumber(p.value as number, spec.d) },
        data: [
          { type: "max", name: "max", itemStyle: heat ? { color: HEAT[HEAT.length - 1] } : undefined },
          { type: "min", name: "min", label: { position: "bottom" }, itemStyle: heat ? { color: HEAT[0] } : undefined },
        ],
      } : undefined,
    });
    return {
      grid: { left: 44, right: 16, top: 18, bottom: 26 },
      tooltip: {
        ...tooltipBase, trigger: "axis",
        formatter: (ps: unknown) => {
          const arr = ps as { dataIndex: number }[];
          const p = pts[arr[0]?.dataIndex ?? 0];
          const mv = get(p, spec.mean);
          const dot = heat && mv !== null ? heatColor((mv - lo) / (hi - lo)) : color;
          const rows = [tipRow(dot, "Trung bình", `${num(get(p, spec.mean), spec.d)} ${meta.unit}`)];
          if (spec.min) rows.push(tipRow("transparent", "Thấp nhất", `${num(get(p, spec.min), spec.d)} ${meta.unit}`));
          rows.push(tipRow("transparent", "Cao nhất", `${num(get(p, spec.max), spec.d)} ${meta.unit}`));
          rows.push(`<div style="color:${INK.muted};margin-top:4px">${p.stations} điểm${m === "precip_1h" ? ` · ${p.precip_stations} điểm có mưa` : ""}</div>`);
          return `<div style="margin-bottom:4px;color:${INK.secondary}">${fmtFull(p.t)}</div>${rows.join("")}`;
        },
      },
      xAxis: { type: "time", ...axisBase, splitLine: { show: false }, axisLabel: { ...axisBase.axisLabel, formatter: timeAxisLabel, hideOverlap: true } },
      yAxis: {
        type: "value", ...axisBase,
        ...(mode === "mean" ? { min: Math.floor((lo - pad) * 10) / 10, max: Math.ceil((hi + pad) * 10) / 10 } : { scale: m !== "precip_1h" }),
        axisLabel: { ...axisBase.axisLabel, showMinLabel: mode !== "mean", showMaxLabel: mode !== "mean", formatter: (v: number) => fmtNumber(v, mode === "mean" && hi - lo < 5 ? 1 : 0) },
      },
      visualMap: heat ? {
        show: false, type: "continuous", dimension: 1, seriesIndex: series.length - 1,
        min: lo, max: hi, inRange: { color: HEAT },
      } : undefined,
      series,
    };
  }, [q.data, m, spec, meta, mode]);
  if (q.isError) return <ErrorBox error={q.error} />;
  if (q.isLoading) return <Skeleton className="h-full" />;
  if (!option) return <Empty title="Chưa có dữ liệu theo giờ cho nguồn này" hint="obs_hourly cập nhật mỗi 5 phút" />;
  return <EChart option={option} ariaLabel={`Diễn biến ${meta.label} toàn quốc 48 giờ`} />;
}

// ------------------------------------------------------------------ AQI
export function AqiPanel({ stations, latest }: { stations: Station[]; latest: LatestMap }) {
  const dist = useMemo(() => aqiDistribution(latest), [latest]);
  const worst = useMemo(() => topN(stations, latest, "aqi", 5), [stations, latest]);
  if (!dist.total) return <Empty title="Chưa có số liệu AQI" hint="AQI giờ cần ≥ 2 trong 3 giờ PM gần nhất (NowCast)" />;
  return (
    <div className="flex h-full flex-col">
      <div className="flex h-7 w-full gap-[2px] overflow-hidden rounded-md" role="img"
        aria-label={dist.counts.filter((c) => c.n).map((c) => `${c.label}: ${c.n}`).join(", ")}>
        {dist.counts.filter((c) => c.n > 0).map((c) => (
          <div key={c.label} className="grid place-items-center text-[11px] font-semibold" title={`${c.label}: ${c.n} điểm`}
            style={{ width: `${(c.n / dist.total) * 100}%`, background: c.color, color: c.text, minWidth: 18 }}>
            {c.n}
          </div>
        ))}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-slate-400">
        {dist.counts.map((c) => (
          <span key={c.label} className="flex items-center gap-1">
            <span className="h-2 w-2 rounded-sm" style={{ background: c.color }} />
            {c.label} <b className="tabular-nums text-slate-200">{c.n}</b>
          </span>
        ))}
      </div>
      <ul className="mt-3 flex-1 space-y-1 overflow-auto">
        {worst.map(({ station, v }) => (
          <li key={station.station_id}>
            <a href={`#/station/${station.station_id}`} className="flex items-center gap-2 rounded-md px-1.5 py-1 text-xs hover:bg-white/[0.05]">
              <span className="flex-1 truncate text-slate-200">{station.name}<span className="text-slate-500"> · {station.province}</span></span>
              <span className="tabular-nums text-slate-400">PM2.5 {fmtNumber(val(latest, station.station_id, "pm2_5"), 0)}</span>
              <AqiPill v={v} size="sm" />
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ------------------------------------------------------------------ theo vùng (strip plot)
export function RegionStrip({ stations, latest, metric }: { stations: Station[]; latest: LatestMap; metric: MetricKey }) {
  const regs = useMemo(() => regionStats(stations, latest, metric), [stations, latest, metric]);
  const meta = METRICS[metric];
  const option = useMemo<EChartsOption>(() => {
    const pts: { value: [number, number]; name: string; id: string; itemStyle: { color: string } }[] = [];
    regs.forEach((r, i) => r.items.forEach((it, j) => {
      const jitter = ((j * 37) % 11) / 11 - 0.5; // lệch dọc cố định, tránh chồng điểm
      pts.push({ value: [it.v, i + jitter * 0.5], name: it.station.name, id: it.station.station_id, itemStyle: { color: colorFor(metric, it.v) } });
    }));
    return {
      grid: { left: 118, right: 16, top: 6, bottom: 26 },
      tooltip: {
        ...tooltipBase, trigger: "item",
        formatter: (p: unknown) => {
          const d = (p as { data: { name: string; value: [number, number] }; seriesName: string });
          if (d.seriesName === "mean") return `${REGION_NAME[regs[Math.round(d.data.value[1])].key]}<br/>Trung bình <b>${fmtValue(metric, d.data.value[0])}</b>`;
          return `${d.data.name}<br/><b>${fmtValue(metric, d.data.value[0])}</b>`;
        },
      },
      xAxis: { type: "value", ...axisBase, scale: true,
        axisLabel: { ...axisBase.axisLabel, formatter: (v: number) => fmtNumber(v, 0) } },
      yAxis: { type: "value", min: -0.5, max: regs.length - 0.5, inverse: true, interval: 0.5, ...axisBase, splitLine: { show: false },
        axisLabel: { ...axisBase.axisLabel, showMinLabel: true, showMaxLabel: true,
          formatter: (v: number) => (Math.abs(v - Math.round(v)) < 0.01 && regs[Math.round(v)] ? `${REGION_NAME[regs[Math.round(v)].key]} (${regs[Math.round(v)].n})` : "") } },
      series: [
        { name: "pts", type: "scatter", data: pts, symbolSize: 9, itemStyle: { borderColor: "#0f1623", borderWidth: 1.5, opacity: 0.95 } },
        { name: "mean", type: "scatter", symbol: "rect", symbolSize: [3, 20], itemStyle: { color: "#f8fafc" }, z: 3,
          data: regs.map((r, i) => (r.mean === null ? null : { value: [r.mean, i] })).filter(Boolean) as { value: [number, number] }[] },
      ],
    };
  }, [regs, metric, meta]);
  if (!regs.some((r) => r.n)) return <Empty title={`Chưa có số liệu ${meta.label.toLowerCase()}`} />;
  return <EChart option={option} onClick={(p) => { const id = (p.data as { id?: string })?.id; if (id) navigate(`/station/${id}`); }}
    ariaLabel={`${meta.label} theo vùng`} />;
}

// ------------------------------------------------------------------ hoa gió
const WIND_COLORS = ["#d4cff6", "#b0a7ef", "#9085e9", "#6c5ed9", "#4636b3"];
export function WindPanel({ latest, className = "h-[320px]" }: { latest: LatestMap; className?: string }) {
  const rose = useMemo(() => windRose(latest), [latest]);
  const dom = dominantDirection(rose.grid);
  const title = dom ? `Gió hướng ${DIR_NAME[dom.dir]} chiếm ${fmtNumber(dom.share * 100, 0)}% số điểm` : "Hoa gió hiện tại";
  const option = useMemo<EChartsOption>(() => ({
    polar: { radius: ["8%", "72%"], center: ["50%", "50%"] },
    angleAxis: { type: "category", data: COMPASS_8, startAngle: 90 + 22.5, clockwise: true, boundaryGap: true,
      axisLine: { lineStyle: { color: INK.axis } }, axisTick: { show: false }, axisLabel: { color: INK.secondary, fontSize: 11 },
      splitLine: { show: true, lineStyle: { color: INK.grid } } },
    radiusAxis: { type: "value", axisLabel: { show: false }, axisLine: { show: false }, axisTick: { show: false }, splitLine: { lineStyle: { color: INK.grid } } },
    tooltip: { ...tooltipBase, trigger: "item",
      formatter: (p: unknown) => { const d = p as { seriesName: string; name: string; value: number }; return `Gió ${DIR_NAME[d.name]} · ${d.seriesName} km/h<br/><b>${d.value}</b> điểm`; } },
    legend: { ...legendBase, bottom: 0, data: WIND_CLASSES.map((c) => c.label) },
    series: WIND_CLASSES.map((c, i) => ({
      type: "bar", coordinateSystem: "polar", stack: "w", name: c.label, data: rose.grid[i],
      itemStyle: { color: WIND_COLORS[i], borderColor: "#0f1623", borderWidth: 1 },
    })),
  }), [rose]);
  return (
    <Panel className={className} title={title} subtitle={`Hướng gió thổi tới, tốc độ km/h · ${rose.n} điểm${rose.calm ? ` (${rose.calm} lặng gió)` : ""}`}>
      {rose.n ? <EChart option={option} ariaLabel="Hoa gió" /> : <Empty title="Chưa có số liệu gió" />}
    </Panel>
  );
}
const DIR_NAME: Record<string, string> = { B: "Bắc", "ĐB": "Đông Bắc", "Đ": "Đông", "ĐN": "Đông Nam", N: "Nam", TN: "Tây Nam", T: "Tây", TB: "Tây Bắc" };

// ------------------------------------------------------------------ nhiệt độ – độ ẩm
export function TempHumidity({ stations, latest }: { stations: Station[]; latest: LatestMap }) {
  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 40, right: 14, top: 30, bottom: 30 },
    legend: { ...legendBase, top: 0, icon: "circle", itemWidth: 8 },
    tooltip: { ...tooltipBase, trigger: "item", formatter: (p: unknown) => {
      const d = (p as { data: { name: string; value: [number, number] } }).data;
      return `${d.name}<br/>${fmtNumber(d.value[0], 1)} °C · ${fmtNumber(d.value[1], 0)} %`;
    } },
    xAxis: { type: "value", ...axisBase, scale: true, axisLabel: { ...axisBase.axisLabel, formatter: (v: number) => fmtNumber(v, 0) } },
    yAxis: { type: "value", ...axisBase, scale: true, max: 100, axisLabel: { ...axisBase.axisLabel, formatter: "{value}%" } },
    series: MACRO_ORDER.map((m) => ({
      name: m, type: "scatter", symbolSize: 9,
      itemStyle: { color: MACRO_COLOR[m], borderColor: "#0f1623", borderWidth: 1.5 },
      data: stations.filter((s) => REGION_TO_MACRO[s.region_code] === m).flatMap((s) => {
        const t = val(latest, s.station_id, "temperature_2m");
        const h = val(latest, s.station_id, "relative_humidity_2m");
        return t === null || h === null ? [] : [{ name: s.name, id: s.station_id, value: [t, h] }];
      }),
    })),
  }), [stations, latest]);
  return <EChart option={option} onClick={(p) => { const id = (p.data as { id?: string })?.id; if (id) navigate(`/station/${id}`); }}
    ariaLabel="Tương quan nhiệt độ và độ ẩm" />;
}

// ------------------------------------------------------------------ mưa
export function RainPanel({ stations, latest, className = "h-[340px]" }: { stations: Station[]; latest: LatestMap; className?: string }) {
  const top = useMemo(() => topN(stations, latest, "precip_1h", 10).filter((x) => x.v >= 0.1), [stations, latest]);
  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 112, right: 40, top: 4, bottom: 4 },
    tooltip: { ...tooltipBase, trigger: "item", formatter: (p: unknown) => { const d = p as { name: string; value: number }; return `${d.name}<br/><b>${fmtNumber(d.value, 1)} mm</b> trong 1 giờ qua`; } },
    xAxis: { type: "value", show: false },
    yAxis: { type: "category", inverse: true, data: top.map((x) => x.station.name), ...axisBase, axisLine: { show: false } },
    series: [{ type: "bar", data: top.map((x) => ({ value: x.v, id: x.station.station_id })), barMaxWidth: 14,
      itemStyle: { color: "#3987e5", borderRadius: [0, 4, 4, 0] },
      label: { show: true, position: "right", color: INK.primary, fontSize: 11, formatter: (p: { value: unknown }) => fmtNumber(p.value as number, 1) } }],
  }), [top]);
  const reported = stations.filter((s) => val(latest, s.station_id, "precip_1h") !== null).length;
  return (
    <Panel className={className} title="Mưa 1 giờ qua · nhiều nhất" subtitle={`${top.length} / ${reported} điểm có mưa ≥ 0,1 mm`}>
      {top.length ? <EChart option={option} onClick={(p) => { const id = (p.data as { id?: string })?.id; if (id) navigate(`/station/${id}`); }} ariaLabel="Mưa 1 giờ" />
        : <Empty title="Không có mưa trong 1 giờ qua" hint={`${reported} điểm báo số liệu mưa`} />}
    </Panel>
  );
}

// ------------------------------------------------------------------ xếp hạng tỉnh
export function ProvinceRanking({ stations, latest, metric }: { stations: Station[]; latest: LatestMap; metric: MetricKey }) {
  const setProvince = useStore((s) => s.setProvince);
  const sel = useStore((s) => s.province);
  const rows = useMemo(() => Object.values(groupBy(stations, latest, metric, "province"))
    .sort((a, b) => (b.value ?? -Infinity) - (a.value ?? -Infinity)), [stations, latest, metric]);
  const vals = rows.map((r) => r.value).filter((v): v is number => v !== null);
  // đại lượng có gốc 0 có nghĩa (mưa, gió, bụi, AQI) -> thanh từ 0; còn lại (nhiệt, ẩm, áp suất) -> chấm trên thang min–max
  const zeroBased = ["precip_1h", "wind_speed_10m", "wind_gusts_10m", "pm2_5", "aqi"].includes(metric);
  const lo = zeroBased ? 0 : Math.min(...vals);
  const hi = Math.max(...vals, lo + 1e-9);
  const meta = METRICS[metric];
  return (
    <ol className="space-y-0.5">
      {rows.map((r, i) => (
        <li key={r.key}>
          <button onClick={() => setProvince(sel === r.key ? null : r.key)}
            className={`flex w-full items-center gap-2 rounded-md px-1.5 py-[3px] text-left text-xs transition ${sel === r.key ? "bg-white/10" : "hover:bg-white/[0.05]"}`}>
            <span className="w-5 text-right tabular-nums text-slate-500">{i + 1}</span>
            <span className="w-28 truncate text-slate-200">{r.key}</span>
            <span className={`relative flex-1 rounded-full ${zeroBased ? "h-2 bg-white/[0.04]" : "mx-1.5 h-px bg-white/15"}`}>
              {r.value !== null && (zeroBased ? (
                <span className="absolute inset-y-0 left-0 rounded-full" style={{
                  width: `${Math.max(2, ((r.value - lo) / (hi - lo)) * 100)}%`, background: colorFor(metric, r.value),
                }} />
              ) : (
                <span className="absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-panel" style={{
                  left: `${((r.value - lo) / (hi - lo)) * 100}%`, background: colorFor(metric, r.value),
                }} />
              ))}
            </span>
            <span className="w-14 text-right tabular-nums text-slate-100">{fmtNumber(r.value, meta.decimals)}</span>
          </button>
        </li>
      ))}
    </ol>
  );
}

// ------------------------------------------------------------------ luồng realtime
export function LiveFeed({ stations }: { stations: Station[] }) {
  const recent = useStore((s) => s.recent);
  const latest = useStore((s) => s.latest);
  const source = useStore((s) => s.source);
  const now = useNow(1000);
  const byId = useMemo(() => Object.fromEntries(stations.map((s) => [s.station_id, s])), [stations]);
  if (!recent.length) {
    return <Empty title="Chưa có bản tin mới từ khi mở trang"
      hint={source === "open_meteo" ? "Dữ liệu Open-Meteo cập nhật mỗi 15–60 phút — bản tin mới sẽ hiện ở đây." : "Chưa có bản tin."} />;
  }
  return (
    <ul className="space-y-0.5">
      {recent.map((r, i) => {
        const s = byId[r.station_id];
        const m = latest[r.station_id]?.metrics ?? {};
        return (
          <li key={`${r.station_id}-${r.at}-${i}`} className={`rounded-md px-2 py-1 text-xs transition-colors ${now - r.at < 4000 ? "bg-sky-500/10" : ""}`}>
            <div className="flex items-center gap-2">
              <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${r.kind === "air" ? "bg-amber-400" : "bg-sky-400"}`} />
              <a href={`#/station/${r.station_id}`} className="min-w-0 flex-1 truncate text-slate-200 hover:underline">{s?.name ?? r.station_id}
                <span className="text-slate-500"> · {s?.province}</span></a>
              {r.qc_flag === "suspect" && <span className="rounded bg-amber-400/15 px-1 text-[10px] text-amber-300">QC</span>}
              <span className="shrink-0 text-[11px] text-slate-500">{ago(new Date(r.at).toISOString(), Date.now())}</span>
            </div>
            <p className="truncate pl-3.5 tabular-nums text-slate-400">
              {r.kind === "air" ? <>PM2.5 {fmtNumber(m.pm2_5, 0)} µg/m³ · AQI {fmtNumber(m.aqi, 0)}</>
                : <>{fmtNumber(m.temperature_2m, 1)} °C · ẩm {fmtNumber(m.relative_humidity_2m, 0)}% · gió {fmtNumber(m.wind_speed_10m, 0)} km/h</>}
            </p>
          </li>
        );
      })}
    </ul>
  );
}
