// Sức khoẻ hệ thống (tuần 6, mở rộng tuần 12): trạng thái service theo consumer group Kafka, thông lượng theo topic,
// consumer lag, độ trễ ingest → API, DLQ, AI; số liệu từ GET /api/system/pipeline (services/api/monitor.py).
import { useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { Fragment, useMemo } from "react";
import { EChart } from "../components/EChart";
import { LiveFeed } from "../components/panels";
import { Empty, Panel, Skeleton } from "../components/ui";
import { api } from "../lib/api";
import { axisBase, legendBase, timeAxisLabel, tipRow, tooltipBase, fmtFull, num } from "../lib/chart";
import { useNow, useStations } from "../lib/hooks";
import { ago, fmtNumber, fmtTime, nowMs } from "../lib/metrics";
import type { PipelineGroup, PipelineResponse } from "../lib/types";
import { useStore } from "../store";

const STALE_MIN: Record<string, number> = { open_meteo: 90, simulator: 2, replay: 10 };
const TOPIC_COLOR: Record<string, string> = {
  "raw.weather": "#38bdf8", "raw.aqi": "#a78bfa", "clean.observations": "#34d399", anomalies: "#fb923c", alerts: "#f87171", dlq: "#f472b6",
};
const GROUP_DESC: Record<string, string> = {
  "qc-processor": "raw.* → kiểm tra chất lượng, VN_AQI → clean.observations",
  "db-sink": "clean + anomalies + alerts → TimescaleDB",
  "anomaly-processor": "clean → detector D1–D8 + ensemble → anomalies",
  "alert-manager": "clean + anomalies → cảnh báo (vòng đời)",
  "insight-worker": "alerts → Insight Card, bản tin sáng (Gemini)",
  "api-live": "cầu Kafka → Redis → WebSocket",
  replayer: "phát lại sự kiện lịch sử (lệnh control)",
};

function Dot({ ok, warn }: { ok: boolean | null; warn?: boolean }) {
  const c = ok === null ? "bg-slate-500" : ok ? "bg-emerald-400" : warn ? "bg-amber-400" : "bg-rose-500";
  return <span className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${c}`} />;
}

const groupOk = (g?: PipelineGroup) => (g ? (g.members ?? 0) > 0 : null);
const sec = (x: number | null | undefined) => (x == null ? "–" : x < 1 ? `${fmtNumber(x * 1000, 0)} ms` : `${fmtNumber(x, x < 10 ? 2 : 1)} s`);

export function SystemPage() {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 10_000, retry: 0 });
  const sum = useQuery({ queryKey: ["summary"], queryFn: api.summary, refetchInterval: 10_000 });
  const pipe = useQuery({ queryKey: ["pipeline"], queryFn: api.pipeline, refetchInterval: 10_000, retry: 0 });
  const { ws, messages, lastMessageAt, source } = useStore();
  useNow(5000);
  const stations = useStations();
  const src = (sum.data?.sources ?? []).filter((s) => s.source === "open_meteo" || s.source === "replay");
  const fresh = (s: { source: string; latest: string | null }) =>
    s.latest !== null && ((s.source === "replay" ? nowMs() : Date.now()) - new Date(s.latest).getTime()) / 60000 < (STALE_MIN[s.source] ?? 60);
  const p = pipe.data;
  const g = Object.fromEntries((p?.groups ?? []).map((x) => [x.group, x]));
  const rate = (t: string) => p?.topics?.find((x) => x.topic === t)?.rate ?? null;

  const nodes: { name: string; desc: string; ok: boolean | null }[] = [
    { name: "ingestor", desc: "Open-Meteo → raw.*", ok: src.some((s) => s.source === "open_meteo" && fresh(s)) },
    { name: "replayer", desc: "phát lại sự kiện → raw.*", ok: groupOk(g["replayer"]) },
    { name: "Kafka", desc: `${fmtNumber((rate("raw.weather") ?? 0) + (rate("raw.aqi") ?? 0), 1)} msg/s vào`, ok: p ? p.available : null },
    { name: "qc-processor", desc: "raw.* → clean", ok: groupOk(g["qc-processor"]) },
    { name: "anomaly-processor", desc: "clean → anomalies", ok: groupOk(g["anomaly-processor"]) },
    { name: "alert-manager", desc: "→ alerts", ok: groupOk(g["alert-manager"]) },
    { name: "db-sink", desc: "→ TimescaleDB", ok: groupOk(g["db-sink"]) ?? health.data?.db ?? null },
    { name: "insight-worker", desc: "→ AI", ok: groupOk(g["insight-worker"]) },
    { name: "API + Redis", desc: "REST · WebSocket", ok: health.data ? health.data.redis : false },
    { name: "Web", desc: `WebSocket ${ws === "open" ? "mở" : ws === "connecting" ? "đang kết nối" : "đóng"}`, ok: ws === "open" },
  ];
  const lagTotal = (p?.groups ?? []).filter((x) => !x.group.startsWith("loadtest")).reduce((a, x) => a + x.lag_total, 0);
  const rawIn = (rate("raw.weather") ?? 0) + (rate("raw.aqi") ?? 0);

  return (
    <div className="space-y-3 p-3">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 2xl:grid-cols-6">
        {[
          { label: "API", value: health.isError ? "Mất kết nối" : health.data?.status === "ok" ? "Hoạt động" : health.data ? "Suy giảm" : "…", ok: health.data?.status === "ok", sub: `DB ${health.data?.db ? "OK" : "lỗi"} · Redis ${health.data?.redis ? "OK" : "lỗi"}` },
          { label: "Thông lượng vào", value: p?.available ? `${fmtNumber(rawIn, 1)} msg/s` : "–", ok: p?.available && rawIn > 0 ? true : null,
            sub: rawIn > 0 ? `clean ${fmtNumber(rate("clean.observations") ?? 0, 1)} msg/s` : "Open-Meteo gửi theo đợt mỗi giờ — giữa các đợt là 0" },
          { label: "Độ trễ ingest → API", value: sec(p?.latency?.p95), ok: p?.latency?.p95 == null ? null : p.latency.p95 < 5,
            sub: p?.latency?.n ? `p95 · p50 ${sec(p?.latency?.p50)} · ${p.latency.n} bản ghi/60 s` : "đo khi có đợt dữ liệu mới (60 giây gần nhất)" },
          { label: "Consumer lag", value: p?.available ? fmtNumber(lagTotal, 0) : "–", ok: p?.available ? lagTotal < 1000 : null, sub: "message chưa xử lý (mọi group)" },
          { label: "Tỉ lệ DLQ", value: p?.dlq_ratio == null ? "–" : `${fmtNumber(100 * p.dlq_ratio, 2)}%`, ok: p?.dlq_ratio == null ? null : p.dlq_ratio < 0.05, sub: "bản ghi lỗi / bản ghi thô" },
          { label: "Client WebSocket", value: String(health.data?.ws_clients ?? "–"), ok: (health.data?.ws_clients ?? 0) > 0, sub: `${fmtNumber(messages, 0)} bản tin tới trang này` },
        ].map((c) => (
          <div key={c.label} className="rounded-xl border border-white/[0.07] bg-panel px-4 py-3">
            <p className="flex items-center gap-2 text-[11px] uppercase tracking-wide text-slate-400"><Dot ok={c.ok} warn /> {c.label}</p>
            <p className="mt-1.5 text-xl font-semibold tabular-nums text-white">{c.value}</p>
            <p className="mt-0.5 truncate text-[11px] text-slate-500">{c.sub}</p>
          </div>
        ))}
      </div>

      <Panel title="Pipeline" subtitle="Xanh: service đang chạy (consumer group có thành viên) · đỏ: dừng · xám: chưa đo được">
        <div className="flex flex-wrap items-center gap-2 py-2">
          {nodes.map((n, i) => (
            <div key={n.name} className="flex items-center gap-2">
              <div className={`rounded-lg border px-3 py-2 ${n.ok === true ? "border-emerald-400/40 bg-emerald-400/[0.06]" : n.ok === false ? "border-rose-400/40 bg-rose-400/[0.06]" : "border-white/10 bg-white/[0.02]"}`}>
                <p className="text-[13px] font-medium text-slate-100">{n.name}</p>
                <p className="text-[11px] text-slate-400">{n.desc}</p>
              </div>
              {i < nodes.length - 1 && <span className="text-slate-600">→</span>}
            </div>
          ))}
        </div>
        {p && !p.available && (
          <p className="mt-1 text-xs text-amber-200/90">Chưa có số liệu Kafka: API (API_BRIDGE=1) lấy mẫu mỗi 10 giây — đợi một lúc hoặc xem log <code>docker compose logs api</code>.</p>
        )}
      </Panel>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[1.5fr_1fr]">
        <Panel title="Thông lượng theo topic" subtitle="message/giây, 30 phút gần nhất (độ tăng end offset Kafka)" bodyClass="h-[260px]">
          {pipe.isLoading ? <Skeleton className="h-full" /> : p?.history?.length ? <Throughput p={p} /> : <Empty title="Chưa có lịch sử" hint="Cần vài phút sau khi API khởi động" />}
        </Panel>
        <Panel title="Consumer group" subtitle="Lag = số message đã vào topic nhưng group chưa xử lý">
          {!p?.groups?.length ? <Empty title="Chưa đọc được consumer group" /> : (
            <table className="w-full text-[13px] tabular-nums">
              <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                <tr><th className="py-1.5 font-medium">Service</th><th className="whitespace-nowrap pl-4 text-right font-medium">Thành viên</th><th className="pl-4 text-right font-medium">Lag</th></tr>
              </thead>
              <tbody>
                {p.groups.filter((x) => x.group !== "simulator" && !x.group.startsWith("loadtest")).map((x) => (
                  <tr key={x.group} className="border-t border-white/[0.06]" title={Object.entries(x.lag).map(([t, v]) => `${t}: ${v}`).join("\n")}>
                    <td className="py-1.5">
                      <span className="flex items-center gap-2"><Dot ok={groupOk(x)} /><span className="text-slate-100">{x.group}</span></span>
                      <span className="block pl-[18px] text-[11px] text-slate-500">{GROUP_DESC[x.group] ?? x.state ?? ""}</span>
                    </td>
                    <td className="pl-4 text-right text-slate-300">{x.members ?? "–"}</td>
                    <td className={`pl-4 text-right ${x.lag_total > 1000 ? "text-amber-300" : "text-slate-200"}`}>{fmtNumber(x.lag_total, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[1.4fr_1fr]">
        <div className="space-y-3">
          <Panel title="Dữ liệu ghi vào DB trong 1 giờ qua" subtitle="Theo nguồn (nguồn Phát lại: 1 giờ tính theo đồng hồ sự kiện)">
            {sum.isLoading ? <Skeleton className="h-24" /> : (
              <table className="w-full text-sm tabular-nums">
                <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                  <tr><th className="py-1.5 font-medium">Nguồn</th><th className="text-right font-medium">Bản ghi</th><th className="text-right font-medium">Điểm</th>
                    <th className="text-right font-medium">QC nghi vấn</th><th className="text-right font-medium">Độ trễ p95</th><th className="text-right font-medium">Mới nhất</th></tr>
                </thead>
                <tbody>
                  {src.map((s) => (
                    <tr key={s.source} className="border-t border-white/[0.06]">
                      <td className="py-2"><span className="flex items-center gap-2"><Dot ok={fresh(s)} warn />{s.source}</span></td>
                      <td className="text-right">{fmtNumber(s.n, 0)}</td>
                      <td className="text-right">{s.stations}</td>
                      <td className="text-right">{s.suspect} <span className="text-slate-500">({fmtNumber(s.n ? (100 * s.suspect) / s.n : 0, 2)}%)</span></td>
                      <td className="text-right text-slate-300">{sec(p?.latency?.by_source?.[s.source]?.p95)}</td>
                      <td className="text-right text-slate-300">{fmtTime(s.latest)} <span className="text-slate-500">· {ago(s.latest, s.source === "replay" ? nowMs() : Date.now())}</span></td>
                    </tr>
                  ))}
                  {!src.length && <tr><td colSpan={6} className="py-4 text-center text-slate-500">Không có bản ghi nào trong 1 giờ qua</td></tr>}
                </tbody>
              </table>
            )}
          </Panel>
          <AiAndAlerts p={p} />
        </div>
        <div className="space-y-3">
          <Panel title="Công cụ giám sát" subtitle="Mở trong tab mới">
            <ul className="grid grid-cols-2 gap-2 text-[13px]">
              {[
                ["Kafka UI", 8080, "topic, message, consumer group"], ["Grafana", 3000, "--profile monitoring"],
                ["Prometheus", 9090, "--profile monitoring"], ["API /metrics", 0, "định dạng Prometheus"],
              ].map(([name, port, hint]) => (
                <li key={String(name)}>
                  <a target="_blank" rel="noreferrer" href={port ? `${location.protocol}//${location.hostname}:${port}` : "/api/system/metrics"}
                    className="block rounded-lg border border-white/[0.07] px-3 py-2 hover:bg-white/[0.04]">
                    <span className="text-slate-100">{name} ↗</span><span className="block text-[11px] text-slate-500">{hint}</span>
                  </a>
                </li>
              ))}
            </ul>
          </Panel>
          <Panel title="Trình duyệt này" subtitle="Kết nối realtime của trang">
            <dl className="grid grid-cols-2 gap-y-2 text-sm">
              <dt className="text-slate-400">Nguồn đang xem</dt><dd className="text-right text-slate-100">{source}</dd>
              <dt className="text-slate-400">WebSocket</dt><dd className="text-right text-slate-100">{ws}</dd>
              <dt className="text-slate-400">Bản tin đã nhận</dt><dd className="text-right tabular-nums text-slate-100">{fmtNumber(messages, 0)}</dd>
              <dt className="text-slate-400">Bản tin gần nhất</dt><dd className="text-right text-slate-100">{lastMessageAt ? ago(new Date(lastMessageAt).toISOString(), Date.now()) : "–"}</dd>
            </dl>
          </Panel>
          <Panel className="h-[360px]" title="Luồng cập nhật realtime" subtitle="Bản tin mới nhất qua WebSocket" bodyClass="overflow-auto">
            <LiveFeed stations={stations.data ?? []} />
          </Panel>
        </div>
      </div>
    </div>
  );
}

