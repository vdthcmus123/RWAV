// Phát lại sự kiện lịch sử (tuần 12): chọn sự kiện, điều khiển replayer, theo dõi diễn biến, cảnh báo, Insight Card
// và hỏi AI — tất cả trong trang này với nguồn "replay"; các trang khác luôn là dữ liệu thời gian thực.
import { useMutation, useQueries, useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { useMemo, useState } from "react";
import { EChart } from "../components/EChart";
import { Icon } from "../components/Icons";
import { replayLabel } from "../components/Shell";
import { Empty, Kpi, Panel } from "../components/ui";
import { HazardIcon, SEVERITY, STATUS } from "../lib/alerts";
import { api } from "../lib/api";
import { axisBase, fmtFull, legendBase, num, timeAxisLabel, tipRow, tooltipBase } from "../lib/chart";
import { useStationIndex } from "../lib/hooks";
import { colorFor, fmtNumber, fmtTime, METRICS, type MetricKey } from "../lib/metrics";
import { streamAi } from "../lib/ai";
import { AiAnswer, type AiMessage, applyEvent, emptyAnswer } from "../components/AiAnswer";
import { InsightCard } from "../components/InsightCard";
import type { ReplayEvent, ReplayState } from "../lib/types";
import { useStore } from "../store";

const SPEEDS = [60, 180, 360, 720, 1800, 3600];
const LINE = ["#38bdf8", "#f472b6", "#a3e635", "#fbbf24", "#c084fc", "#2dd4bf"];
const STATUS_TEXT: Record<string, [string, string]> = {
  idle: ["Chưa phát", "text-slate-400"], loading: ["Đang chuẩn bị", "text-sky-300"], warmup: ["Khởi động detector", "text-sky-300"],
  playing: ["Đang phát", "text-emerald-300"], paused: ["Tạm dừng", "text-amber-300"], finished: ["Đã phát xong", "text-violet-300"],
  stopped: ["Đã dừng", "text-slate-300"], error: ["Lỗi", "text-rose-300"],
};
const METRIC_OF: Record<string, MetricKey> = { temperature_2m: "temperature_2m", wind_gusts_10m: "wind_gusts_10m", pm2_5: "pm2_5", precipitation: "precip_1h" };
const running = (s?: string) => s === "loading" || s === "warmup" || s === "playing" || s === "paused";
const speedText = (x: number) => `×${fmtNumber(x, 0)}`;
const perHour = (x: number) => (3600 / x >= 60 ? `${fmtNumber(3600 / x / 60, 0)} phút` : `${fmtNumber(3600 / x, 0)} giây`);

export function Replay() {
  const live = useStore((s) => s.replay);
  const q = useQuery({
    queryKey: ["replay"], queryFn: api.replay,
    refetchInterval: (qq) => (running(qq.state.data?.state.status) ? 2000 : 10_000),
  });
  // trạng thái mới nhất: WebSocket hoặc REST, cái nào cập nhật sau
  const state: ReplayState = useMemo(() => {
    const a = q.data?.state;
    if (!live) return a ?? { status: "idle" };
    if (!a) return live;
    return (live.updated_at ?? "") > (a.updated_at ?? "") ? live : a;
  }, [q.data, live]);
  const events = q.data?.events ?? [];
  const current = events.find((e) => e.id === state.event) ?? null;

  return (
    <div className="grid grid-cols-1 gap-3 p-3 2xl:grid-cols-[1fr_400px]">
      <div className="min-w-0 space-y-3">
        <Player state={state} online={q.data?.online ?? false} clock={q.data?.clock ?? null} />
        {current && state.status !== "idle" && <Progress state={state} event={current} />}
        <Panel title="Sự kiện lịch sử" subtitle="Dữ liệu ERA5 (thời tiết) + CAMS (bụi) theo giờ, giữ nguyên ngày giờ gốc nên so đúng khí hậu nền của mùa đó">
          {!events.length ? <Empty title="Chưa có danh sách sự kiện" hint="Kiểm tra config/replay_events.yaml và service replayer" /> : (
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              {events.map((e) => <EventCard key={e.id} ev={e} active={e.id === state.event && running(state.status)} disabled={!q.data?.online} />)}
            </div>
          )}
        </Panel>
      </div>
      <div className="space-y-3">
        {current && state.status !== "idle" && <Leaders state={state} event={current} />}
        <ReplayAlerts state={state} />
        {current && state.status !== "idle" && <AskReplay event={current} />}
      </div>
    </div>
  );
}

function Player({ state, online, clock }: { state: ReplayState; online: boolean; clock: string | null }) {
  const ctl = useMutation({ mutationFn: (a: { action: "pause" | "resume" | "stop" | "speed"; speed?: number }) => api.replayControl(a.action, a.speed) });
  const [label, cls] = STATUS_TEXT[state.status] ?? [state.status, "text-slate-300"];
  const busy = running(state.status);
  return (
    <div className="rounded-xl border border-violet-400/20 bg-gradient-to-r from-violet-500/[0.08] to-sky-500/[0.04] p-4">
      <div className="flex flex-wrap items-start gap-4">
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-2 text-[11px] uppercase tracking-wide text-slate-400">
            <span className={`h-2 w-2 rounded-full ${online ? "bg-emerald-400" : "bg-rose-500"}`} />
            Replayer {online ? "sẵn sàng" : "chưa chạy"} · <span className={cls}>{label}</span>
          </p>
          <p className="mt-1 text-xl font-semibold text-white">{state.name ?? "Chưa phát sự kiện nào"}</p>
          <p className="mt-0.5 text-[13px] tabular-nums text-slate-300">
            {state.clock || clock ? <>Đồng hồ sự kiện: <b className="text-white">{replayLabel(null, state.clock ?? clock)}</b> (giờ VN)</> : "Chọn một sự kiện bên dưới để bắt đầu"}
            {state.stations ? <> · {state.stations} điểm</> : null}
          </p>
          {state.message && <p className={`mt-1 text-xs ${state.status === "error" ? "text-rose-300" : "text-slate-400"}`}>{state.message}</p>}
          {!online && (
            <p className="mt-2 text-xs text-amber-200/90">
              Bật replayer: <code className="rounded bg-black/30 px-1">docker compose up -d --build replayer</code>
            </p>
          )}
        </div>
        <div className="flex flex-col items-end gap-2">
          <div className="flex gap-1.5">
            {state.status === "paused" ? (
              <Btn onClick={() => ctl.mutate({ action: "resume" })} icon="▶" label="Tiếp tục" primary />
            ) : (
              <Btn onClick={() => ctl.mutate({ action: "pause" })} icon="❚❚" label="Tạm dừng" disabled={!busy} />
            )}
            <Btn onClick={() => ctl.mutate({ action: "stop" })} icon="■" label="Dừng" disabled={!busy} />
          </div>
          <div className="flex items-center gap-1" role="radiogroup" aria-label="Tốc độ phát">
            {SPEEDS.map((x) => (
              <button key={x} role="radio" aria-checked={state.speed === x} disabled={!online}
                onClick={() => ctl.mutate({ action: "speed", speed: x })} title={`1 giờ dữ liệu = ${perHour(x)}`}
                className={`rounded px-1.5 py-0.5 text-[11px] tabular-nums ${state.speed === x ? "bg-violet-500/80 text-white" : "text-slate-400 hover:bg-white/10"}`}>
                {speedText(x)}
              </button>
            ))}
          </div>
        </div>
      </div>
      <p className="mt-3 border-t border-white/[0.06] pt-2.5 text-[11.5px] text-slate-500">
        Dữ liệu phát lại chỉ hiển thị trong trang này (biểu đồ, điểm nổi bật, cảnh báo, hỏi AI). Các trang khác luôn là dữ liệu thời gian thực.
      </p>
    </div>
  );
}

function Btn({ onClick, icon, label, disabled, primary }: { onClick: () => void; icon: string; label: string; disabled?: boolean; primary?: boolean }) {
  return (
    <button onClick={onClick} disabled={disabled}
      className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition disabled:opacity-40 ${
        primary ? "bg-violet-500 text-white hover:bg-violet-400" : "border border-white/10 text-slate-200 hover:bg-white/[0.08]"}`}>
      <span className="text-[10px]">{icon}</span>{label}
    </button>
  );
}

function Progress({ state, event }: { state: ReplayState; event: ReplayEvent }) {
  const idx = useStationIndex();
  const metric = METRIC_OF[event.metric] ?? "temperature_2m";
  const meta = METRICS[metric];
  const focus = (state.focus?.length ? state.focus : event.focus_available).slice(0, 6);
  const hours = event.hours + event.warmup_hours + 2;
  const playing = running(state.status);
  const series = useQueries({
    queries: focus.map((sid) => ({
      queryKey: ["replay-series", sid, meta.seriesMetric, state.event],
      queryFn: () => api.timeseries(sid, meta.seriesMetric, "replay", hours),
      refetchInterval: playing ? 5000 : false,
    })),
  });
  const alerts = useQuery({ queryKey: ["replay-alert-count", state.clock?.slice(0, 13)], queryFn: () => api.alerts("replay", "all", 24 * 30), refetchInterval: playing ? 5000 : false });
  const anomalies = useQuery({ queryKey: ["replay-anom", state.clock?.slice(0, 13)], queryFn: () => api.anomalySummary("replay", hours), refetchInterval: playing ? 5000 : false });
  const nAnom = (anomalies.data?.groups ?? []).reduce((a, g) => a + g.n, 0);
  const pct = Math.round(100 * (state.progress ?? 0));
  const start = new Date(event.start).getTime();

  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 44, right: 16, top: 40, bottom: 28 },
    legend: { ...legendBase, top: 0, left: 0 },
    tooltip: {
      ...tooltipBase, trigger: "axis",
      formatter: (ps: unknown) => {
        const arr = ps as { axisValue: number; seriesName: string; color: string; value: [number, number | null] }[];
        if (!arr.length) return "";
        return `<div style="margin-bottom:4px;color:#94a3b8">${fmtFull(arr[0].axisValue)}</div>` +
          arr.map((p) => tipRow(p.color, p.seriesName, `${num(p.value[1], meta.decimals)} ${meta.unit}`)).join("");
      },
    },
    xAxis: { type: "time", ...axisBase, axisLabel: { ...axisBase.axisLabel, formatter: (v: number) => timeAxisLabel(v) }, splitLine: { show: false },
      min: new Date(event.start).getTime() - event.warmup_hours * 3600e3, max: new Date(event.end).getTime() },
    yAxis: { type: "value", scale: true, name: meta.unit, ...axisBase },
    series: focus.map((sid, i) => ({
      type: "line", name: idx[sid]?.name ?? sid, showSymbol: false, smooth: 0.2, lineStyle: { width: 2 }, color: LINE[i % LINE.length],
      data: (series[i]?.data?.points ?? []).map((p) => [new Date(p.t).getTime(), p.v]),
      ...(i === 0 ? { markLine: { silent: true, symbol: "none", lineStyle: { color: "rgba(196,181,253,0.5)", type: "dashed" },
        label: { color: "#c4b5fd", fontSize: 10, formatter: "bắt đầu sự kiện", position: "insideEndTop" }, data: [{ xAxis: start }] } } : {}),
    })),
  }), [series, focus, idx, meta, event, start]);

  return (
    <div className="grid grid-cols-1 gap-3 xl:grid-cols-[260px_1fr]">
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-1">
        <div className="col-span-2 rounded-xl border border-white/[0.07] bg-panel p-4 xl:col-span-1">
          <p className="text-[11px] uppercase tracking-wide text-slate-400">Tiến độ</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums text-white">{pct}%</p>
          <div className="mt-2 h-2 overflow-hidden rounded-full bg-white/[0.06]">
            <div className="h-full rounded-full bg-gradient-to-r from-violet-500 to-sky-400 transition-all" style={{ width: `${pct}%` }} />
          </div>
          <p className="mt-2 text-xs tabular-nums text-slate-400">
            {state.status === "warmup" ? `Khởi động ${event.warmup_hours} giờ trước sự kiện…` : `${state.hours_done ?? 0}/${event.hours} giờ`} · {fmtNumber(state.sent ?? 0, 0)} bản ghi
          </p>
        </div>
        <Kpi label="Bất thường" value={fmtNumber(nAnom, 0)} sub="detector phát hiện" />
        <Kpi label="Cảnh báo" value={fmtNumber(alerts.data?.items.length ?? 0, 0)} sub={`${alerts.data?.items.filter((a) => a.status !== "resolved").length ?? 0} đang mở`} />
      </div>
      <Panel title={`${meta.label} tại các điểm chính`} subtitle="Dữ liệu đã đi qua QC và được ghi vào DB (nguồn Phát lại) · nét đứt: bắt đầu sự kiện" bodyClass="h-[280px]">
        {focus.length ? <EChart option={option} ariaLabel={`Diễn biến ${meta.label} trong sự kiện`} /> : <Empty title="Không có điểm chính có dữ liệu" />}
      </Panel>
    </div>
  );
}

function EventCard({ ev, active, disabled }: { ev: ReplayEvent; active: boolean; disabled: boolean }) {
  const [speed, setSpeed] = useState(ev.speed);
  const start = useMutation({ mutationFn: () => api.replayStart(ev.id, speed) });
  const avail = ev.stations_available;
  const none = avail === 0;
  const minutes = Math.round((ev.hours * 3600) / speed / 60);
  return (
    <div className={`flex flex-col rounded-xl border p-4 ${active ? "border-violet-400/50 bg-violet-500/[0.07]" : "border-white/[0.07] bg-white/[0.02]"}`}>
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <p className="text-[15px] font-semibold text-white">{ev.name}</p>
          <p className="text-xs text-slate-400">{ev.period} · {ev.hours} giờ · biến chính: {METRICS[METRIC_OF[ev.metric] ?? "temperature_2m"].label}</p>
        </div>
        <span className={`shrink-0 rounded px-1.5 py-0.5 text-[11px] ${none ? "bg-rose-500/15 text-rose-200" : "bg-white/[0.06] text-slate-300"}`}
          title="Số điểm đã tải dữ liệu ERA5 cho năm của sự kiện">
          {avail == null ? "?" : avail}/{ev.stations_total ?? "–"} điểm
        </span>
      </div>
      <p className="mt-2 text-[13px] leading-relaxed text-slate-300">{ev.description}</p>
      <ul className="mt-2 space-y-0.5 text-xs text-slate-400">
        {ev.highlights.map((h) => <li key={h} className="flex gap-1.5"><span className="text-violet-300">•</span>{h}</li>)}
      </ul>
      <div className="mt-auto flex flex-wrap items-center gap-2 pt-3">
        <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))} aria-label="Tốc độ phát"
          className="rounded-md border border-white/10 bg-black/30 px-2 py-1 text-xs text-slate-200">
          {SPEEDS.map((x) => <option key={x} value={x}>{speedText(x)} · 1 giờ = {perHour(x)}</option>)}
        </select>
        <span className="text-[11px] text-slate-500">≈ {minutes} phút</span>
        <button disabled={disabled || none || start.isPending} onClick={() => start.mutate()}
          className="ml-auto flex items-center gap-1.5 rounded-lg bg-violet-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-violet-400 disabled:opacity-40"
          title={disabled ? "Replayer chưa chạy" : none ? "Chưa có dữ liệu — chạy scripts/backfill_history.py" : "Xoá dữ liệu phát lại cũ và phát sự kiện này"}>
          <Icon name="replay" size={14} />{active ? "Phát lại từ đầu" : "Phát"}
        </button>
      </div>
      {start.isError && <p className="mt-1 text-xs text-rose-300">{String(start.error)}</p>}
    </div>
  );
}

function ReplayAlerts({ state }: { state: ReplayState }) {
  const tick = useStore((s) => s.alertTick);
  const q = useQuery({ queryKey: ["replay-alerts", tick, state.clock?.slice(0, 13)], queryFn: () => api.alerts("replay", "all", 24 * 30), refetchInterval: running(state.status) ? 5000 : 30_000 });
  const [open, setOpen] = useState<string | null>(null);
  const items = q.data?.items ?? [];
  return (
    <Panel title="Cảnh báo trong lúc phát" subtitle="Bấm một cảnh báo để xem Insight Card do AI viết" bodyClass="max-h-[520px] overflow-auto">
      {!items.length ? <Empty title="Chưa có cảnh báo" hint="Cảnh báo xuất hiện khi dữ liệu phát lại vượt ngưỡng hazard" /> : (
        <ul className="divide-y divide-white/[0.06]">
          {items.map((a) => {
            const sev = SEVERITY[a.severity];
            const st = STATUS[a.status];
            const isOpen = open === a.alert_id;
            return (
              <li key={a.alert_id}>
                <button onClick={() => setOpen(isOpen ? null : a.alert_id)} aria-expanded={isOpen}
                  className="flex w-full items-start gap-2.5 py-2 text-left hover:bg-white/[0.03]">
                  <span className="mt-0.5 rounded-md p-1" style={{ background: sev.bg }}><HazardIcon type={a.hazard_type} size={16} color={sev.color} /></span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] text-slate-100">{a.title}</span>
                    <span className="block text-[11px] text-slate-400">
                      <span style={{ color: sev.color }}>{sev.label}</span> · <span style={{ color: st.color }}>{st.label}</span> · {fmtTime(a.started_at)} · {a.station_ids.length} điểm
                    </span>
                  </span>
                  <span className={`mt-1 text-slate-500 transition ${isOpen ? "rotate-90" : ""}`}>▸</span>
                </button>
                {isOpen && <AlertInsight id={a.alert_id} />}
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}

function AlertInsight({ id }: { id: string }) {
  const tick = useStore((s) => s.alertTick);
  const q = useQuery({ queryKey: ["replay-alert", id, tick], queryFn: () => api.alert(id), refetchInterval: (qq) => (qq.state.data?.insight ? false : 10_000) });
  if (!q.data) return <p className="pb-3 pl-9 text-xs text-slate-500">Đang tải…</p>;
  return <div className="pb-3"><InsightCard alert={q.data} /></div>;
}

/** Điểm nổi bật theo biến chính của sự kiện, tại thời điểm đang phát. */
function Leaders({ state, event }: { state: ReplayState; event: ReplayEvent }) {
  const idx = useStationIndex();
  const metric = METRIC_OF[event.metric] ?? "temperature_2m";
  const meta = METRICS[metric];
  const asc = event.id.startsWith("cold");
  const q = useQuery({ queryKey: ["replay-latest", state.clock], queryFn: () => api.latest("replay"), refetchInterval: running(state.status) ? 5000 : false });
  const rows = (q.data?.items ?? [])
    .map((it) => ({ sid: it.station_id, v: it.metrics[metric] }))
    .filter((r): r is { sid: string; v: number } => typeof r.v === "number")
    .sort((a, b) => (asc ? a.v - b.v : b.v - a.v))
    .slice(0, 8);
  const max = Math.max(...rows.map((r) => Math.abs(r.v)), 1);
  return (
    <Panel title={`${asc ? "Lạnh nhất" : "Cao nhất"} lúc này · ${meta.label}`} subtitle={state.clock ? `Tại ${replayLabel(null, state.clock)} (giờ của sự kiện)` : ""}>
      {!rows.length ? <Empty title="Chưa có số liệu" /> : (
        <ul className="space-y-1.5">
          {rows.map((r, i) => (
            <li key={r.sid} className="grid grid-cols-[18px_1fr_70px] items-center gap-2 text-[13px]">
              <span className="text-right text-[11px] text-slate-500">{i + 1}</span>
              <span className="min-w-0">
                <span className="block truncate text-slate-200">{idx[r.sid]?.name ?? r.sid}</span>
                <span className="mt-0.5 block h-1.5 rounded-full" style={{ width: `${Math.max(6, (100 * Math.abs(r.v)) / max)}%`, background: colorFor(metric, r.v) }} />
              </span>
              <span className="text-right tabular-nums text-slate-100">{fmtNumber(r.v, meta.decimals)} <span className="text-[11px] text-slate-500">{meta.unit}</span></span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

/** Hỏi AI về sự kiện đang phát (nguồn replay: "bây giờ" là giờ của sự kiện). */
function AskReplay({ event }: { event: ReplayEvent }) {
  const [q, setQ] = useState("");
  const [m, setM] = useState<AiMessage | null>(null);
  const status = useQuery({ queryKey: ["ai-status"], queryFn: api.aiStatus, staleTime: 60_000 });
  const suggestions = event.id === "yagi"
    ? ["Nơi nào gió giật mạnh nhất trong bão và cao hơn bình thường bao nhiêu?", "Áp suất ở Hạ Long thay đổi thế nào khi bão đi qua?"]
    : event.metric === "pm2_5" ? ["Ô nhiễm bụi mịn tệ nhất ở đâu và lúc nào?", "PM2.5 Hà Nội so với mức bình thường thế nào?"]
      : ["Nơi nào có nhiệt độ cực đoan nhất trong đợt này?", "Nhiệt độ Hà Nội so với bình thường cùng kỳ ra sao?"];
  const ask = async (text: string) => {
    const question = text.trim();
    if (!question) return;
    setQ("");
    setM(emptyAnswer());
    try {
      await streamAi("/api/ai/chat", { question, history: [], source: "replay" }, (e) => setM((x) => applyEvent(x ?? emptyAnswer(), e)));
    } catch (e) {
      setM((x) => applyEvent(x ?? emptyAnswer(), { type: "error", message: String(e) }));
    }
  };
  const disabled = status.data ? !status.data.enabled : false;
  return (
    <Panel title="Hỏi AI về sự kiện" subtitle="AI tra số liệu của sự kiện đang phát lại">
      {disabled ? <p className="text-xs text-slate-400">Chưa bật AI (thiếu GEMINI_API_KEY).</p> : (
        <>
          {!m && (
            <div className="mb-2 flex flex-col gap-1.5">
              {suggestions.map((s) => (
                <button key={s} onClick={() => void ask(s)} className="rounded-lg border border-white/[0.07] px-2.5 py-1.5 text-left text-xs text-slate-300 hover:bg-white/[0.04]">{s}</button>
              ))}
            </div>
          )}
          {m && <div className="mb-3 text-[13px]"><AiAnswer m={m} /></div>}
          <form onSubmit={(e) => { e.preventDefault(); void ask(q); }} className="flex gap-2">
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Câu hỏi về sự kiện…"
              className="min-w-0 flex-1 rounded-lg border border-white/10 bg-black/30 px-2.5 py-1.5 text-xs text-slate-100 placeholder:text-slate-500" />
            <button type="submit" disabled={!q.trim() || m?.streaming} className="rounded-lg bg-violet-500 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-40">Hỏi</button>
          </form>
        </>
      )}
    </Panel>
  );
}
