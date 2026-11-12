import { useQueries } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { useMemo } from "react";
import { EChart } from "../components/EChart";
import { Icon } from "../components/Icons";
import { MiniMap } from "../components/MiniMap";
import { SafetyRadar, useSafetyExtras } from "../components/SafetyRadar";
import { StationPicker } from "../components/StationPicker";
import { Empty, ErrorBox, Panel, Segmented, Skeleton } from "../components/ui";
import { api } from "../lib/api";
import { axisBase, fmtFull, INK, legendBase, num, timeAxisLabel, tipRow, tooltipBase, breakGaps } from "../lib/chart";
import { useStationIndex } from "../lib/hooks";
import { fmtNumber } from "../lib/metrics";
import { CAT_DARK } from "../lib/regions";
import { FACTORS, safety, safetyLabel } from "../lib/safety";
import { navigate, useRoute } from "../lib/router";
import type { SeriesPoint } from "../lib/types";
import { useStore } from "../store";

const VARS = [
  { key: "temperature_2m", label: "Nhiệt độ", unit: "°C", d: 1 },
  { key: "relative_humidity_2m", label: "Độ ẩm", unit: "%", d: 0 },
  { key: "precipitation", label: "Mưa", unit: "mm", d: 1 },
  { key: "wind_gusts_10m", label: "Gió giật", unit: "km/h", d: 0 },
  { key: "wind_speed_10m", label: "Tốc độ gió", unit: "km/h", d: 0 },
  { key: "surface_pressure", label: "Áp suất", unit: "hPa", d: 0 },
  { key: "pm2_5", label: "PM2.5", unit: "µg/m³", d: 0 },
  { key: "aqi", label: "AQI", unit: "", d: 0 },
] as const;
type VarKey = (typeof VARS)[number]["key"];
const RANGES = [{ key: "24", label: "24 giờ" }, { key: "72", label: "3 ngày" }, { key: "168", label: "7 ngày" }, { key: "720", label: "30 ngày" }];
const DEFAULT = ["VN-HN-001", "VN-DN-001", "VN-HCM-001", ""];
const hourVN = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Ho_Chi_Minh", hour: "2-digit", hourCycle: "h23" });

