// Thông báo nổi khi có cảnh báo mới / leo thang / kết thúc (qua WebSocket).
import { useEffect } from "react";
import { HazardIcon, SEVERITY, STATUS } from "../lib/alerts";
import { REGION_NAME } from "../lib/regions";
import { navigate } from "../lib/router";
import { useStore } from "../store";
import { Icon } from "./Icons";

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  const dismiss = useStore((s) => s.dismissToast);
  useEffect(() => {
    if (!toasts.length) return;
    const t = setTimeout(() => dismiss(toasts[0].id), 9000);
    return () => clearTimeout(t);
  }, [toasts, dismiss]);
  return (
    <div className="pointer-events-none fixed right-4 top-16 z-50 flex w-[360px] flex-col gap-2" aria-live="polite">
      {toasts.map(({ id, alert: a }) => {
        const sev = SEVERITY[a.severity];
        const resolved = a.status === "resolved";
        return (
          <div key={id} className="pointer-events-auto flex gap-3 rounded-xl border border-white/10 bg-ink-900/95 p-3 shadow-2xl backdrop-blur"
            style={{ borderLeft: `3px solid ${resolved ? STATUS.resolved.color : sev.color}` }}>
            <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg" style={{ background: resolved ? "rgba(52,211,153,0.14)" : sev.bg }}>
              <HazardIcon type={a.hazard_type} color={resolved ? STATUS.resolved.color : sev.color} />
            </span>
            <button className="min-w-0 flex-1 text-left" onClick={() => { navigate(`/alerts?id=${a.alert_id}`); dismiss(id); }}>
              <p className="text-[11px] font-semibold uppercase tracking-wide" style={{ color: resolved ? STATUS.resolved.color : sev.color }}>
                {resolved ? "Kết thúc" : a.status === "escalated" ? "Leo thang" : "Cảnh báo mới"} · {REGION_NAME[a.region] ?? a.region}
              </p>
              <p className="truncate text-sm font-medium text-white">{a.title}</p>
              <p className="line-clamp-2 text-xs text-slate-400">{a.summary}</p>
            </button>
            <button onClick={() => dismiss(id)} className="self-start rounded p-1 text-slate-500 hover:bg-white/10 hover:text-white" aria-label="Đóng">
              <Icon name="close" size={14} />
            </button>
          </div>
        );
      })}
    </div>
  );
}
