// Anomaly Explorer: sự kiện bất thường từ anomaly-processor (D1–D4, D6–D8 + ensemble) và bảng đánh giá detector.
import { useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { useMemo, useState } from "react";
import { EChart } from "../components/EChart";
import { Empty, ErrorBox, Kpi, Panel, Segmented, Skeleton } from "../components/ui";
import {
  ANOMALY_METRICS, DOWN, TYPE_HINT, TYPE_LABEL, UP, detectorChips, dirColor, metricLabel, metricUnit,
} from "../lib/anomaly";
import { api } from "../lib/api";
import { axisBase, fmtFull, INK, legendBase, timeAxisLabel, tooltipBase } from "../lib/chart";
import { useStationIndex, useStations } from "../lib/hooks";
import { fmtNumber, fmtTime, nowMs } from "../lib/metrics";
import { REGION_NAME, REGION_ORDER } from "../lib/regions";
import { navigate, useRoute } from "../lib/router";
import type { AnomalyItem, AnomalyType } from "../lib/types";
import { useStore } from "../store";
import { DetectorEval } from "./DetectorEval";

const RANGES = [{ key: "24", label: "24 giờ" }, { key: "72", label: "3 ngày" }, { key: "168", label: "7 ngày" }];
const TYPES: (AnomalyType | "all")[] = ["all", "spike", "level_shift", "drift", "persistent"];

export function Anomalies() {
  const { parts } = useRoute();
  const tab = parts[1] === "eval" ? "eval" : "events";
  return (
    <div className="space-y-3 p-3">
      <div className="flex items-center gap-1 border-b border-white/[0.06]">
        {([["events", "Sự kiện", "/anomalies"], ["eval", "Độ chính xác", "/anomalies/eval"]] as const).map(([k, label, to]) => (
          <button key={k} onClick={() => navigate(to)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm transition ${tab === k ? "border-sky-400 text-slate-50" : "border-transparent text-slate-400 hover:text-slate-200"}`}>
            {label}
          </button>
        ))}
      </div>
      {tab === "eval" ? <DetectorEval /> : <Explorer />}
    </div>
  );
}

function Explorer() {
  const source = useStore((s) => s.source);
  const live = useStore((s) => s.liveAnomalies);
  const idx = useStationIndex();
  const { data: stations = [] } = useStations();
  const [hours, setHours] = useState("72");
  const [metric, setMetric] = useState<string>("all");
  const [atype, setAtype] = useState<AnomalyType | "all">("all");
  const [region, setRegion] = useState<string>("all");
  const [station, setStation] = useState<string | null>(null);

  const list = useQuery({ queryKey: ["anomalies", source, hours], queryFn: () => api.anomalies(source, Number(hours), { limit: 3000 }),
    refetchInterval: 30_000 });

  // gộp sự kiện realtime (WebSocket) chưa có trong lần tải gần nhất
  const all = useMemo(() => {
    const items = list.data?.items ?? [];
    const seen = new Set(items.map((a) => a.anomaly_id));
    const since = nowMs() - Number(hours) * 3600_000;
    return [...live.filter((a) => !seen.has(a.anomaly_id) && new Date(a.event_time).getTime() >= since), ...items];
  }, [list.data, live, hours]);

  const filtered = useMemo(() => all.filter((a) => (metric === "all" || a.metric === metric)
    && (atype === "all" || a.anomaly_type === atype)
    && (region === "all" || idx[a.station_id]?.region_code === region)), [all, metric, atype, region, idx]);
  const rows = station ? filtered.filter((a) => a.station_id === station) : filtered;

  const kpi = useMemo(() => {
    const by = (t: AnomalyType) => filtered.filter((a) => a.anomaly_type === t).length;
    const strongest = filtered.reduce<AnomalyItem | null>((m, a) => (!m || (a.score ?? 0) > (m.score ?? 0) ? a : m), null);
    return { n: filtered.length, st: new Set(filtered.map((a) => a.station_id)).size, spike: by("spike"), shift: by("level_shift"),
      drift: by("drift"), pers: by("persistent"), up: filtered.filter((a) => a.deviation >= 0).length, strongest };
  }, [filtered]);

  return (
    <div className="space-y-3">
      <Panel bodyClass="flex flex-wrap items-center gap-3 pt-3.5">
        <Segmented label="Khoảng thời gian" value={hours} onChange={setHours} options={RANGES} />
        <select value={metric} onChange={(e) => setMetric(e.target.value)} aria-label="Biến"
          className="rounded-lg border border-white/10 bg-ink-900 px-2.5 py-1.5 text-sm text-slate-100">
          <option value="all">Mọi biến</option>
          {ANOMALY_METRICS.map((m) => <option key={m} value={m}>{metricLabel(m)}</option>)}
        </select>
        <Segmented label="Loại" value={atype} onChange={setAtype}
          options={TYPES.map((t) => ({ key: t, label: t === "all" ? "Mọi loại" : TYPE_LABEL[t], hint: t === "all" ? undefined : TYPE_HINT[t] }))} />
        <select value={region} onChange={(e) => setRegion(e.target.value)} aria-label="Vùng"
          className="rounded-lg border border-white/10 bg-ink-900 px-2.5 py-1.5 text-sm text-slate-100">
          <option value="all">Mọi vùng</option>
          {REGION_ORDER.map((r) => <option key={r} value={r}>{REGION_NAME[r]}</option>)}
        </select>
        <p className="ml-auto text-xs text-slate-500">D1 ngưỡng · D2 z-score · D3 percentile · D4 EWMA/CUSUM · D6 Half-Space Trees · D7 Isolation Forest · D8 kéo dài</p>
      </Panel>

      {list.isError ? <Panel><ErrorBox error={list.error} /></Panel> : list.isLoading ? <Skeleton className="h-64" /> : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
            <Kpi label="Sự kiện" value={fmtNumber(kpi.n, 0)} sub={`${kpi.st} điểm có bất thường`} />
            <Kpi label="Cao / thấp hơn bình thường" value={<><span style={{ color: UP }}>{kpi.up}</span><span className="text-slate-500"> / </span><span style={{ color: DOWN }}>{kpi.n - kpi.up}</span></>}
              sub="theo chiều độ lệch so với khí hậu nền" />
            <Kpi label="Đột biến · dịch mức · trôi" value={`${kpi.spike} · ${kpi.shift} · ${kpi.drift}`} sub="trôi: D4 báo khi |z| còn dưới 3" />
            <Kpi label="Kéo dài (D8)" value={fmtNumber(kpi.pers, 0)} sub="|z| > 2 cùng chiều ≥ 6 giờ" />
            <Kpi label="Mạnh nhất" value={kpi.strongest ? `z ${fmtNumber(kpi.strongest.deviation, 1)}` : "–"}
              sub={kpi.strongest ? `${idx[kpi.strongest.station_id]?.name ?? kpi.strongest.station_id} · ${metricLabel(kpi.strongest.metric)}` : "–"} />
          </div>

          {!filtered.length ? (
            <Panel><Empty title="Chưa có sự kiện bất thường trong khoảng này"
              hint={<>anomaly-processor chỉ báo khi lệch mạnh so với khí hậu nền. Để thử: <code className="rounded bg-white/10 px-1">python scripts/inject_anomalies.py</code></>} /></Panel>
          ) : (
            <>
              <div className="grid grid-cols-1 gap-3 xl:grid-cols-[1fr_380px]">
                <Panel className="h-[420px]" title="Bản đồ nhiệt điểm × giờ"
                  subtitle="Ô màu: |độ lệch| lớn nhất trong giờ (z) · điểm xếp Bắc → Nam · bấm ô để lọc bảng theo điểm">
                  <Heatmap items={filtered} hours={Number(hours)} stations={stations} onPick={setStation} />
                </Panel>
                <Panel className="h-[420px]" title="Theo biến và loại" subtitle="Số sự kiện">
                  <ByMetric items={filtered} />
                </Panel>
              </div>
              <Panel title={`Danh sách sự kiện${station ? ` · ${idx[station]?.name ?? station}` : ""}`}
                subtitle={`${rows.length} sự kiện, mới nhất trước · bấm dòng để mở điểm`}
                actions={station ? <button onClick={() => setStation(null)} className="rounded-md px-2 py-1 text-xs text-sky-300 hover:bg-white/[0.06]">Bỏ lọc điểm</button> : undefined}
                bodyClass="max-h-[520px] overflow-auto">
                <EventTable rows={rows.slice(0, 500)} idx={idx} />
              </Panel>
            </>
          )}
        </>
      )}
    </div>
  );
}

function Heatmap({ items, hours, stations, onPick }: { items: AnomalyItem[]; hours: number; stations: { station_id: string; name: string; lat: number }[];
  onPick: (id: string) => void }) {
  const option = useMemo<EChartsOption>(() => {
    const H = 3600_000;
    const end = Math.ceil(nowMs() / H) * H;
    const start = end - hours * H;
    const ids = [...new Set(items.map((a) => a.station_id))];
    const order = stations.filter((s) => ids.includes(s.station_id)).sort((a, b) => b.lat - a.lat);
    const cells = new Map<string, { n: number; dev: number; sign: number }>();
    for (const a of items) {
      const t = Math.floor(new Date(a.event_time).getTime() / H) * H;
      const k = `${a.station_id}|${t}`;
      const c = cells.get(k) ?? { n: 0, dev: 0, sign: 1 };
      c.n++;
      if (Math.abs(a.deviation) > Math.abs(c.dev)) { c.dev = a.deviation; c.sign = a.deviation >= 0 ? 1 : -1; }
      cells.set(k, c);
    }
    const data: [number, number, number, number][] = [];
    order.forEach((s, y) => {
      for (const [k, c] of cells) {
        const [sid, t] = k.split("|");
        if (sid === s.station_id && Number(t) >= start) data.push([Number(t), y, c.dev, c.n]);
      }
    });
    return {
      grid: { left: 110, right: 18, top: 10, bottom: 56 },
      tooltip: { ...tooltipBase, formatter: (p: unknown) => {
        const v = (p as { value: [number, number, number, number] }).value;
        return `<b>${order[v[1]]?.name}</b><br/>${fmtFull(v[0])}<br/>${v[3]} sự kiện · độ lệch lớn nhất z = ${fmtNumber(v[2], 1)}`;
      } },
      xAxis: { type: "time", min: start, max: end, ...axisBase, splitLine: { show: false },
        axisLabel: { ...axisBase.axisLabel, formatter: timeAxisLabel, hideOverlap: true } },
      yAxis: { type: "category", data: order.map((s) => s.name), inverse: true, ...axisBase, axisLine: { show: false },
        axisLabel: { ...axisBase.axisLabel, fontSize: 10.5, interval: 0 } },
      visualMap: { type: "continuous", min: -6, max: 6, dimension: 2, orient: "horizontal", left: "center", bottom: 4, itemHeight: 160, itemWidth: 10,
        text: ["cao hơn", "thấp hơn"], textStyle: { color: INK.secondary, fontSize: 10.5 }, calculable: false,
        inRange: { color: ["#104281", "#3987e5", "#9ec5f4", "#e7e5e4", "#f4a7a6", "#e34948", "#8f1d2c"] } },
      series: [{ type: "scatter", symbol: "rect", symbolSize: (_v: unknown, p: { value: unknown }) => {
        const n = ((p.value as number[])[3]) ?? 1;
        return [Math.max(6, Math.min(14, 1200 / hours)), Math.max(8, Math.min(16, 300 / Math.max(order.length, 1)))].map((x) => x * (n > 1 ? 1 : 0.92));
      }, data, itemStyle: { borderColor: "#0f1623", borderWidth: 1 } }],
    };
  }, [items, hours, stations]);
  return <EChart option={option} onClick={(p) => { const v = p.value as number[]; const ids = [...new Set(items.map((a) => a.station_id))];
    const order = stations.filter((s) => ids.includes(s.station_id)).sort((a, b) => b.lat - a.lat); const s = order[v?.[1]]; if (s) onPick(s.station_id); }} />;
}

function ByMetric({ items }: { items: AnomalyItem[] }) {
  const option = useMemo<EChartsOption>(() => {
    const metrics = ANOMALY_METRICS.filter((m) => items.some((a) => a.metric === m));
    const types: AnomalyType[] = ["spike", "level_shift", "drift", "persistent"];
    const colors: Record<string, string> = { spike: "#cfe3fa", level_shift: "#7fb2ef", drift: "#3987e5", persistent: "#104281" };
    return {
      grid: { left: 92, right: 16, top: 30, bottom: 20 },
      legend: { ...legendBase, top: 0, left: 0 },
      tooltip: { ...tooltipBase, trigger: "axis", axisPointer: { type: "shadow" } },
      xAxis: { type: "value", ...axisBase, minInterval: 1 },
      yAxis: { type: "category", data: metrics.map(metricLabel), inverse: true, ...axisBase, axisLine: { show: false } },
      series: types.map((t) => ({
        name: TYPE_LABEL[t], type: "bar" as const, stack: "n", barMaxWidth: 18,
        itemStyle: { color: colors[t], borderColor: "#0f1623", borderWidth: 1 },
        data: metrics.map((m) => items.filter((a) => a.metric === m && a.anomaly_type === t).length),
      })),
    };
  }, [items]);
  return <EChart option={option} />;
}

function EventTable({ rows, idx }: { rows: AnomalyItem[]; idx: Record<string, { name: string; province: string }> }) {
  const openExplain = useStore((s) => s.openExplain);
  return (
    <table className="w-full text-[13px] tabular-nums">
      <thead className="sticky top-0 bg-panel text-left text-[11px] uppercase tracking-wide text-slate-500">
        <tr><th className="py-1.5 font-medium">Thời điểm</th><th className="font-medium">Điểm</th><th className="font-medium">Biến</th>
          <th className="text-right font-medium">Giá trị</th><th className="text-right font-medium">Kỳ vọng</th><th className="text-right font-medium">Độ lệch</th>
          <th className="pl-4 font-medium">Loại</th><th className="font-medium">Detector</th><th /></tr>
      </thead>
      <tbody>
        {rows.map((a) => {
          const unit = metricUnit(a.metric);
          return (
            <tr key={a.anomaly_id} onClick={() => navigate(`/station/${a.station_id}`)} className="cursor-pointer border-t border-white/[0.06] hover:bg-white/[0.03]">
              <td className="py-1.5 text-slate-400">{fmtTime(a.event_time)}</td>
              <td className="text-slate-100">{idx[a.station_id]?.name ?? a.station_id}<span className="text-slate-500"> · {idx[a.station_id]?.province}</span></td>
              <td className="text-slate-300">{metricLabel(a.metric)}</td>
              <td className="text-right text-white">{fmtNumber(a.value, 1)} <span className="text-slate-500">{unit}</span></td>
              <td className="text-right text-slate-400">{fmtNumber(a.expected, 1)}</td>
              <td className="text-right font-semibold" style={{ color: dirColor(a) }}>{a.deviation >= 0 ? "+" : ""}{fmtNumber(a.deviation, 1)}</td>
              <td className="pl-4"><span className="rounded bg-white/[0.06] px-1.5 py-0.5 text-[11px] text-slate-300" title={TYPE_HINT[a.anomaly_type]}>{TYPE_LABEL[a.anomaly_type]}</span></td>
              <td><span className="flex gap-1">{detectorChips(a.detectors).map((c) => (
                <span key={c.key} title={c.title} className="rounded border border-white/10 px-1 text-[10.5px] text-slate-400">{c.text}</span>))}</span></td>
              <td className="pr-1 text-right">
                <button onClick={(e) => { e.stopPropagation(); openExplain(a); }} title="AI giải thích vì sao điểm này bất thường"
                  className="whitespace-nowrap rounded-md border border-sky-400/30 px-2 py-0.5 text-[11px] text-sky-300 hover:bg-sky-400/10">Vì sao?</button>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