export function Compare() {
  const { query } = useRoute();
  // 4 ô cố định: màu đi theo ô (theo điểm), bỏ một điểm không làm đổi màu điểm khác
  const slots = useMemo(() => {
    const raw = query.get("ids");
    const xs = raw !== null ? raw.split(",") : DEFAULT;
    return [0, 1, 2, 3].map((i) => xs[i] ?? "");
  }, [query]);
  const v = (query.get("var") as VarKey) || "temperature_2m";
  const range = query.get("h") || "72";
  const set = (next: { ids?: string[]; v?: string; h?: string }) => {
    const p = new URLSearchParams({ ids: (next.ids ?? slots).join(","), var: next.v ?? v, h: next.h ?? range });
    navigate(`/compare?${p.toString()}`);
  };
  const source = useStore((s) => s.source);
  const idx = useStationIndex();
  const meta = VARS.find((x) => x.key === v) ?? VARS[0];
  const active = slots.map((id, i) => ({ id, i, color: CAT_DARK[i] })).filter((s) => s.id && idx[s.id]);

  const qs = useQueries({
    queries: active.map((s) => ({
      queryKey: ["ts", s.id, v, source, Number(range)],
      queryFn: () => api.timeseries(s.id, v, source, Number(range), "hour"),
    })),
  });
  const latest = useStore((s) => s.latest);
  const extras = useSafetyExtras(active.map((s) => s.id), source);
  const safe = active.map((s) => ({ ...s, name: idx[s.id].name, result: safety({ m: latest[s.id]?.metrics, ...extras[s.id] }) }));
  const loading = qs.some((q) => q.isLoading);
  const err = qs.find((q) => q.isError)?.error;
  const key = qs.map((q) => q.dataUpdatedAt).join(",");
  const series = active.map((s, k) => ({ ...s, name: idx[s.id].name, pts: qs[k]?.data?.points ?? [] }));

  const stats = series.map((s) => {
    const vs = s.pts.map((p) => p.v).filter((x): x is number => x !== null);
    const devs = s.pts.filter((p) => p.v !== null && p.mean !== null).map((p) => p.v! - p.mean!);
    return {
      ...s,
      last: [...s.pts].reverse().find((p) => p.v !== null)?.v ?? null,
      mean: vs.length ? vs.reduce((a, b) => a + b, 0) / vs.length : null,
      min: vs.length ? Math.min(...vs) : null,
      max: vs.length ? Math.max(...vs) : null,
      sum: vs.length ? vs.reduce((a, b) => a + b, 0) : null,
      dev: devs.length ? devs.reduce((a, b) => a + b, 0) / devs.length : null,
      n: vs.length,
    };
  });

  const lineOpt = useMemo<EChartsOption>(() => ({
    grid: { left: 48, right: v === "precipitation" ? 16 : 118, top: 34, bottom: 26 },
    legend: { ...legendBase, top: 0, left: 0 },
    tooltip: { ...tooltipBase, trigger: "axis", formatter: (ps: unknown) => {
      const arr = ps as { axisValue: number; seriesName: string; color: string; value: [number, number | null] }[];
      if (!arr.length) return "";
      return `<div style="margin-bottom:4px;color:${INK.secondary}">${fmtFull(arr[0].axisValue)}</div>` +
        arr.map((a) => tipRow(a.color, a.seriesName, `${num(a.value[1], meta.d)} ${meta.unit}`)).join("");
    } },
    xAxis: { type: "time", ...axisBase, splitLine: { show: false }, axisLabel: { ...axisBase.axisLabel, formatter: timeAxisLabel, hideOverlap: true } },
    yAxis: { type: "value", ...axisBase, scale: v !== "precipitation" },
    series: series.map((s) => v === "precipitation"
      ? { name: s.name, type: "bar" as const, barMaxWidth: 6, data: s.pts.map((p) => [new Date(p.t).getTime(), p.v]), itemStyle: { color: s.color } }
      : { name: s.name, type: "line" as const, symbol: "none", data: breakGaps(s.pts.map((p) => [new Date(p.t).getTime(), p.v])),
          lineStyle: { width: 2, color: s.color }, itemStyle: { color: s.color },
          endLabel: { show: series.length <= 4, color: INK.primary, fontSize: 11, formatter: () => s.name, width: 100, overflow: "truncate" } }),
  }), [key, v, source, slots.join()]); // eslint-disable-line react-hooks/exhaustive-deps

  const diurnalOpt = useMemo<EChartsOption>(() => {
    const prof = (pts: SeriesPoint[]) => {
      const sum = Array(24).fill(0), n = Array(24).fill(0);
      for (const p of pts) if (p.v !== null) { const h = Number(hourVN.format(new Date(p.t))); sum[h] += p.v; n[h]++; }
      return sum.map((s, h) => (n[h] ? s / n[h] : null));
    };
    return {
      grid: { left: 48, right: 16, top: 34, bottom: 26 },
      legend: { ...legendBase, top: 0, left: 0 },
      tooltip: { ...tooltipBase, trigger: "axis", formatter: (ps: unknown) => {
        const arr = ps as { axisValue: string; seriesName: string; color: string; value: number | null }[];
        return `<div style="margin-bottom:4px;color:${INK.secondary}">${arr[0]?.axisValue}:00 (giờ VN)</div>` +
          arr.map((a) => tipRow(a.color, a.seriesName, `${num(a.value, meta.d)} ${meta.unit}`)).join("");
      } },
      xAxis: { type: "category", data: Array.from({ length: 24 }, (_, h) => String(h)), ...axisBase, boundaryGap: false,
        axisLabel: { ...axisBase.axisLabel, formatter: (x: string) => `${x}h`, interval: 2 } },
      yAxis: { type: "value", ...axisBase, scale: v !== "precipitation" },
      series: series.map((s) => ({ name: s.name, type: "line" as const, smooth: 0.3, symbol: "circle", symbolSize: 5, data: prof(s.pts),
        lineStyle: { width: 2, color: s.color }, itemStyle: { color: s.color, borderColor: "#0f1623", borderWidth: 1.5 } })),
    };
  }, [key, v, source, slots.join()]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="space-y-3 p-3">
      <Panel bodyClass="flex flex-wrap items-center gap-3 pt-3.5">
        {slots.map((id, i) => (
          <div key={i} className="flex items-center gap-1.5">
            <span className="h-3 w-3 rounded-full" style={{ background: CAT_DARK[i] }} />
            <StationPicker value={id || null} placeholder={id ? undefined : "+ Thêm điểm"} className="w-48"
              exclude={slots.filter((x, j) => x && j !== i)} onChange={(nid) => set({ ids: slots.map((x, j) => (j === i ? nid : x)) })} />
            {id && (
              <button className="rounded p-1 text-slate-500 hover:bg-white/10 hover:text-white" aria-label="Bỏ điểm"
                onClick={() => set({ ids: slots.map((x, j) => (j === i ? "" : x)) })}><Icon name="close" size={14} /></button>
            )}
          </div>
        ))}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <select value={v} onChange={(e) => set({ v: e.target.value })} aria-label="Biến"
            className="rounded-lg border border-white/10 bg-ink-900 px-2.5 py-1.5 text-sm text-slate-100">
            {VARS.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
          </select>
          <Segmented label="Khoảng thời gian" value={range} onChange={(h) => set({ h })} options={RANGES} />
        </div>
      </Panel>

      {!active.length ? <Panel><Empty title="Chọn ít nhất một điểm để so sánh" /></Panel> : err ? <Panel><ErrorBox error={err} /></Panel> : (
        <>
          <div className="grid grid-cols-1 gap-3 xl:grid-cols-[1fr_340px]">
            <Panel className="h-[360px]" title={`${meta.label} · ${RANGES.find((r) => r.key === range)?.label}`} subtitle={`${meta.unit || "Chỉ số"} · theo giờ, giờ Việt Nam`}>
              {loading ? <Skeleton className="h-full" /> : stats.some((s) => s.n) ? <EChart option={lineOpt} /> : <Empty title="Chưa có số liệu trong khoảng này" />}
            </Panel>
            <Panel className="h-[360px]" title="Vị trí">
              <div className="grid h-full place-items-center">
                <MiniMap width={290} highlight={active.map((s) => idx[s.id].province)}
                  points={active.map((s) => ({ lon: idx[s.id].lon, lat: idx[s.id].lat, color: s.color, label: idx[s.id].name }))} />
              </div>
            </Panel>
          </div>
          {/* mỗi điểm một đa giác riêng (small multiples) — cùng thang 0–10 nên so diện tích trực tiếp được */}
          <div className={`grid grid-cols-1 gap-3 md:grid-cols-2 ${safe.length >= 4 ? "2xl:grid-cols-4" : safe.length === 3 ? "xl:grid-cols-3" : ""}`}>
            {safe.map((s) => {
              const l = safetyLabel(s.result);
              return (
                <Panel key={s.id} className="h-[400px]"
                  title={<span className="flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full" style={{ background: s.color }} />{s.name}</span>}
                  subtitle={`Mức an toàn thời tiết · ${FACTORS.length} yếu tố theo cấp tiêu chuẩn${s.result.worst && s.result.worst.score !== null && s.result.worst.score < 5 ? ` · xấu nhất: ${s.result.worst.label} (${s.result.worst.category})` : ""}`}
                  actions={<a href={`#/station/${s.id}`} className="rounded-md px-2 py-1 text-[11.5px] text-sky-300 hover:bg-white/[0.06]">Chi tiết</a>}>
                  <div className="flex h-full flex-col">
                    <div className="flex items-baseline gap-2">
                      <b className="text-2xl tabular-nums text-white">{fmtNumber(s.result.mean, 1)}</b><span className="text-sm text-slate-400">/10</span>
                      <span className="rounded px-1.5 py-0.5 text-xs font-semibold" style={{ background: l.color + "26", color: l.color }}>{l.label}</span>
                      <span className="ml-auto text-xs text-slate-400">Diện tích <b className="tabular-nums text-slate-100">{s.result.area === null ? "–" : `${fmtNumber(s.result.area * 100, 0)}%`}</b></span>
                    </div>
                    {(() => {
                      const ex = extras[s.id];
                      const notes = [
                        ...s.result.factors.filter((f) => f.score === null).map((f) => `thiếu ${f.label}`),
                        ...(ex?.tavgHours && ex.tavgHours < 18 ? [`Lạnh tạm tính từ ${ex.tavgHours}/24 giờ`] : []),
                        ...(ex?.pmHours && ex.pmHours < 18 ? [`PM2.5 tạm tính từ ${ex.pmHours}/24 giờ`] : []),
                      ];
                      return notes.length ? <p className="mt-1 text-[11px] text-amber-300/80">{notes.join(" · ")}</p> : null;
                    })()}
                    <div className="min-h-0 flex-1">
                      <SafetyRadar series={[{ name: s.name, color: s.color, result: s.result }]} showValues />
                    </div>
                  </div>
                </Panel>
              );
            })}
          </div>
          <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
            <Panel className="h-[320px]" title="Chu kỳ ngày" subtitle={`${meta.unit || "Chỉ số"} · trung bình theo giờ trong ngày (giờ VN) trên khoảng đã chọn`}>
              {loading ? <Skeleton className="h-full" /> : <EChart option={diurnalOpt} />}
            </Panel>
            <Panel className="h-[320px]" title="Thống kê" subtitle={`Trên khoảng đã chọn · đơn vị ${meta.unit || "chỉ số"}`} bodyClass="overflow-auto">
              <table className="w-full text-sm tabular-nums">
                <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                  <tr><th className="py-1.5 font-medium">Điểm</th><th className="text-right font-medium">Mới nhất</th>
                    <th className="text-right font-medium">TB</th><th className="text-right font-medium">Thấp nhất</th>
                    <th className="text-right font-medium">Cao nhất</th>
                    <th className="text-right font-medium">{v === "precipitation" ? "Tổng" : "Lệch khí hậu"}</th></tr>
                </thead>
                <tbody>
                  {stats.map((s) => (
                    <tr key={s.id} className="border-t border-white/[0.06]">
                      <td className="py-2"><a href={`#/station/${s.id}`} className="flex items-center gap-2 text-slate-100 hover:underline">
                        <span className="h-2.5 w-2.5 rounded-full" style={{ background: s.color }} />{s.name}</a></td>
                      <td className="text-right text-white">{fmtNumber(s.last, meta.d)}</td>
                      <td className="text-right text-slate-300">{fmtNumber(s.mean, meta.d)}</td>
                      <td className="text-right text-slate-300">{fmtNumber(s.min, meta.d)}</td>
                      <td className="text-right text-slate-300">{fmtNumber(s.max, meta.d)}</td>
                      <td className="text-right text-slate-300">{v === "precipitation" ? fmtNumber(s.sum, 1)
                        : s.dev === null ? "–" : `${s.dev >= 0 ? "+" : ""}${fmtNumber(s.dev, meta.d === 0 ? 0 : 1)}`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-3 text-[11px] text-slate-500">Lệch khí hậu = trung bình (giá trị − TB khí hậu cùng tháng, cùng giờ) — dương là ấm/cao hơn bình thường.</p>
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
