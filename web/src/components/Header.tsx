import { ago, METRIC_ORDER, METRICS } from "../lib/metrics";
import type { Source } from "../lib/types";
import { useStore } from "../store";

const SOURCES: { key: Source; label: string; hint: string }[] = [
  { key: "open_meteo", label: "Dữ liệu thật", hint: "Open-Meteo, cập nhật 15–60 phút" },
  { key: "simulator", label: "Giả lập", hint: "Simulator, mỗi 10 giây" },
];

export function Header() {
  const { source, setSource, metric, setMetric, ws, lastMessageAt, messages } = useStore();
  const dot = ws === "open" ? "bg-emerald-400" : ws === "connecting" ? "bg-amber-400" : "bg-rose-500";
  const wsText = ws === "open" ? "Đang kết nối realtime" : ws === "connecting" ? "Đang kết nối…" : "Mất kết nối";
  return (
    <header className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-white/10 bg-ink-900/95 px-4 py-2.5 backdrop-blur">
      <div className="flex items-baseline gap-2">
        <span className="text-lg font-semibold tracking-tight text-white">RWAV</span>
        <span className="hidden text-sm text-slate-400 sm:inline">Thời tiết & không khí Việt Nam · thời gian thực</span>
      </div>

      <nav aria-label="Chọn biến hiển thị" className="flex flex-wrap gap-1">
        {METRIC_ORDER.map((m) => (
          <button
            key={m}
            onClick={() => setMetric(m)}
            aria-pressed={metric === m}
            className={`rounded-md px-2.5 py-1 text-sm transition ${
              metric === m ? "bg-white text-ink-900 font-medium" : "text-slate-300 hover:bg-white/10"
            }`}
          >
            {METRICS[m].short}
          </button>
        ))}
      </nav>

      <div className="ml-auto flex items-center gap-4">
        <div role="radiogroup" aria-label="Nguồn dữ liệu" className="flex rounded-md border border-white/15 p-0.5">
          {SOURCES.map((s) => (
            <button
              key={s.key}
              role="radio"
              aria-checked={source === s.key}
              title={s.hint}
              onClick={() => setSource(s.key)}
              className={`rounded px-2.5 py-1 text-xs transition ${
                source === s.key ? "bg-sky-500/90 text-white" : "text-slate-300 hover:bg-white/10"
              }`}
            >
              {s.label}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-300" title={`${messages} message từ khi mở trang`}>
          <span className={`h-2 w-2 rounded-full ${dot} ${ws === "open" ? "animate-pulse" : ""}`} />
          <span>{wsText}</span>
          {lastMessageAt && (
            <span className="text-slate-500">· {ago(new Date(lastMessageAt).toISOString())}</span>
          )}
        </div>
      </div>
    </header>
  );
}
