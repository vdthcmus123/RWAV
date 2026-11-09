// Khối giao diện dùng chung: Panel, Kpi, AqiPill, trạng thái rỗng/lỗi/đang tải.
import type { ReactNode } from "react";
import { aqiLevel, fmtNumber } from "../lib/metrics";
import { Icon } from "./Icons";

export function Panel({ title, subtitle, actions, children, className = "", bodyClass = "" }: {
  title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; bodyClass?: string;
}) {
  return (
    <section className={`flex min-h-0 flex-col rounded-xl border border-white/[0.07] bg-panel shadow-[0_1px_0_rgba(255,255,255,0.03)_inset] ${className}`}>
      {(title || actions) && (
        <header className="flex items-start justify-between gap-3 px-4 pt-3.5">
          <div className="min-w-0">
            {title && <h2 className="truncate text-[13px] font-semibold text-slate-100">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-[11.5px] leading-snug text-slate-400">{subtitle}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-1">{actions}</div>}
        </header>
      )}
      <div className={`min-h-0 flex-1 px-4 pb-3.5 pt-2 ${bodyClass}`}>{children}</div>
    </section>
  );
}

export function Kpi({ label, value, unit, sub, accent }: {
  label: string; value: ReactNode; unit?: string; sub?: ReactNode; accent?: string;
}) {
  return (
    <div className="relative overflow-hidden rounded-xl border border-white/[0.07] bg-panel px-4 py-3">
      {accent && <span className="absolute inset-y-0 left-0 w-[3px]" style={{ background: accent }} />}
      <p className="text-[11px] font-medium uppercase tracking-wide text-slate-400">{label}</p>
      <p className="mt-1 flex items-baseline gap-1 text-[26px] font-semibold leading-none tabular-nums text-white">
        {value}
        {unit && <span className="text-sm font-normal text-slate-400">{unit}</span>}
      </p>
      {sub && <div className="mt-1.5 line-clamp-2 text-[11.5px] leading-snug text-slate-400">{sub}</div>}
    </div>
  );
}

export function AqiPill({ v, size = "md" }: { v: number | null | undefined; size?: "sm" | "md" }) {
  if (typeof v !== "number") return <span className="text-slate-500">–</span>;
  const l = aqiLevel(v);
  const cls = size === "sm" ? "px-1.5 py-0.5 text-[11px]" : "px-2 py-0.5 text-xs";
  return (
    <span className={`inline-flex items-center gap-1 rounded-md font-semibold tabular-nums ${cls}`}
      style={{ background: l.color, color: l.text }} title={`VN_AQI ${v} — ${l.label}`}>
      {fmtNumber(v, 0)} <span className="font-medium opacity-80">{l.label}</span>
    </span>
  );
}

export function Empty({ title, hint, icon = "info" }: { title: string; hint?: ReactNode; icon?: "info" | "alert" }) {
  return (
    <div className="grid h-full min-h-24 place-items-center text-center">
      <div className="max-w-xs">
        <Icon name={icon} size={22} className="mx-auto text-slate-500" />
        <p className="mt-2 text-sm text-slate-300">{title}</p>
        {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
      </div>
    </div>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  const msg = error instanceof Error ? error.message : String(error);
  return <Empty icon="alert" title="Không tải được dữ liệu" hint={msg} />;
}

export function Skeleton({ className = "" }: { className?: string }) {
  return <div className={`animate-pulse rounded-lg bg-white/[0.04] ${className}`} />;
}

export function Segmented<T extends string>({ value, options, onChange, size = "sm", label }: {
  value: T; options: { key: T; label: string; hint?: string }[]; onChange: (v: T) => void; size?: "sm" | "xs"; label?: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-lg border border-white/10 bg-black/20 p-0.5">
      {options.map((o) => (
        <button key={o.key} role="radio" aria-checked={value === o.key} title={o.hint} onClick={() => onChange(o.key)}
          className={`rounded-md transition ${size === "xs" ? "px-2 py-0.5 text-[11px]" : "px-2.5 py-1 text-xs"} ${
            value === o.key ? "bg-sky-500/90 font-medium text-white shadow" : "text-slate-300 hover:bg-white/10"}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}
