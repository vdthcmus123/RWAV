import { useMemo } from "react";
import { AQI_LEVELS, aqiLevel, colorFor, fmtNumber, fmtValue, METRICS } from "../lib/metrics";
import { kpis } from "../lib/state";
import type { Station } from "../lib/types";
import { useStore } from "../store";

/** Hàng KPI góc trên trái bản đồ. */
export function KpiBar({ stations }: { stations: Station[] }) {
  const latest = useStore((s) => s.latest);
  const select = useStore((s) => s.select);
  const names = useMemo(() => Object.fromEntries(stations.map((s) => [s.station_id, s.name])), [stations]);
  const k = kpis(latest, names);
  const aqi = k.worstAqi ? aqiLevel(k.worstAqi.v) : null;
  return (
    <div className="pointer-events-auto grid grid-cols-3 gap-2">
      <Tile label="Điểm có số liệu" value={`${k.reporting}/${stations.length}`}
            sub={k.suspect ? `${k.suspect} điểm có cờ QC` : "QC: không có cảnh báo"} />
      <Tile label="Nóng nhất" value={k.hottest ? fmtValue("temperature_2m", k.hottest.v) : "–"}
            sub={k.hottest?.name} onClick={k.hottest ? () => select(k.hottest!.id) : undefined}
            accent={k.hottest ? colorFor("temperature_2m", k.hottest.v) : undefined} />
      <Tile label="AQI cao nhất" value={k.worstAqi ? fmtNumber(k.worstAqi.v, 0) : "–"}
            sub={k.worstAqi ? `${k.worstAqi.name} · ${aqi!.label}` : "chưa có AQI"}
            onClick={k.worstAqi ? () => select(k.worstAqi!.id) : undefined} accent={aqi?.color} />
    </div>
  );
}

function Tile(props: { label: string; value: string; sub?: string; accent?: string; onClick?: () => void }) {
  const Comp = props.onClick ? "button" : "div";
  return (
    <Comp onClick={props.onClick}
          className="min-w-36 rounded-lg border border-white/10 bg-ink-900/85 px-3 py-2 text-left shadow-lg backdrop-blur transition enabled:hover:border-white/30">
      <div className="text-[11px] uppercase tracking-wide text-slate-400">{props.label}</div>
      <div className="mt-0.5 flex items-center gap-2 text-xl font-semibold text-white tabular-nums">
        {props.accent && <span className="h-2.5 w-2.5 rounded-full" style={{ background: props.accent }} />}
        {props.value}
      </div>
      {props.sub && <div className="truncate text-xs text-slate-400">{props.sub}</div>}
    </Comp>
  );
}

/** Chú giải thang màu của biến đang chọn. */
export function Legend() {
  const metric = useStore((s) => s.metric);
  const m = METRICS[metric];
  if (m.kind === "categorical") {
    return (
      <div className="pointer-events-auto rounded-lg border border-white/10 bg-ink-900/85 p-3 shadow-lg backdrop-blur">
        <div className="mb-1.5 text-xs font-medium text-slate-200">{m.label} (QĐ 1459/QĐ-TCMT)</div>
        <ul className="space-y-1">
          {AQI_LEVELS.map((l) => (
            <li key={l.label} className="flex items-center gap-2 text-xs text-slate-300">
              <span className="h-3 w-5 rounded-sm" style={{ background: l.color }} />
              <span className="w-20">{l.label}</span>
              <span className="tabular-nums text-slate-500">{l.min}–{l.max}</span>
            </li>
          ))}
        </ul>
      </div>
    );
  }
  const lo = m.stops[0][0];
  const hi = m.stops[m.stops.length - 1][0];
  const gradient = m.stops.map(([x, c]) => `${c} ${((x - lo) / (hi - lo)) * 100}%`).join(", ");
  return (
    <div className="pointer-events-auto w-64 rounded-lg border border-white/10 bg-ink-900/85 p-3 shadow-lg backdrop-blur">
      <div className="mb-1.5 text-xs font-medium text-slate-200">
        {m.label} {m.unit && <span className="text-slate-400">({m.unit})</span>}
      </div>
      <div className="h-2.5 rounded-sm" style={{ background: `linear-gradient(to right, ${gradient})` }} />
      <div className="mt-1 flex justify-between text-[11px] tabular-nums text-slate-400">
        <span>≤ {fmtNumber(lo, 0)}</span>
        <span>{fmtNumber((lo + hi) / 2, 0)}</span>
        <span>≥ {fmtNumber(hi, 0)}</span>
      </div>
      <div className="mt-1.5 flex items-center gap-1.5 text-[11px] text-slate-500">
        <span className="h-2 w-2 rounded-full bg-[#6b7280]" /> chưa có số liệu
      </div>
    </div>
  );
}
