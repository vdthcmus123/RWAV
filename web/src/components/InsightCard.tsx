// Insight Card (tuần 10): diễn giải cảnh báo bằng lời dễ hiểu, kèm bằng chứng số liệu đã truy vấn.
import { useEffect, useState } from "react";
import { SEVERITY } from "../lib/alerts";
import { api } from "../lib/api";
import { fmtTime } from "../lib/metrics";
import type { AlertDetail, Insight, InsightEvidence } from "../lib/types";
import { Panel } from "./ui";

const SECTIONS: [keyof Insight["content"], string][] = [
  ["what", "Chuyện gì đang xảy ra"],
  ["context", "So với mọi năm"],
  ["why", "Vì sao"],
  ["impact", "Ảnh hưởng"],
  ["recommendation", "Nên làm gì"],
];
const CONF: Record<string, { label: string; color: string }> = {
  high: { label: "Độ tin cậy cao", color: "#4ade80" },
  medium: { label: "Độ tin cậy vừa", color: "#facc15" },
  low: { label: "Độ tin cậy thấp", color: "#94a3b8" },
};
const TOOL_LABEL: Record<string, string> = {
  get_alert_detail: "Chi tiết cảnh báo",
  compare_to_baseline: "So với khí hậu nền",
  get_timeseries: "Chuỗi số liệu",
  get_insight_facts: "Phát hiện từ dữ liệu lịch sử",
  find_similar_events: "Cảnh báo tương tự trước đây",
  get_current_conditions: "Số liệu hiện tại",
  get_anomalies: "Bất thường gần đây",
  top_extremes: "Nơi cao/thấp nhất",
  get_active_alerts: "Cảnh báo đang mở",
};

function modelName(m: string | null): string {
  if (!m) return "";
  return m.replace(/^gemini-/, "Gemini ").replace(/-flash-lite$/, " Flash-Lite").replace(/-flash$/, " Flash").replace(/-pro$/, " Pro");
}

