// Câu trả lời của AI (dùng ở trang AI Analyst và ngăn "Vì sao bất thường?"):
// các tra cứu đã làm (bấm để xem số liệu, có biểu đồ nhỏ), chữ hiện dần, nhãn hậu kiểm số liệu.
import type { EChartsOption } from "echarts";
import { type ReactNode, useMemo, useState } from "react";
import { type AiEvent, summarizeTool, type ToolEvent, toolTitle, vn } from "../lib/ai";
import { axisBase, tooltipBase } from "../lib/chart";
import { EChart } from "./EChart";

export interface AiMessage {
  role: "user" | "assistant";
  text: string;
  tools: ToolEvent[];
  streaming?: boolean;
  verify?: { ok: boolean; checked: number; unmatched: string[] };
  done?: { model: string; requests: number; latency_ms: number; usage: { total_tokens?: number } };
  error?: string;
}

export const emptyAnswer = (): AiMessage => ({ role: "assistant", text: "", tools: [], streaming: true });

/** Áp một sự kiện SSE vào câu trả lời đang dựng (trả về object mới). */
export function applyEvent(m: AiMessage, e: AiEvent): AiMessage {
  switch (e.type) {
    case "text":
      return { ...m, text: m.text + e.text };
    case "tool_call":
      return { ...m, tools: [...m.tools, { id: e.id, name: e.name, args: e.args }] };
    case "tool_result":
      return { ...m, tools: m.tools.map((t) => (t.id === e.id ? { ...t, result: e.result } : t)) };
    case "verify":
      return { ...m, verify: { ok: e.ok, checked: e.checked, unmatched: e.unmatched } };
    case "done":
      return { ...m, streaming: false, done: { model: e.model, requests: e.requests, latency_ms: e.latency_ms, usage: e.usage } };
    case "error":
      return { ...m, streaming: false, error: e.message };
    default:
      return m;
  }
}

export function AiAnswer({ m }: { m: AiMessage }) {
  const [open, setOpen] = useState<number | null>(null);
  const shown = open === null ? null : m.tools.find((t) => t.id === open) ?? null;
  return (
    <div className="space-y-2">
      {m.tools.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {m.tools.map((t) => (
            <button key={t.id} onClick={() => setOpen(open === t.id ? null : t.id)}
              className={`rounded-md border px-2 py-0.5 text-[11.5px] transition ${open === t.id ? "border-sky-400/50 bg-sky-400/10 text-sky-200" : "border-white/10 text-slate-400 hover:text-slate-200"}`}
              title="Bấm để xem số liệu đã tra">
              {t.result ? (t.result.error ? "⚠ " : "✓ ") : "… "}{toolTitle(t.name, t.args)}
            </button>
          ))}
        </div>
      )}
      {shown && <ToolDetail t={shown} />}
      {(m.text || m.streaming) && (
        <div className="text-[14px] leading-relaxed text-slate-100">
          <Markdown text={m.text} />
          {m.streaming && <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse rounded-sm bg-sky-300/70 align-middle" />}
        </div>
      )}
      {m.error && <p className="rounded-md bg-rose-500/10 px-2.5 py-1.5 text-[13px] text-rose-200">{m.error}</p>}
      {!m.streaming && !m.error && m.done && (
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
          {m.verify && (m.verify.ok
            ? <span className="rounded bg-emerald-400/10 px-1.5 py-0.5 text-emerald-300" title="Mọi con số trong câu trả lời đều có trong số liệu đã tra">✓ {m.verify.checked ? `${m.verify.checked} con số đã đối chiếu` : "Không có số cần đối chiếu"}</span>
            : <span className="rounded bg-amber-400/10 px-1.5 py-0.5 text-amber-300" title="Các số này không tìm thấy trong số liệu đã tra — hãy kiểm tra lại">⚠ Chưa đối chiếu được: {m.verify.unmatched.join(", ")}</span>)}
          <span>{m.done.model.replace(/^gemini-/, "Gemini ")} · {m.done.requests} lượt · {vn(Math.round(m.done.latency_ms / 100) / 10)} s{m.done.usage?.total_tokens ? ` · ${vn(m.done.usage.total_tokens)} token` : ""}</span>
        </div>
      )}
    </div>
  );
}

