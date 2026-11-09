import { useEffect, useRef, type ReactNode } from "react";
import { useNow } from "../lib/hooks";
import { ago } from "../lib/metrics";
import { href, useRoute } from "../lib/router";
import type { Source } from "../lib/types";
import { useStore } from "../store";
import { Icon, type IconName } from "./Icons";
import { Segmented } from "./ui";

export interface NavItem {
  path: string;
  label: string;
  icon: IconName;
  title: string;
  desc: string;
  soon?: string;
}

export const NAV: NavItem[] = [
  { path: "/", label: "Tổng quan", icon: "dashboard", title: "Tổng quan", desc: "Bản đồ 34 tỉnh/thành và tình hình thời tiết – không khí toàn quốc" },
  { path: "/station", label: "Địa điểm", icon: "pin", title: "Chi tiết địa điểm", desc: "Chuỗi thời gian so với khí hậu nền (1995–2024)" },
  { path: "/compare", label: "So sánh", icon: "compare", title: "So sánh địa điểm", desc: "Đặt nhiều điểm cạnh nhau trên cùng một biến" },
  { path: "/forecast", label: "Dự báo", icon: "forecast", title: "Dự báo 7 ngày", desc: "Thời tiết và VN_AQI dự báo theo giờ (Open-Meteo, CAMS)" },
  { path: "/anomalies", label: "Bất thường", icon: "anomaly", title: "Anomaly Explorer", desc: "Bất thường so với khí hậu nền theo vị trí – mùa – giờ", soon: "T7" },
  { path: "/alerts", label: "Cảnh báo", icon: "alert", title: "Cảnh báo", desc: "Cảnh báo nguy hiểm có vòng đời Open → Escalated → Resolved", soon: "T8" },
  { path: "/analyst", label: "AI Analyst", icon: "ai", title: "AI Analyst", desc: "Hỏi đáp tiếng Việt trên dữ liệu live, mọi con số có bằng chứng", soon: "T10" },
  { path: "/replay", label: "Replay & Giả lập", icon: "replay", title: "Replay & Simulator", desc: "Phát lại sự kiện lịch sử và bơm bất thường có nhãn", soon: "T12" },
  { path: "/system", label: "Hệ thống", icon: "system", title: "Sức khoẻ hệ thống", desc: "Trạng thái pipeline Kafka → QC → TimescaleDB → API" },
];

export function activeNav(path: string): NavItem {
  const first = "/" + (path.split("/")[1] ?? "");
  return NAV.find((n) => n.path === first) ?? NAV[0];
}

function Sidebar() {
  const { path } = useRoute();
  const collapsed = useStore((s) => s.sidebarCollapsed);
  const toggle = useStore((s) => s.toggleSidebar);
  const cur = activeNav(path);
  return (
    <aside className={`flex shrink-0 flex-col border-r border-white/[0.06] bg-ink-900/80 transition-[width] ${collapsed ? "w-[60px]" : "w-[212px]"}`}>
      <a href={href("/")} className="flex h-14 items-center gap-2.5 px-4">
        <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden>
          <rect width="32" height="32" rx="8" fill="#0f2a4a" />
          <path d="M9 22c3-8 6-12 9-12s4 3 6 3" stroke="#3987e5" strokeWidth="2.4" fill="none" strokeLinecap="round" />
          <circle cx="11" cy="11" r="3" fill="#f2b14c" />
        </svg>
        {!collapsed && (
          <div className="leading-tight">
            <p className="text-[15px] font-bold tracking-tight text-white">RWAV</p>
            <p className="text-[10.5px] text-slate-400">Weather & Air · Việt Nam</p>
          </div>
        )}
      </a>
      <nav className="flex-1 space-y-0.5 px-2 py-2" aria-label="Điều hướng">
        {NAV.map((n, i) => {
          const on = n === cur;
          return (
            <div key={n.path}>
              {i === 4 && <div className="mx-2 my-2 border-t border-white/[0.06]" />}
              {i === 8 && <div className="mx-2 my-2 border-t border-white/[0.06]" />}
              <a href={href(n.path)} title={collapsed ? n.label : undefined}
                className={`group flex items-center gap-3 rounded-lg px-2.5 py-2 text-[13px] transition ${
                  on ? "bg-sky-500/15 font-medium text-sky-200" : "text-slate-300 hover:bg-white/[0.05] hover:text-white"}`}>
                <Icon name={n.icon} className={on ? "text-sky-300" : "text-slate-400 group-hover:text-slate-200"} />
                {!collapsed && <span className="flex-1 truncate">{n.label}</span>}
                {!collapsed && n.soon && (
                  <span className="rounded bg-white/[0.06] px-1.5 py-px text-[10px] text-slate-400" title={`Hoàn thiện ở tuần ${n.soon.slice(1)}`}>
                    {n.soon}
                  </span>
                )}
              </a>
            </div>
          );
        })}
      </nav>
      <button onClick={toggle} className="m-2 flex items-center justify-center rounded-lg py-2 text-slate-500 hover:bg-white/[0.05] hover:text-slate-200"
        aria-label={collapsed ? "Mở rộng thanh bên" : "Thu gọn thanh bên"}>
        <Icon name="chevron" className={collapsed ? "rotate-180" : ""} />
      </button>
    </aside>
  );
}