export function InsightCard({ alert }: { alert: AlertDetail }) {
  const ins = alert.insight ?? null;
  const [asked, setAsked] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  // thẻ mới về (insight_id đổi) -> tắt trạng thái "đang tạo"
  useEffect(() => setAsked(null), [ins?.insight_id]);
  useEffect(() => {
    if (asked === null) return;
    const t = setTimeout(() => setAsked(null), 120_000);
    return () => clearTimeout(t);
  }, [asked]);

  const regenerate = async () => {
    setErr(null);
    try {
      await api.regenerateInsight(alert.alert_id);
      setAsked(Date.now());
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };
  const button = (
    <button onClick={regenerate} disabled={asked !== null}
      className="rounded-md border border-white/10 px-2.5 py-1 text-xs text-slate-300 transition hover:bg-white/[0.06] disabled:opacity-50">
      {asked !== null ? "Đang tạo…" : ins ? "Tạo lại" : "Tạo thẻ"}
    </button>
  );

  if (!ins) {
    return (
      <Panel title="Insight Card" actions={button}>
        <p className="text-sm text-slate-400">
          {alert.status === "resolved"
            ? "Cảnh báo đã kết thúc trước khi có thẻ."
            : "Chưa có thẻ. insight-worker tạo thẻ khoảng 1 phút sau khi cảnh báo mở hoặc leo thang (nguồn giả lập mặc định không tự tạo — bấm “Tạo thẻ”)."}
        </p>
        {err && <p className="mt-1 text-xs text-rose-300">Không gửi được yêu cầu: {err}</p>}
      </Panel>
    );
  }

  const c = ins.content;
  const conf = CONF[c.confidence] ?? CONF.medium;
  const stale = ins.severity && ins.severity !== alert.severity && alert.status !== "resolved";
  return (
    <Panel title="Insight Card" actions={button}
      subtitle={<>
        {ins.mode === "llm" ? <>Viết bởi AI ({modelName(ins.model)})</> : <>Thẻ tự động từ số liệu</>}
        {" · "}{fmtTime(ins.created_at)}
        {ins.severity && <> · khi cảnh báo ở mức {SEVERITY[ins.severity]?.label.toLowerCase()}</>}
      </>}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-[15px] font-semibold text-white">{c.title}</h3>
        <Badge color={conf.color}>{conf.label}</Badge>
        {ins.verified ? <Badge color="#4ade80">✓ Số liệu đã đối chiếu</Badge>
          : <Badge color="#fb923c">Có số chưa khớp dữ liệu</Badge>}
      </div>
      {stale && <p className="mt-1 text-xs text-amber-300/90">Cảnh báo đã đổi mức sau khi viết thẻ — thẻ mới sẽ được tạo tự động.</p>}

      <dl className="mt-3 grid grid-cols-1 gap-x-8 gap-y-3 md:grid-cols-2">
        {SECTIONS.map(([k, label]) => (
          <div key={k} className={k === "recommendation" ? "md:col-span-2" : ""}>
            <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</dt>
            <dd className="mt-0.5 text-sm leading-relaxed text-slate-200">{String(c[k] ?? "")}</dd>
          </div>
        ))}
      </dl>

      {ins.mode === "template" && ins.meta?.fallback_reason && (
        <p className="mt-3 text-xs text-slate-500">Dùng thẻ tự động vì: {ins.meta.fallback_reason}.</p>
      )}
      {err && <p className="mt-1 text-xs text-rose-300">Không gửi được yêu cầu: {err}</p>}
      {!!ins.evidence?.length && <Evidence items={ins.evidence} meta={ins} />}
    </Panel>
  );
}

function Badge({ color, children }: { color: string; children: React.ReactNode }) {
  return (
    <span className="rounded-md px-2 py-0.5 text-[11px] font-medium" style={{ color, background: `${color}1f` }}>{children}</span>
  );
}

function Evidence({ items, meta }: { items: InsightEvidence[]; meta: Insight }) {
  return (
    <details className="group mt-3 border-t border-white/[0.06] pt-2.5">
      <summary className="cursor-pointer list-none text-xs text-slate-400 hover:text-slate-200">
        <span className="mr-1 inline-block transition group-open:rotate-90">▸</span>
        Bằng chứng: {items.length} truy vấn dữ liệu
        {meta.mode === "llm" && meta.meta?.requests ? ` · ${meta.meta.requests} lượt gọi AI` : ""}
        {meta.prompt_version ? ` · prompt ${meta.prompt_version}` : ""}
      </summary>
      <ul className="mt-2 space-y-1.5">
        {items.map((e, i) => (
          <li key={i} className="text-xs leading-snug">
            <span className="text-slate-300">{TOOL_LABEL[e.tool] ?? e.tool}</span>
            <span className="text-slate-600"> · {e.tool}({Object.entries(e.args).map(([k, v]) => `${k}=${String(v)}`).join(", ")})</span>
            <div className="text-slate-500">{summarize(e)}</div>
          </li>
        ))}
      </ul>
    </details>
  );
}

const vn = (v: unknown) => (typeof v === "number" ? v.toLocaleString("vi-VN", { maximumFractionDigits: 2 }) : String(v ?? "–"));

/** Một dòng tóm tắt kết quả tool cho người đọc (không in JSON thô). */
function summarize(e: InsightEvidence): string {
  const r = e.result as Record<string, unknown>;
  if (!r) return "";
  if (r.error) return `lỗi: ${String(r.error)}`;
  const u = (r.unit as string) ?? "";
  switch (e.tool) {
    case "compare_to_baseline":
      if (r.baseline_mean === undefined) return String(r.note ?? "");
      return `${r.period}: ${vn(r.value)} ${u} · trung bình nhiều năm ${vn(r.baseline_mean)} ${u} · chênh ${vn(r.diff)} ${u} · z = ${vn(r.z)} · ${String(r.band ?? "")}`;
    case "get_timeseries":
      return r.n ? `${vn(r.n)} mốc · thấp nhất ${vn(r.min)} ${u} (${r.min_time}) · cao nhất ${vn(r.max)} ${u} (${r.max_time}) · trung bình ${vn(r.mean)} ${u}` : String(r.note ?? "");
    case "get_alert_detail":
      return `${r.title} · ${vn(r.n_stations)} điểm · đỉnh ${vn(r.peak_value)} ${u} tại ${r.peak_station} · từ ${r.started}`;
    case "get_insight_facts": {
      const f = (r.facts as { fact_id: number; statement: string }[]) ?? [];
      return f.length ? f.slice(0, 3).map((x) => `#${x.fact_id} ${x.statement}`).join(" · ") + (f.length > 3 ? ` · … (+${f.length - 3})` : "") : "không có";
    }
    case "find_similar_events":
      return `${vn(r.count)} cảnh báo cùng loại (kể cả cảnh báo này)`;
    case "top_extremes": {
      const it = (r.items as { station: string; value: number }[]) ?? [];
      return it.map((x) => `${x.station}: ${vn(x.value)} ${u}`).join(" · ");
    }
    case "get_anomalies":
      return `${vn(r.count)} sự kiện bất thường`;
    case "get_current_conditions": {
      const st = (r.stations as { station: string; temperature_c?: number }[]) ?? [];
      return st.map((x) => `${x.station}: ${vn(x.temperature_c)} °C`).join(" · ");
    }
    default:
      return JSON.stringify(r).slice(0, 200);
  }
}
