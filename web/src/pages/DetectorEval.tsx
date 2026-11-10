// Bảng so sánh detector (tuần 9): kết quả scripts/evaluate_detectors.py (offline) và evaluate_online.py (simulator).
import { useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { useMemo, useState } from "react";
import { EChart } from "../components/EChart";
import { Empty, ErrorBox, Kpi, Panel, Segmented, Skeleton } from "../components/ui";
import { TYPE_LABEL } from "../lib/anomaly";
import { api } from "../lib/api";
import { axisBase, INK, tooltipBase } from "../lib/chart";
import { fmtNumber } from "../lib/metrics";
import type { DetectorEvalResponse, DetectorMetrics, DetectorRow, InjectedType } from "../lib/types";

const TYPES: InjectedType[] = ["spike", "level_shift", "drift", "stuck", "persistent"];
const BLUE = "#3987e5";
const BLUE_DARK = "#104281";
const ACCENT = "#9ec5f4";

const pct = (v: number | null | undefined, d = 0) => (v === null || v === undefined ? "–" : `${fmtNumber(v * 100, d)}`);
const DESC: Record<string, string> = {
  d1: "Vượt ngưỡng tuyệt đối (39 °C, 4 °C, gió giật 62 km/h, PM2.5 150)",
  d2: "|z| > 3 so với khí hậu nền cùng tháng, giờ",
  d3: "Vượt p99 / dưới p01 của khí hậu nền",
  d4: "EWMA nhanh + CUSUM trên z trừ nền chậm 7 ngày",
  d6: "Half-Space Trees học liên tục trên 5 đặc trưng",
  d7: "Isolation Forest huấn luyện trên 1 năm, 9 đặc trưng",
  d8: "|z̄ giờ| > 2 cùng chiều liên tục ≥ 6 giờ",
  rules: "Quyết định tuần 7: D1 ∨ D8 ∨ D2∧D3 ∨ |z| ≥ 4",
  ensemble: "Bỏ phiếu có trọng số, chọn trên năm validation",
};

export function DetectorEval() {
  const q = useQuery({ queryKey: ["detector-eval"], queryFn: api.detectorEval, refetchInterval: 60_000 });
  const [split, setSplit] = useState<"test" | "validation">("test");

  if (q.isError) return <Panel><ErrorBox error={q.error} /></Panel>;
  if (q.isLoading || !q.data) return <Skeleton className="h-64" />;
  const { offline, online, config } = q.data;
  if (!offline) {
    return (
      <Panel>
        <Empty title="Chưa có lượt đánh giá detector"
          hint={<>Chạy trên máy (cần dữ liệu ERA5 đã backfill và <code className="rounded bg-white/10 px-1">pip install scikit-learn</code>):{" "}
            <code className="rounded bg-white/10 px-1">python scripts/evaluate_detectors.py</code></>} />
      </Panel>
    );
  }
  const rows = offline[split];
  const meta = offline.meta;
  const year = split === "test" ? meta.test_year : meta.val_year;
  const ens = rows.find((r) => r.detector === "ensemble");
  const singles = rows.filter((r) => !["rules", "ensemble"].includes(r.detector));
  const bestSingle = singles.reduce<DetectorRow | null>((b, r) => (!b || r.metrics.event_f1 > b.metrics.event_f1 ? r : b), null);
  const rules = rows.find((r) => r.detector === "rules");

  return (
    <div className="space-y-3">
      <Panel bodyClass="flex flex-wrap items-center gap-3 pt-3.5">
        <Segmented label="Tập" value={split} onChange={setSplit}
          options={[{ key: "test", label: `Test ${meta.test_year ?? ""}`, hint: "Báo cáo: ngưỡng đã chốt từ năm validation" },
            { key: "validation", label: `Validation ${meta.val_year ?? ""}`, hint: "Năm dùng để chọn ngưỡng và trọng số" }]} />
        <p className="text-xs text-slate-400">
          {meta.stations?.length ?? "?"} trạm × 5 biến · số liệu ERA5/CAMS thật năm {year} + {split === "test" ? meta.labels_test : "~"} nhãn bơm
          (đột biến, dịch mức, trôi, kẹt, kéo dài) · khí hậu nền tính từ các năm trước {meta.test_year}
        </p>
        <p className="ml-auto text-xs text-slate-500">
          Lượt {offline.run_id} · anomaly-processor đang dùng <b className="text-slate-300">{config?.mode ?? "?"}</b>
        </p>
      </Panel>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        <Kpi label="F1 theo sự kiện · ensemble" value={pct(ens?.metrics.event_f1, 1)} unit="%"
          sub={rules ? `luật tuần 7: ${pct(rules.metrics.event_f1, 1)} %` : undefined} />
        <Kpi label="Phát hiện được (recall)" value={pct(ens?.metrics.event_recall, 1)} unit="%"
          sub={`${ens?.metrics.events_detected ?? "–"} / ${ens?.metrics.events ?? "–"} nhãn`} />
        <Kpi label="Báo động đúng (precision)" value={pct(ens?.metrics.event_precision, 1)} unit="%"
          sub={`${ens?.metrics.alarms ?? "–"} báo động, ${ens?.metrics.false_alarms ?? "–"} giả`} />
        <Kpi label="Báo động giả" value={fmtNumber(ens?.metrics.fp_per_station_day ?? null, 2)} unit="/trạm/ngày"
          sub="kể cả thời tiết cực đoan thật trong số liệu" />
        <Kpi label="Detector đơn lẻ tốt nhất" value={bestSingle ? bestSingle.label.split(" ")[0] : "–"}
          sub={bestSingle ? `${bestSingle.label.split(" ").slice(1).join(" ")} · F1 ${pct(bestSingle.metrics.event_f1, 1)} %` : undefined} />
      </div>

      <Panel title={`Bảng so sánh detector · ${split === "test" ? "test" : "validation"} ${year ?? ""}`}
        subtitle="Theo giờ: mỗi giờ trong cửa sổ nhãn là một điểm dương · Theo sự kiện: nhãn được bắt nếu có cờ trong [bắt đầu, kết thúc + 2 giờ]; cờ liền nhau gộp thành một báo động"
        bodyClass="overflow-x-auto">
        <CompareTable rows={rows} />
      </Panel>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
        <Panel className="h-[360px]" title="F1 theo sự kiện" subtitle="Cao hơn là tốt hơn · thanh đậm: ensemble">
          <F1Bars rows={rows} />
        </Panel>
        <Panel className="h-[360px]" title="Tỉ lệ phát hiện theo loại nhãn" subtitle="% nhãn được bắt · ô đậm hơn là bắt nhiều hơn">
          <TypeHeatmap rows={rows} />
        </Panel>
      </div>

      <OnlinePanel online={online} />
    </div>
  );
}

function CompareTable({ rows }: { rows: DetectorRow[] }) {
  const best = useMemo(() => {
    const max = (f: (m: DetectorMetrics) => number | null | undefined) => Math.max(...rows.map((r) => f(r.metrics) ?? -Infinity));
    const min = (f: (m: DetectorMetrics) => number | null | undefined) => Math.min(...rows.map((r) => f(r.metrics) ?? Infinity));
    return { f1: max((m) => m.f1), ef1: max((m) => m.event_f1), er: max((m) => m.event_recall), ep: max((m) => m.event_precision),
      fp: min((m) => m.fp_per_station_day) };
  }, [rows]);
  const th = "px-2.5 py-2 text-right font-medium";
  const td = "px-2.5 py-2 text-right tabular-nums";
  const b = (on: boolean) => (on ? "font-semibold text-slate-50" : "text-slate-300");
  return (
    <table className="w-full min-w-[920px] text-sm">
      <thead className="text-xs text-slate-400">
        <tr className="border-b border-white/5">
          <th className="px-2.5 py-1 text-left font-medium" rowSpan={2}>Detector</th>
          <th className="px-2.5 pt-2 text-center font-medium text-slate-500" colSpan={3}>Theo giờ (%)</th>
          <th className="px-2.5 pt-2 text-center font-medium text-slate-500" colSpan={3}>Theo sự kiện (%)</th>
          <th className={th} rowSpan={2}>Trễ (giờ)</th>
          <th className={th} rowSpan={2}>FP / trạm / ngày</th>
          <th className={th} rowSpan={2}>Thông lượng<br />(lượt/s)</th>
        </tr>
        <tr className="border-b border-white/10">
          {["P", "R", "F1", "P", "R", "F1"].map((h, i) => <th key={i} className={th}>{h}</th>)}
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => {
          const m = r.metrics;
          const hi = r.detector === "ensemble";
          return (
            <tr key={r.detector} className={`border-b border-white/5 ${hi ? "bg-sky-400/[0.07]" : ""}`}>
              <td className="px-2.5 py-2">
                <div className={hi ? "font-medium text-sky-200" : "text-slate-200"}>{r.label}</div>
                <div className="text-[11px] text-slate-500">{DESC[r.detector] ?? ""}</div>
              </td>
              <td className={`${td} text-slate-300`}>{pct(m.precision, 1)}</td>
              <td className={`${td} text-slate-300`}>{pct(m.recall, 1)}</td>
              <td className={`${td} ${b(m.f1 === best.f1)}`}>{pct(m.f1, 1)}</td>
              <td className={`${td} ${b(m.event_precision === best.ep)}`}>{pct(m.event_precision, 1)}</td>
              <td className={`${td} ${b(m.event_recall === best.er)}`}>{pct(m.event_recall, 1)}</td>
              <td className={`${td} ${b(m.event_f1 === best.ef1)}`}>{pct(m.event_f1, 1)}</td>
              <td className={`${td} text-slate-300`}>{m.delay_h === null || m.delay_h === undefined ? "–" : fmtNumber(m.delay_h, 1)}</td>
              <td className={`${td} ${b(m.fp_per_station_day === best.fp)}`}>{fmtNumber(m.fp_per_station_day ?? null, 2)}</td>
              <td className={`${td} text-slate-400`}>{m.throughput ? fmtNumber(m.throughput, 0) : "–"}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function F1Bars({ rows }: { rows: DetectorRow[] }) {
  const option = useMemo<EChartsOption>(() => {
    const sorted = [...rows].sort((a, b) => b.metrics.event_f1 - a.metrics.event_f1);
    return {
      grid: { left: 150, right: 48, top: 8, bottom: 24 },
      tooltip: { ...tooltipBase, trigger: "axis", axisPointer: { type: "shadow" }, formatter: (p: unknown) => {
        const r = sorted[(p as { dataIndex: number }[])[0].dataIndex];
        const m = r.metrics;
        return `<b>${r.label}</b><br/>F1 ${pct(m.event_f1, 1)} % · P ${pct(m.event_precision, 1)} % · R ${pct(m.event_recall, 1)} %`;
      } },
      xAxis: { type: "value", max: 100, ...axisBase, axisLabel: { ...axisBase.axisLabel, formatter: "{value} %" } },
      yAxis: { type: "category", inverse: true, data: sorted.map((r) => r.label.replace(/ \(.*\)$/, "")), ...axisBase, axisLine: { show: false },
        axisLabel: { ...axisBase.axisLabel, fontSize: 11, width: 140, overflow: "truncate" } },
      series: [{
        type: "bar", barMaxWidth: 16,
        data: sorted.map((r) => ({ value: +(r.metrics.event_f1 * 100).toFixed(1),
          itemStyle: { color: r.detector === "ensemble" ? BLUE_DARK : r.detector === "rules" ? ACCENT : BLUE, borderRadius: [0, 4, 4, 0] } })),
        label: { show: true, position: "right", color: INK.secondary, fontSize: 11,
          formatter: (p: unknown) => fmtNumber((p as { value: number }).value, 1) },
      }],
    };
  }, [rows]);
  return <EChart option={option} ariaLabel="F1 theo sự kiện của từng detector" />;
}

function TypeHeatmap({ rows }: { rows: DetectorRow[] }) {
  const option = useMemo<EChartsOption>(() => {
    const data: { value: [number, number, number | null]; label: { color: string } }[] = [];
    rows.forEach((r, y) => TYPES.forEach((t, x) => {
      const v = r.metrics.recall_by_type[t];
      const n = v === null || v === undefined ? null : Math.round(v * 100);
      // chữ tối trên ô sáng, chữ sáng trên ô tối (đủ tương phản ở mọi mức)
      data.push({ value: [x, y, n], label: { color: n !== null && n >= 70 ? "#0b1220" : INK.primary } });
    }));
    return {
      grid: { left: 150, right: 12, top: 8, bottom: 56 },
      tooltip: { ...tooltipBase, formatter: (p: unknown) => {
        const v = (p as { value: [number, number, number | null] }).value;
        return `<b>${rows[v[1]].label}</b><br/>${TYPE_LABEL[TYPES[v[0]]]}: bắt ${v[2] ?? "–"} % số nhãn`;
      } },
      xAxis: { type: "category", data: TYPES.map((t) => TYPE_LABEL[t]), ...axisBase, splitArea: { show: false } },
      yAxis: { type: "category", inverse: true, data: rows.map((r) => r.label.replace(/ \(.*\)$/, "")), ...axisBase, axisLine: { show: false },
        axisLabel: { ...axisBase.axisLabel, fontSize: 11, width: 140, overflow: "truncate" } },
      visualMap: { min: 0, max: 100, calculable: false, orient: "horizontal", left: "center", bottom: 4, itemHeight: 160, itemWidth: 10,
        text: ["100 %", "0 %"], textStyle: { color: INK.secondary, fontSize: 10.5 },
        inRange: { color: ["#16202f", "#1c5cab", "#3987e5", "#9ec5f4"] } },
      series: [{ type: "heatmap", data, label: { show: true, fontSize: 10.5, formatter: (p: unknown) => {
        const v = (p as { value: [number, number, number | null] }).value[2];
        return v === null ? "–" : String(v);
      } }, itemStyle: { borderColor: "#0f1623", borderWidth: 2 } }],
    };
  }, [rows]);
  return <EChart option={option} ariaLabel="Tỉ lệ phát hiện theo loại nhãn" />;
}

function OnlinePanel({ online }: { online: DetectorEvalResponse["online"] }) {
  if (!online) {
    return (
      <Panel title="Kiểm chứng end-to-end trên simulator">
        <Empty title="Chưa có lượt đánh giá online"
          hint={<>Bật simulator bơm nhãn (<code className="rounded bg-white/10 px-1">SIM_INJECT_PER_HOUR=6</code> trong .env, rồi{" "}
            <code className="rounded bg-white/10 px-1">docker compose --profile sim up -d simulator</code>), đợi 2–3 giờ, chạy{" "}
            <code className="rounded bg-white/10 px-1">python scripts/evaluate_online.py</code></>} />
      </Panel>
    );
  }
  const m = online.metrics;
  return (
    <Panel title="Kiểm chứng end-to-end trên simulator"
      subtitle={`Simulator → QC → anomaly-processor → DB · ${fmtNumber(online.meta.hours ?? null, 1)} giờ, ${online.meta.stations ?? "?"} trạm · ${m.events} nhãn · lượt ${online.run_id}`}>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Kpi label="Bất thường bắt được" value={pct(m.event_recall, 0)} unit="%" sub={`cộng QC: ${pct(m.recall_with_qc, 0)} %`} />
        <Kpi label="Sự kiện trùng nhãn" value={pct(m.event_precision, 0)} unit="%" sub={`${m.alarms} sự kiện, ${m.false_alarms} ngoài nhãn`} />
        <Kpi label="Trễ trung vị" value={fmtNumber(m.delay_min ?? null, 1)} unit="phút" sub="từ lúc bắt đầu nhãn" />
        <Kpi label="Ngoài nhãn" value={fmtNumber(m.fp_per_station_day ?? null, 2)} unit="/trạm/ngày" sub="gồm dao động lớn tự nhiên của simulator" />
      </div>
      <table className="mt-3 w-full text-sm">
        <thead className="text-xs text-slate-400">
          <tr className="border-b border-white/10">
            <th className="px-2 py-1.5 text-left font-medium">Loại nhãn</th>
            <th className="px-2 py-1.5 text-right font-medium">anomaly-processor</th>
            <th className="px-2 py-1.5 text-right font-medium">QC (tầng 1)</th>
          </tr>
        </thead>
        <tbody>
          {TYPES.map((t) => (
            <tr key={t} className="border-b border-white/5">
              <td className="px-2 py-1.5 text-slate-200">{TYPE_LABEL[t]}</td>
              <td className="px-2 py-1.5 text-right tabular-nums text-slate-300">{pct(m.recall_by_type[t])} %</td>
              <td className="px-2 py-1.5 text-right tabular-nums text-slate-300">{pct(m.recall_qc_by_type?.[t])} %</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-xs text-slate-500">Đột biến lớn và kẹt giá trị thường bị QC gắn cờ trước (lỗi cảm biến) nên anomaly-processor bỏ qua — đúng thiết kế ba tầng.</p>
    </Panel>
  );
}