function Throughput({ p }: { p: PipelineResponse }) {
  const option = useMemo<EChartsOption>(() => {
    const hist = p.history ?? [];
    const topics = Object.keys(TOPIC_COLOR).filter((t) => hist.some((h) => (h.rates[t] ?? 0) > 0));
    return {
      grid: { left: 40, right: 12, top: 30, bottom: 24 },
      legend: { ...legendBase, top: 0, left: 0 },
      tooltip: {
        ...tooltipBase, trigger: "axis",
        formatter: (ps: unknown) => {
          const arr = ps as { axisValue: number; seriesName: string; color: string; value: [number, number | null] }[];
          return arr.length ? `<div style="margin-bottom:4px;color:#94a3b8">${fmtFull(arr[0].axisValue)}</div>` +
            arr.map((x) => tipRow(x.color, x.seriesName, `${num(x.value[1], 2)} msg/s`)).join("") : "";
        },
      },
      xAxis: { type: "time", ...axisBase, splitLine: { show: false }, axisLabel: { ...axisBase.axisLabel, formatter: (v: number) => timeAxisLabel(v) } },
      yAxis: { type: "value", ...axisBase, min: 0 },
      series: topics.map((t) => ({
        type: "line", name: t, showSymbol: false, smooth: 0.3, color: TOPIC_COLOR[t], lineStyle: { width: 2 },
        data: hist.map((h) => [new Date(h.t).getTime(), h.rates[t]]),
      })),
    };
  }, [p]);
  return <EChart option={option} ariaLabel="Thông lượng theo topic Kafka" />;
}