function ToolDetail({ t }: { t: ToolEvent }) {
  const r = t.result;
  if (!r) return <p className="text-xs text-slate-500">Đang tra…</p>;
  const u = String(r.unit ?? "");
  let body: ReactNode = <p className="text-xs text-slate-400">{summarizeTool(t.name, r)}</p>;
  if (t.name === "get_timeseries" && Array.isArray(r.points) && r.points.length > 1) {
    body = (
      <>
        <p className="text-xs text-slate-400">{summarizeTool(t.name, r)}</p>
        <div className="h-[130px]"><Spark points={r.points as [string, number | null][]} unit={u} /></div>
      </>
    );
  } else if (t.name === "top_extremes" && Array.isArray(r.items)) {
    const items = r.items as { station: string; value: number }[];
    const max = Math.max(...items.map((x) => Math.abs(x.value || 0)), 1);
    body = (
      <div className="space-y-1">
        <p className="text-[11px] text-slate-500">{String(r.aggregate ?? "")} · {String(r.hours ?? "")} giờ qua</p>
        {items.map((x) => (
          <div key={x.station} className="grid grid-cols-[minmax(0,180px)_1fr_auto] items-center gap-2 text-xs">
            <span className="truncate text-slate-300">{x.station}</span>
            <span className="h-2 rounded-sm bg-sky-500/70" style={{ width: `${(Math.abs(x.value || 0) / max) * 100}%` }} />
            <span className="tabular-nums text-slate-200">{vn(x.value)} {u}</span>
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className="rounded-lg border border-white/[0.07] bg-white/[0.02] px-3 py-2">
      <p className="mb-1 text-[11px] font-medium text-slate-300">{toolTitle(t.name, t.args)}</p>
      {body}
    </div>
  );
}

function Spark({ points, unit }: { points: [string, number | null][]; unit: string }) {
  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 40, right: 8, top: 8, bottom: 20 },
    tooltip: { ...tooltipBase, trigger: "axis", valueFormatter: (v) => `${vn(v)} ${unit}` },
    xAxis: { type: "category", data: points.map((p) => p[0]), ...axisBase, axisLabel: { ...axisBase.axisLabel, fontSize: 10, interval: "auto" } },
    yAxis: { type: "value", scale: true, ...axisBase, axisLabel: { ...axisBase.axisLabel, fontSize: 10 } },
    series: [{ type: "line", data: points.map((p) => p[1]), symbol: "none", lineStyle: { width: 2, color: "#3987e5" },
      areaStyle: { color: "rgba(57,135,229,0.12)" } }],
  }), [points, unit]);
  return <EChart option={option} ariaLabel="Chuỗi số liệu đã tra" />;
}

/** Markdown tối giản: đoạn văn, gạch đầu dòng, danh sách số, **đậm**, ### tiêu đề. */
export function Markdown({ text }: { text: string }) {
  const blocks = text.replace(/\r/g, "").split(/\n{2,}/);
  return (
    <>
      {blocks.map((b, i) => {
        const lines = b.split("\n").filter((l) => l.trim());
        if (!lines.length) return null;
        if (lines.every((l) => /^\s*[-*•]\s+/.test(l))) {
          return <ul key={i} className="my-1.5 list-disc space-y-0.5 pl-5">{lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*[-*•]\s+/, ""))}</li>)}</ul>;
        }
        if (lines.every((l) => /^\s*\d+[.)]\s+/.test(l))) {
          return <ol key={i} className="my-1.5 list-decimal space-y-0.5 pl-5">{lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*\d+[.)]\s+/, ""))}</li>)}</ol>;
        }
        return (
          <p key={i} className="my-1.5">
            {lines.map((l, j) => {
              const h = /^#{1,4}\s+(.*)$/.exec(l);
              const bullet = /^\s*[-*•]\s+(.*)$/.exec(l);
              return (
                <span key={j}>
                  {j > 0 && <br />}
                  {h ? <b className="text-white">{inline(h[1])}</b> : bullet ? <>• {inline(bullet[1])}</> : inline(l)}
                </span>
              );
            })}
          </p>
        );
      })}
    </>
  );
}

function inline(s: string): ReactNode {
  const parts = s.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((p, i) => (p.startsWith("**") && p.endsWith("**") && p.length > 4
    ? <b key={i} className="font-semibold text-white">{p.slice(2, -2)}</b>
    : <span key={i}>{p}</span>));
}

