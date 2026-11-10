// Đánh giá phương pháp phát hiện bất thường (tuần 9), trình bày cho người không chuyên:
// một câu tóm tắt, 3 con số dễ hiểu, một biểu đồ xếp hạng; bảng đầy đủ và thuật ngữ gập trong "Số liệu chi tiết".
import { useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { type ReactNode, useMemo, useState } from "react";
import { EChart } from "../components/EChart";
import { Empty, ErrorBox, Kpi, Panel, Segmented, Skeleton } from "../components/ui";
import { api } from "../lib/api";
import { axisBase, INK, tooltipBase } from "../lib/chart";
import { fmtNumber } from "../lib/metrics";
import type { DetectorEvalResponse, DetectorMetrics, DetectorRow, InjectedType } from "../lib/types";

const TYPES: InjectedType[] = ["spike", "level_shift", "drift", "stuck", "persistent"];
const BLUE = "#3987e5";
const BLUE_DARK = "#104281";
const GREY = "#64748b";

/** Tên dễ hiểu + một câu giải thích cho từng phương pháp. */
const METHOD: Record<string, { name: string; code: string; what: string }> = {
  d1: { name: "Ngưỡng cố định", code: "D1", what: "Báo khi vượt mốc tuyệt đối: 39 °C, 4 °C, gió giật cấp 8, PM2.5 150 µg/m³." },
  d2: { name: "So với mức bình thường", code: "D2", what: "Lệch xa mức thường thấy ở nơi đó, cùng tháng, cùng giờ (hơn 3 lần độ dao động quen thuộc)." },
  d3: { name: "Vượt mức hiếm gặp", code: "D3", what: "Cao hơn mức mà chỉ 1 % số giờ trong 30 năm từng đạt tới (hoặc thấp hơn mức thấp tương ứng)." },
  d4: { name: "Theo dõi xu hướng", code: "D4", what: "Nhận ra số liệu đang trôi dần hoặc đổi sang mức mới rồi giữ nguyên (EWMA/CUSUM)." },
  d6: { name: "Học máy tự cập nhật", code: "D6", what: "Mô hình học liên tục từ dòng dữ liệu, xét nhiều đặc điểm cùng lúc (Half-Space Trees)." },
  d7: { name: "Học máy huấn luyện trước", code: "D7", what: "Mô hình học trên 1 năm số liệu thật, nhận ra tổ hợp giá trị lạ (Isolation Forest)." },
  d8: { name: "Lệch kéo dài", code: "D8", what: "Lệch vừa phải nhưng cùng chiều liên tục từ 6 giờ trở lên, như một đợt nóng." },
  rules: { name: "Cách cũ (tuần 7)", code: "Cũ", what: "Báo khi một trong 4 quy tắc cố định đúng: D1, D8, D2 cùng D3, hoặc lệch rất mạnh." },
  ensemble: { name: "Cách mới: bỏ phiếu", code: "Mới", what: "Các phương pháp cùng “bỏ phiếu”; chỉ báo khi đủ phiếu. Đang dùng trên hệ thống." },
};
const TYPE_INFO: Record<InjectedType, { name: string; what: string }> = {
  spike: { name: "Đột biến", what: "nhảy vọt trong 1 giờ rồi trở lại" },
  level_shift: { name: "Đổi mức", what: "đột ngột cao/thấp hơn và giữ 12–48 giờ" },
  drift: { name: "Trôi dần", what: "tăng hoặc giảm từ từ trong 1–3 ngày" },
  stuck: { name: "Kẹt số", what: "giá trị đứng yên nhiều giờ (lỗi cảm biến)" },
  persistent: { name: "Kéo dài", what: "lệch vừa phải trong 2–5 ngày, như đợt nóng" },
};

const pct = (v: number | null | undefined, d = 0) => (v === null || v === undefined ? "–" : fmtNumber(v * 100, d));
/** 0,08 lần/trạm/ngày -> "1 lần / 13 ngày". */
function everyDays(perDay: number | null | undefined): string {
  if (!perDay) return "–";
  const d = 1 / perDay;
  return d >= 1 ? `1 lần / ${fmtNumber(d, 0)} ngày` : `${fmtNumber(perDay, 1)} lần / ngày`;
}
/** Phân số quen thuộc gần nhất: 0,755 -> [3, 4]; 0,779 -> [8, 10]. */
function fraction(v: number): [number, number] {
  const cands: [number, number][] = [[1, 2], [2, 3], [3, 4], [4, 5], [9, 10], [7, 10], [8, 10], [6, 10], [3, 10], [1, 4], [1, 3]];
  return cands.reduce((best, c) => (Math.abs(c[0] / c[1] - v) < Math.abs(best[0] / best[1] - v) ? c : best));
}

export function DetectorEval() {
  const q = useQuery({ queryKey: ["detector-eval"], queryFn: api.detectorEval, refetchInterval: 60_000 });
  if (q.isError) return <Panel><ErrorBox error={q.error} /></Panel>;
  if (q.isLoading || !q.data) return <Skeleton className="h-64" />;
  const { offline, online, config } = q.data;
  if (!offline) {
    return (
      <Panel>
        <Empty title="Chưa có kết quả đánh giá"
          hint={<>Chạy trên máy: <code className="rounded bg-white/10 px-1">python scripts/evaluate_detectors.py</code></>} />
      </Panel>
    );
  }
  const rows = offline.test;
  const by = Object.fromEntries(rows.map((r) => [r.detector, r.metrics])) as Record<string, DetectorMetrics | undefined>;
  const ens = by.ensemble;
  const old = by.rules;

  return (
    <div className="space-y-3">
      <Summary ens={ens} old={old} meta={offline.meta} mode={config?.mode} />

      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <Kpi label="Bắt được" value={pct(ens?.event_recall)} unit="%" accent={BLUE}
          sub={<>phát hiện {ens?.events_detected?.toLocaleString("vi-VN")} / {ens?.events.toLocaleString("vi-VN")} bất thường cài sẵn{old ? <> · cách cũ: {pct(old.event_recall)} %</> : null}</>} />
        <Kpi label="Báo đúng" value={pct(ens?.event_precision)} unit="%" accent={BLUE}
          sub={<>trong các lần hệ thống báo{old ? <> · cách cũ: {pct(old.event_precision)} %</> : null}</>} />
        <Kpi label="Báo nhầm (mỗi điểm đo)" value={everyDays(ens?.fp_per_station_day)} accent={BLUE}
          sub={<>càng thưa càng tốt{old ? <> · cách cũ: {everyDays(old.fp_per_station_day)}</> : null}</>} />
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[1.15fr_1fr]">
        <Panel className="h-[420px]" title="Xếp hạng các phương pháp"
          subtitle="Điểm chất lượng 0–100: chỉ cao khi vừa bắt được nhiều vừa ít báo nhầm. Rê chuột lên thanh để xem phương pháp làm gì.">
          <ScoreBars rows={rows} />
        </Panel>
        <Panel className="h-[420px]" title="Phương pháp nào bắt được loại nào"
          subtitle="% số bất thường của mỗi loại được phát hiện">
          <TypeHeatmap rows={rows.filter((r) => ["d2", "d4", "d6", "d7", "d8", "rules", "ensemble"].includes(r.detector))} />
        </Panel>
      </div>

      <Methods />
      <OnlinePanel online={online} />
      <Details offline={offline} />
    </div>
  );
}

function Summary({ ens, old, meta, mode }: {
  ens?: DetectorMetrics; old?: DetectorMetrics; meta: NonNullable<DetectorEvalResponse["offline"]>["meta"]; mode?: string;
}) {
  if (!ens) return null;
  const [ra, rb] = fraction(ens.event_recall);
  const [pa, pb] = fraction(ens.event_precision);
  return (
    <Panel bodyClass="pt-3.5">
      <p className="text-[15px] leading-relaxed text-slate-100">
        Cách mới <b className="text-white">bắt được khoảng {ra}/{rb}</b> số bất thường, cứ <b className="text-white">{pb} lần báo thì
        khoảng {pa} lần đúng</b>, và mỗi điểm đo bị báo nhầm khoảng <b className="text-white">{everyDays(ens.fp_per_station_day)}</b>.
        {old && ens.event_f1 > old.event_f1
          ? <> So với cách cũ: bắt được nhiều hơn ({pct(old.event_recall)} → {pct(ens.event_recall)} %) và báo nhầm ít hơn.</> : null}
      </p>
      <p className="mt-2 text-xs leading-relaxed text-slate-400">
        Cách kiểm tra: lấy số liệu thời tiết <b>thật</b> năm {meta.test_year} của {meta.stations?.length ?? "?"} điểm đo, cài thêm{" "}
        {meta.labels_test?.toLocaleString("vi-VN")} bất thường đã biết trước, rồi xem mỗi phương pháp tìm lại được bao nhiêu.
        Ngưỡng được chọn trên năm {meta.val_year}; năm {meta.test_year} chỉ dùng để chấm.
        Hệ thống đang dùng: <b className="text-slate-300">{mode === "ensemble" ? "cách mới (bỏ phiếu)" : "cách cũ"}</b>.
      </p>
    </Panel>
  );
}

function ScoreBars({ rows }: { rows: DetectorRow[] }) {
  const option = useMemo<EChartsOption>(() => {
    const sorted = [...rows].sort((a, b) => b.metrics.event_f1 - a.metrics.event_f1);
    const name = (r: DetectorRow) => METHOD[r.detector]?.name ?? r.label;
    return {
      grid: { left: 178, right: 40, top: 6, bottom: 26 },
      tooltip: { ...tooltipBase, trigger: "axis", axisPointer: { type: "shadow" }, extraCssText: "max-width:340px;white-space:normal",
        formatter: (p: unknown) => {
          const r = sorted[(p as { dataIndex: number }[])[0].dataIndex];
          const m = r.metrics;
          return `<b>${name(r)}</b><br/><span style="color:${INK.secondary}">${METHOD[r.detector]?.what ?? ""}</span><br/>`
            + `Bắt được ${pct(m.event_recall)} % · báo đúng ${pct(m.event_precision)} % · báo nhầm ${everyDays(m.fp_per_station_day)}`;
        } },
      xAxis: { type: "value", max: 100, ...axisBase },
      yAxis: { type: "category", inverse: true, data: sorted.map(name), ...axisBase, axisLine: { show: false },
        axisLabel: { ...axisBase.axisLabel, fontSize: 11.5, width: 170, overflow: "truncate" } },
      series: [{
        type: "bar", barMaxWidth: 18,
        data: sorted.map((r) => ({ value: Math.round(r.metrics.event_f1 * 100),
          itemStyle: { color: r.detector === "ensemble" ? BLUE_DARK : r.detector === "rules" ? GREY : BLUE, borderRadius: [0, 4, 4, 0] } })),
        label: { show: true, position: "right", color: INK.secondary, fontSize: 11 },
      }],
    };
  }, [rows]);
  return <EChart option={option} ariaLabel="Xếp hạng phương pháp theo điểm chất lượng" />;
}

function TypeHeatmap({ rows }: { rows: DetectorRow[] }) {
  const option = useMemo<EChartsOption>(() => {
    const data: { value: [number, number, number | null]; label: { color: string } }[] = [];
    rows.forEach((r, y) => TYPES.forEach((t, x) => {
      const v = r.metrics.recall_by_type[t];
      const n = v === null || v === undefined ? null : Math.round(v * 100);
      data.push({ value: [x, y, n], label: { color: n !== null && n >= 70 ? "#0b1220" : INK.primary } });
    }));
    return {
      grid: { left: 178, right: 10, top: 6, bottom: 26 },
      tooltip: { ...tooltipBase, formatter: (p: unknown) => {
        const v = (p as { value: [number, number, number | null] }).value;
        const t = TYPE_INFO[TYPES[v[0]]];
        return `<b>${METHOD[rows[v[1]].detector]?.name}</b><br/>${t.name} (${t.what}): bắt được ${v[2] ?? "–"} %`;
      } },
      xAxis: { type: "category", data: TYPES.map((t) => TYPE_INFO[t].name), ...axisBase, axisLabel: { ...axisBase.axisLabel, fontSize: 11.5 } },
      yAxis: { type: "category", inverse: true, data: rows.map((r) => METHOD[r.detector]?.name ?? r.label), ...axisBase,
        axisLine: { show: false }, axisLabel: { ...axisBase.axisLabel, fontSize: 11.5, width: 170, overflow: "truncate" } },
      visualMap: { show: false, min: 0, max: 100, inRange: { color: ["#16202f", "#1c5cab", "#3987e5", "#9ec5f4"] } },
      series: [{ type: "heatmap", data, label: { show: true, fontSize: 11, formatter: (p: unknown) => {
        const n = (p as { value: [number, number, number | null] }).value[2];
        return n === null ? "–" : `${n}`;
      } }, itemStyle: { borderColor: "#0f1623", borderWidth: 2 } }],
    };
  }, [rows]);
  return (
    <div className="flex h-full flex-col">
      <div className="min-h-0 flex-1"><EChart option={option} ariaLabel="Tỉ lệ bắt được theo loại bất thường" /></div>
      <p className="pt-1 text-[11px] leading-snug text-slate-500">
        {TYPES.map((t) => <span key={t} className="mr-3 inline-block"><b className="font-medium text-slate-400">{TYPE_INFO[t].name}</b>: {TYPE_INFO[t].what}</span>)}
        <span className="block pt-0.5">&ldquo;Kẹt số&rdquo; là lỗi thiết bị, do bước kiểm tra chất lượng (QC) chặn trước, không phải việc của các phương pháp này.</span>
      </p>
    </div>
  );
}

function Fold({ title, extra, children }: { title: string; extra?: ReactNode; children: ReactNode }) {
  return (
    <details className="group rounded-xl border border-white/[0.07] bg-panel px-4 py-3">
      <summary className="cursor-pointer list-none text-[13px] font-semibold text-slate-100">
        <span className="mr-1.5 inline-block text-slate-500 transition group-open:rotate-90">▸</span>
        {title}{extra}
      </summary>
      {children}
    </details>
  );
}

function Methods() {
  const keys = ["ensemble", "d2", "d4", "d6", "d7", "d8", "d1", "d3", "rules"];
  return (
    <Fold title="Các phương pháp làm gì?">
      <dl className="mt-3 grid grid-cols-1 gap-x-6 gap-y-2.5 md:grid-cols-2 xl:grid-cols-3">
        {keys.map((k) => (
          <div key={k}>
            <dt className="text-sm text-slate-200">
              <span className="mr-1.5 rounded bg-white/[0.06] px-1.5 py-0.5 text-[11px] text-slate-400">{METHOD[k].code}</span>{METHOD[k].name}
            </dt>
            <dd className="mt-0.5 text-xs leading-snug text-slate-400">{METHOD[k].what}</dd>
          </div>
        ))}
      </dl>
    </Fold>
  );
}

function OnlinePanel({ online }: { online: DetectorEvalResponse["online"] }) {
  if (!online) {
    return (
      <Fold title="Chạy thử trên toàn hệ thống" extra={<span className="ml-2 text-[11.5px] font-normal text-slate-500">chưa có</span>}>
        <p className="mt-2 text-xs leading-relaxed text-slate-400">
          Đặt <code className="rounded bg-white/10 px-1">SIM_INJECT_PER_HOUR=6</code> trong .env, chạy{" "}
          <code className="rounded bg-white/10 px-1">docker compose --profile sim up -d simulator</code>, đợi 2–3 giờ rồi chạy{" "}
          <code className="rounded bg-white/10 px-1">python scripts/evaluate_online.py</code>.
        </p>
      </Fold>
    );
  }
  const m = online.metrics;
  return (
    <Panel title="Chạy thử trên toàn hệ thống"
      subtitle={`Dữ liệu giả lập có cài sẵn ${m.events} bất thường, đi qua đủ các bước: kiểm tra chất lượng → phát hiện bất thường → lưu trữ (${fmtNumber(online.meta.hours ?? null, 1)} giờ, ${online.meta.stations ?? "?"} điểm đo).`}>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <Kpi label="Bị phát hiện" value={pct(m.recall_with_qc)} unit="%"
          sub={<>bởi kiểm tra chất lượng hoặc bộ phát hiện bất thường (riêng bộ phát hiện: {pct(m.event_recall)} %)</>} />
        <Kpi label="Báo đúng" value={pct(m.event_precision)} unit="%" sub="trong các lần bộ phát hiện bất thường báo" />
        <Kpi label="Phát hiện sau" value={fmtNumber(m.delay_min ?? null, 0)} unit="phút" sub="kể từ lúc bất thường bắt đầu (trung vị)" />
      </div>
    </Panel>
  );
}

function Details({ offline }: { offline: NonNullable<DetectorEvalResponse["offline"]> }) {
  const [split, setSplit] = useState<"test" | "validation">("test");
  return (
    <Fold title="Số liệu chi tiết (cho báo cáo)" extra={<span className="ml-2 text-[11.5px] font-normal text-slate-500">lượt {offline.run_id}</span>}>
      <div className="mt-3">
        <Segmented label="Năm" value={split} onChange={setSplit}
          options={[{ key: "test", label: `Năm chấm ${offline.meta.test_year ?? ""}`, hint: "Năm dùng để chấm điểm" },
            { key: "validation", label: `Năm chọn ngưỡng ${offline.meta.val_year ?? ""}`, hint: "Năm dùng để chọn ngưỡng và trọng số" }]} />
      </div>
      <div className="mt-3 overflow-x-auto"><CompareTable rows={offline[split]} /></div>
      <Glossary />
    </Fold>
  );
}

function CompareTable({ rows }: { rows: DetectorRow[] }) {
  const th = "px-2.5 py-2 text-right font-medium";
  const td = "px-2.5 py-1.5 text-right tabular-nums text-slate-300";
  return (
    <table className="w-full min-w-[900px] text-sm">
      <thead className="text-xs text-slate-400">
        <tr className="border-b border-white/5">
          <th className="px-2.5 py-1 text-left font-medium" rowSpan={2}>Phương pháp</th>
          <th className="px-2.5 pt-2 text-center font-medium text-slate-500" colSpan={3}>Theo sự kiện (%)</th>
          <th className="px-2.5 pt-2 text-center font-medium text-slate-500" colSpan={3}>Theo giờ (%)</th>
          <th className={th} rowSpan={2}>Trễ (giờ)</th>
          <th className={th} rowSpan={2}>Báo nhầm /<br />điểm / ngày</th>
          <th className={th} rowSpan={2}>Tốc độ<br />(lượt/giây)</th>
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
              <td className={`px-2.5 py-1.5 ${hi ? "font-medium text-sky-200" : "text-slate-200"}`}>
                <span className="mr-1.5 text-[11px] text-slate-500">{METHOD[r.detector]?.code}</span>{METHOD[r.detector]?.name ?? r.label}
              </td>
              <td className={td}>{pct(m.event_precision, 1)}</td>
              <td className={td}>{pct(m.event_recall, 1)}</td>
              <td className={`${td} font-medium text-slate-100`}>{pct(m.event_f1, 1)}</td>
              <td className={td}>{pct(m.precision, 1)}</td>
              <td className={td}>{pct(m.recall, 1)}</td>
              <td className={td}>{pct(m.f1, 1)}</td>
              <td className={td}>{m.delay_h === null || m.delay_h === undefined ? "–" : fmtNumber(m.delay_h, 0)}</td>
              <td className={td}>{fmtNumber(m.fp_per_station_day ?? null, 2)}</td>
              <td className={`${td} text-slate-400`}>{m.throughput ? fmtNumber(m.throughput, 0) : "–"}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function Glossary() {
  const items: [string, string][] = [
    ["P (precision) · báo đúng", "Trong các lần phương pháp báo, bao nhiêu % là bất thường thật."],
    ["R (recall) · bắt được", "Trong các bất thường cài sẵn, bao nhiêu % bị phát hiện."],
    ["F1 · điểm chất lượng", "Kết hợp P và R (trung bình điều hoà): chỉ cao khi cả hai cùng cao."],
    ["Theo sự kiện / theo giờ", "Theo sự kiện: một bất thường được tính là bắt được nếu có ít nhất một lần báo trong lúc nó diễn ra. Theo giờ: chấm từng giờ, thưởng phương pháp báo suốt cả đợt."],
    ["Trễ", "Số giờ từ lúc bất thường bắt đầu tới lần báo đầu tiên (trung vị)."],
    ["Báo nhầm / điểm / ngày", "Số lần báo không trùng bất thường cài sẵn nào, chia cho số điểm đo và số ngày. Số liệu thật có cả những đợt nóng, rét, ô nhiễm thật (không được đánh dấu) nên con số này hơi cao hơn thực tế."],
  ];
  return (
    <dl className="mt-4 grid grid-cols-1 gap-x-6 gap-y-2 border-t border-white/[0.06] pt-3 md:grid-cols-2">
      {items.map(([k, v]) => (
        <div key={k}>
          <dt className="text-xs font-medium text-slate-300">{k}</dt>
          <dd className="text-xs leading-snug text-slate-500">{v}</dd>
        </div>
      ))}
    </dl>
  );
}