function AiAndAlerts({ p }: { p: PipelineResponse | undefined }) {
  const db = p?.db ?? {};
  const rows: [string, string][] = [
    ["Câu hỏi AI Analyst (từ khi API chạy)", fmtNumber(p?.ai.chats ?? 0, 0)],
    ["Lượt gọi LLM · token", `${fmtNumber(p?.ai.llm_calls ?? 0, 0)} · ${fmtNumber(p?.ai.llm_tokens ?? 0, 0)}`],
    ["Insight/bản tin 24 giờ", Object.entries(db.insights_24h ?? {}).map(([m, n]) => `${n} ${m === "llm" ? "AI viết" : "theo mẫu"}`).join(" · ") || "0"],
    ["Cảnh báo đang mở", Object.entries(db.alerts_open ?? {}).map(([s, n]) => `${s} ${n}`).join(" · ") || "0"],
    ["Bất thường 1 giờ qua", Object.entries(db.anomalies_1h ?? {}).map(([s, n]) => `${s} ${n}`).join(" · ") || "0"],
  ];
  return (
    <Panel title="Cảnh báo, bất thường và AI" subtitle="Từ DB và bộ đếm của API (cũng xuất ra /metrics cho Prometheus)">
      <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1.5 text-[13px]">
        {rows.map(([k, v]) => (
          <Fragment key={k}><dt className="text-slate-400">{k}</dt><dd className="text-right tabular-nums text-slate-100">{v}</dd></Fragment>
        ))}
      </dl>
    </Panel>
  );
}
