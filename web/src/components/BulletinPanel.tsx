// Bản tin AI sáng nay (tuần 11) trên trang Tổng quan: một câu nổi bật, bấm để xem đủ các mục.
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../lib/api";
import { fmtTime } from "../lib/metrics";
import { useStore } from "../store";
import { Icon } from "./Icons";

const SECTIONS: [string, string][] = [
  ["temperature", "Nhiệt độ"], ["rain", "Mưa"], ["air", "Không khí"], ["alerts", "Cảnh báo & bất thường"], ["outlook", "Ngày tới"],
];

export function BulletinPanel() {
  const source = useStore((s) => s.source);
  const tick = useStore((s) => s.alertTick);
  const q = useQuery({ queryKey: ["bulletin", source, tick], queryFn: () => api.bulletin(source), refetchInterval: 10 * 60_000 });
  const [open, setOpen] = useState(false);
  const [asked, setAsked] = useState(false);
  const b = q.data?.bulletin;
  const c = b?.content;

  if (!b || !c) {
    return (
      <div className="flex items-center gap-3 rounded-xl border border-white/[0.07] bg-panel px-4 py-2.5 text-[13px] text-slate-400">
        <Icon name="ai" size={16} />
        <span className="flex-1">Chưa có bản tin hôm nay (tự tạo lúc 6:00).</span>
        <button disabled={asked} onClick={() => { setAsked(true); void api.generateBulletin(source).catch(() => setAsked(false)); }}
          className="rounded-md border border-white/10 px-2.5 py-1 text-xs text-slate-300 hover:bg-white/[0.06] disabled:opacity-50">
          {asked ? "Đang tạo…" : "Tạo bản tin"}
        </button>
      </div>
    );
  }
  return (
    <div className="rounded-xl border border-white/[0.07] bg-panel px-4 py-2.5">
      <button onClick={() => setOpen(!open)} className="flex w-full items-start gap-3 text-left">
        <span className="mt-0.5 text-sky-300"><Icon name="ai" size={16} /></span>
        <span className="min-w-0 flex-1">
          <span className="block text-[11px] uppercase tracking-wide text-slate-500">
            {c.title ?? "Bản tin"} · {b.mode === "llm" ? "AI viết" : "tự động"} · {fmtTime(b.created_at)}{b.verified ? " · ✓ số liệu đã đối chiếu" : ""}
          </span>
          <span className="mt-0.5 block text-[13.5px] leading-snug text-slate-100">{c.headline}</span>
        </span>
        <span className={`mt-1 text-slate-500 transition ${open ? "rotate-90" : ""}`}>▸</span>
      </button>
      {open && (
        <dl className="mt-2.5 grid grid-cols-1 gap-x-6 gap-y-2 border-t border-white/[0.06] pt-2.5 md:grid-cols-2">
          {SECTIONS.map(([k, label]) => (
            <div key={k}>
              <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</dt>
              <dd className="text-[13px] leading-relaxed text-slate-200">{String((c as unknown as Record<string, unknown>)[k] ?? "")}</dd>
            </div>
          ))}
          <div className="md:col-span-2">
            <dt className="text-[11px] font-medium uppercase tracking-wide text-slate-500">Lời khuyên</dt>
            <dd className="text-[13px] leading-relaxed text-slate-200">{c.advice}</dd>
          </div>
        </dl>
      )}
    </div>
  );
}
