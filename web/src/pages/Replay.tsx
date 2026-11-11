// Phát lại & Giả lập (tuần 12): chọn sự kiện lịch sử, điều khiển replayer, theo dõi diễn biến; bơm bất thường vào simulator.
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
import { useStationIndex, useStations } from "../lib/hooks";
import { ago, fmtNumber, fmtTime, METRICS, type MetricKey } from "../lib/metrics";
import { navigate } from "../lib/router";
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
        <Player state={state} event={current} online={q.data?.online ?? false} clock={q.data?.clock ?? null} />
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
        <ReplayAlerts state={state} />
        <SimulatorPanel />
      </div>
    </div>
  );
}

function Player({ state, event, online, clock }: { state: ReplayState; event: ReplayEvent | null; online: boolean; clock: string | null }) {
  const setSource = useStore((s) => s.setSource);
  const ctl = useMutation({ mutationFn: (a: { action: "pause" | "resume" | "stop" | "speed"; speed?: number }) => api.replayControl(a.action, a.speed) });
  const [label, cls] = STATUS_TEXT[state.status] ?? [state.status, "text-slate-300"];
  const go = (path: string) => {
    setSource("replay");
    navigate(path);
  };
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
      {event && (
        <div className="mt-3 flex flex-wrap gap-2 border-t border-white/[0.06] pt-3 text-xs">
          <button onClick={() => go("/")} className="rounded-md bg-white/[0.06] px-2.5 py-1 text-slate-200 hover:bg-white/10">Xem trên bản đồ →</button>
          <button onClick={() => go("/alerts")} className="rounded-md bg-white/[0.06] px-2.5 py-1 text-slate-200 hover:bg-white/10">Cảnh báo →</button>
          <button onClick={() => go("/anomalies")} className="rounded-md bg-white/[0.06] px-2.5 py-1 text-slate-200 hover:bg-white/10">Bất thường →</button>
          <button onClick={() => go("/analyst")} className="rounded-md bg-white/[0.06] px-2.5 py-1 text-slate-200 hover:bg-white/10">Hỏi AI về sự kiện →</button>
          <span className="ml-auto self-center text-slate-500">Các trang sẽ chuyển sang nguồn “Phát lại”</span>
        </div>
      )}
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
  const setSource = useStore((s) => s.setSource);
  const items = q.data?.items ?? [];
  return (
    <Panel title="Cảnh báo trong lúc phát" subtitle="alert-manager mở · leo thang · kết thúc theo đúng luật như dữ liệu thật" bodyClass="max-h-[460px] overflow-auto">
      {!items.length ? <Empty title="Chưa có cảnh báo" hint="Cảnh báo xuất hiện khi dữ liệu phát lại vượt ngưỡng hazard" /> : (
        <ul className="divide-y divide-white/[0.06]">
          {items.map((a) => {
            const sev = SEVERITY[a.severity];
            const st = STATUS[a.status];
            return (
              <li key={a.alert_id}>
                <button onClick={() => { setSource("replay"); navigate(`/alerts?id=${a.alert_id}`); }} className="flex w-full items-start gap-2.5 py-2 text-left hover:bg-white/[0.03]">
                  <span className="mt-0.5 rounded-md p-1" style={{ background: sev.bg }}><HazardIcon type={a.hazard_type} size={16} color={sev.color} /></span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] text-slate-100">{a.title}</span>
                    <span className="block text-[11px] text-slate-400">
                      <span style={{ color: sev.color }}>{sev.label}</span> · <span style={{ color: st.color }}>{st.label}</span> · {fmtTime(a.started_at)} · {a.station_ids.length} điểm
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}

const SIM_METRICS: [string, string][] = [["temperature_2m", "Nhiệt độ"], ["relative_humidity_2m", "Độ ẩm"], ["surface_pressure", "Áp suất"], ["wind_gusts_10m", "Gió giật"], ["pm2_5", "PM2.5"]];
const SIM_TYPES: [string, string, string][] = [
  ["spike", "Đột biến", "±6σ ở 1 bản ghi"], ["level_shift", "Dịch mức", "+4σ trong 60 phút"], ["drift", "Trôi dần", "0 → 5σ trong 2 giờ"],
  ["stuck", "Kẹt số", "giữ nguyên 7 giờ"], ["persistent", "Kéo dài", "+2,5σ trong 7 giờ (D8)"],
];

function SimulatorPanel() {
  const sum = useQuery({ queryKey: ["summary"], queryFn: api.summary, refetchInterval: 15_000 });
  const sim = sum.data?.sources.find((s) => s.source === "simulator");
  const { data: stations } = useStations();
  const [f, setF] = useState({ station_id: "VN-HN-001", metric: "temperature_2m", anomaly_type: "spike", magnitude: "" });
  const inject = useMutation({
    mutationFn: () => api.simInject({ station_id: f.station_id, metric: f.metric, anomaly_type: f.anomaly_type, magnitude: f.magnitude === "" ? null : Number(f.magnitude.replace(",", ".")) }),
  });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const sel = "w-full rounded-md border border-white/10 bg-black/30 px-2 py-1.5 text-xs text-slate-200";
  return (
    <Panel title="Simulator — bơm bất thường có nhãn" subtitle="Nhãn ghi vào injected_anomalies để đối chiếu với sự kiện detector phát ra">
      <p className="text-[13px] text-slate-300">
        {sim ? <span className="text-emerald-300">● Đang chạy · {sim.stations} điểm · {ago(sim.latest, Date.now())}</span>
          : <span className="text-slate-400">○ Không chạy — <code className="text-slate-300">docker compose --profile sim up -d simulator</code></span>}
      </p>
      <div className="mt-3 grid grid-cols-2 gap-2">
        <label className="col-span-2 text-[11px] text-slate-400">Điểm
          <select className={sel} value={f.station_id} onChange={set("station_id")}>
            {(stations ?? []).map((s) => <option key={s.station_id} value={s.station_id}>{s.name} ({s.station_id})</option>)}
          </select>
        </label>
        <label className="text-[11px] text-slate-400">Biến
          <select className={sel} value={f.metric} onChange={set("metric")}>{SIM_METRICS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        </label>
        <label className="text-[11px] text-slate-400">Độ lớn (σ, để trống = mặc định)
          <input className={sel} value={f.magnitude} onChange={set("magnitude")} placeholder="VD 6 hoặc -5" inputMode="decimal" />
        </label>
        <div className="col-span-2 grid grid-cols-1 gap-1" role="radiogroup" aria-label="Loại bất thường">
          {SIM_TYPES.map(([k, l, d]) => (
            <label key={k} className={`flex cursor-pointer items-center gap-2 rounded-md px-2 py-1 text-xs ${f.anomaly_type === k ? "bg-sky-500/15 text-sky-100" : "text-slate-300 hover:bg-white/[0.04]"}`}>
              <input type="radio" name="atype" value={k} checked={f.anomaly_type === k} onChange={set("anomaly_type")} className="accent-sky-400" />
              <span className="w-20 font-medium">{l}</span><span className="text-slate-500">{d}</span>
            </label>
          ))}
        </div>
      </div>
      <div className="mt-3 flex items-center gap-2">
        <button onClick={() => inject.mutate()} disabled={!sim || inject.isPending}
          className="rounded-lg bg-sky-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-400 disabled:opacity-40">Bơm</button>
        {inject.isSuccess && <span className="text-xs text-emerald-300">Đã gửi — xem trang Bất thường (nguồn Giả lập) sau 10–60 giây</span>}
        {inject.isError && <span className="text-xs text-rose-300">{String(inject.error)}</span>}
      </div>
    </Panel>
  );
}