const SOURCES: { key: Source; label: string; hint: string }[] = [
  { key: "open_meteo", label: "Dữ liệu thật", hint: "Open-Meteo, cập nhật 15–60 phút" },
  { key: "simulator", label: "Giả lập", hint: "Simulator, mỗi 10 giây (docker compose --profile sim up -d simulator)" },
];

const clock = new Intl.DateTimeFormat("vi-VN", {
  timeZone: "Asia/Ho_Chi_Minh", weekday: "long", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
});

function Topbar() {
  const { path } = useRoute();
  const nav = activeNav(path);
  const { source, setSource, ws, lastMessageAt, messages } = useStore();
  const now = useNow(1000);
  const dot = ws === "open" ? "bg-emerald-400" : ws === "connecting" ? "bg-amber-400" : "bg-rose-500";
  const wsText = ws === "open" ? "Realtime" : ws === "connecting" ? "Đang kết nối…" : "Mất kết nối";
  return (
    <header className="flex h-14 shrink-0 items-center gap-4 border-b border-white/[0.06] bg-ink-950/80 px-5 backdrop-blur">
      <div className="min-w-0">
        <h1 className="truncate text-[15px] font-semibold text-white">{nav.title}</h1>
        <p className="truncate text-[11.5px] text-slate-400">{nav.desc}</p>
      </div>
      <div className="ml-auto flex items-center gap-4">
        <Segmented label="Nguồn dữ liệu" value={source} onChange={setSource} options={SOURCES} />
        <div className="hidden items-center gap-2 text-xs text-slate-300 md:flex" title={`${messages} bản tin realtime từ khi mở trang`}>
          <span className="relative flex h-2 w-2">
            {ws === "open" && <span className={`absolute inset-0 animate-ping rounded-full ${dot} opacity-60`} />}
            <span className={`relative h-2 w-2 rounded-full ${dot}`} />
          </span>
          <span>{wsText}</span>
          {lastMessageAt && <span className="text-slate-500">· {ago(new Date(lastMessageAt).toISOString(), now)}</span>}
        </div>
        <span className="hidden text-xs tabular-nums text-slate-400 lg:inline">{clock.format(now)}</span>
      </div>
    </header>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const { path } = useRoute();
  const main = useRef<HTMLElement>(null);
  useEffect(() => {
    main.current?.scrollTo({ top: 0 });
  }, [path]);
  return (
    <div className="flex h-dvh bg-ink-950 text-slate-100">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar />
        <main ref={main} className="min-h-0 flex-1 overflow-auto">{children}</main>
      </div>
    </div>
  );
}
