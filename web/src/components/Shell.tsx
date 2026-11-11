import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../lib/api";
import { useNow, useStations } from "../lib/hooks";
import { ago, fmtNumber } from "../lib/metrics";
import { href, useRoute } from "../lib/router";
import type { ReplayState, Source } from "../lib/types";
import { useStore } from "../store";
import { Icon, type IconName } from "./Icons";
import { ErrorBoundary } from "./ErrorBoundary";
import { ExplainDrawer } from "./ExplainDrawer";
import { Toasts } from "./Toasts";
import { Segmented } from "./ui";

export interface NavItem {
  path: string;
  label: string;
  icon: IconName;
  title: string;
  desc: string;
  group: "Theo dõi" | "Thông minh" | "Vận hành";
  soon?: string;
}

export const NAV: NavItem[] = [
  { path: "/", label: "Tổng quan", icon: "dashboard", group: "Theo dõi", title: "Tổng quan", desc: "Bản đồ 34 tỉnh/thành và tình hình thời tiết – không khí toàn quốc" },
  { path: "/analysis", label: "Phân tích", icon: "analysis", group: "Theo dõi", title: "Phân tích hiện trạng", desc: "Phân bố theo vùng, theo miền, gió, nhiệt – ẩm và mưa của số liệu mới nhất" },
  { path: "/station", label: "Địa điểm", icon: "pin", group: "Theo dõi", title: "Chi tiết địa điểm", desc: "Chuỗi thời gian so với khí hậu nền (1995–2024)" },
  { path: "/compare", label: "So sánh", icon: "compare", group: "Theo dõi", title: "So sánh địa điểm", desc: "Đặt nhiều điểm cạnh nhau trên cùng một biến" },
  { path: "/forecast", label: "Dự báo", icon: "forecast", group: "Theo dõi", title: "Dự báo 7 ngày", desc: "Thời tiết và VN_AQI dự báo theo giờ (Open-Meteo, CAMS)" },
  { path: "/anomalies", label: "Bất thường", icon: "anomaly", group: "Thông minh", title: "Anomaly Explorer", desc: "Bất thường so với khí hậu nền theo vị trí – mùa – giờ (D1–D8, ensemble) và bảng đánh giá detector" },
  { path: "/alerts", label: "Cảnh báo", icon: "alert", group: "Thông minh", title: "Cảnh báo", desc: "Cảnh báo nguy hiểm theo ngưỡng chính thức, vòng đời Mở → Leo thang → Kết thúc" },
  { path: "/analyst", label: "AI Analyst", icon: "ai", group: "Thông minh", title: "AI Analyst", desc: "Hỏi đáp tiếng Việt trên dữ liệu live, mọi con số có bằng chứng" },
  { path: "/replay", label: "Replay & Giả lập", icon: "replay", group: "Thông minh", title: "Phát lại & Giả lập", desc: "Phát lại sự kiện thời tiết lịch sử qua toàn bộ pipeline và bơm bất thường có nhãn" },
  { path: "/system", label: "Hệ thống", icon: "system", group: "Vận hành", title: "Sức khoẻ hệ thống", desc: "Thông lượng Kafka, consumer lag, độ trễ end-to-end, trạng thái service và AI" },
];

export function activeNav(path: string): NavItem {
  const first = "/" + (path.split("/")[1] ?? "");
  return NAV.find((n) => n.path === first) ?? NAV[0];
}

function Logo({ size = 40 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden className="shrink-0 drop-shadow-[0_4px_12px_rgba(56,189,248,0.25)]">
      <defs>
        <linearGradient id="rwav-bg" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#0ea5e9" />
          <stop offset="1" stopColor="#4f46e5" />
        </linearGradient>
        <linearGradient id="rwav-sun" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fde68a" />
          <stop offset="1" stopColor="#f59e0b" />
        </linearGradient>
      </defs>
      <rect width="40" height="40" rx="11" fill="url(#rwav-bg)" />
      <rect x="0.5" y="0.5" width="39" height="39" rx="10.5" fill="none" stroke="#ffffff" strokeOpacity="0.18" />
      <circle cx="27.5" cy="12.5" r="5" fill="url(#rwav-sun)" />
      <path d="M7 21.5c3.2-3.6 6.4-3.6 9.6 0s6.4 3.6 9.6 0 4.8-2.7 6.8-1.3" stroke="#fff" strokeWidth="2.6" fill="none" strokeLinecap="round" />
      <path d="M7 28.5c3.2-3.6 6.4-3.6 9.6 0s6.4 3.6 9.6 0 4.8-2.7 6.8-1.3" stroke="#fff" strokeOpacity="0.55" strokeWidth="2.6" fill="none" strokeLinecap="round" />
    </svg>
  );
}

function StatusCard({ collapsed }: { collapsed: boolean }) {
  const { ws, lastMessageAt, source, latest } = useStore();
  const { data: stations } = useStations();
  useNow(1000);
  const reporting = Object.keys(latest).length;
  const dot = ws === "open" ? "bg-emerald-400" : ws === "connecting" ? "bg-amber-400" : "bg-rose-500";
  const text = ws === "open" ? "Đang nhận realtime" : ws === "connecting" ? "Đang kết nối…" : "Mất kết nối";
  const pulse = (
    <span className="relative flex h-2.5 w-2.5 shrink-0">
      {ws === "open" && <span className={`absolute inset-0 animate-ping rounded-full ${dot} opacity-60`} />}
      <span className={`relative h-2.5 w-2.5 rounded-full ${dot}`} />
    </span>
  );
  if (collapsed) return <div className="grid place-items-center py-3" title={text}>{pulse}</div>;
  return (
    <div className="rounded-xl border border-white/[0.07] bg-white/[0.03] p-3">
      <p className="flex items-center gap-2 text-[12.5px] font-medium text-slate-100">{pulse}{text}</p>
      <dl className="mt-2.5 grid grid-cols-2 gap-y-1.5 text-[11.5px]">
        <dt className="text-slate-500">Nguồn</dt><dd className="text-right text-slate-300">{source === "simulator" ? "Giả lập" : source === "replay" ? "Phát lại" : "Open-Meteo"}</dd>
        <dt className="text-slate-500">Điểm có số liệu</dt><dd className="text-right tabular-nums text-slate-300">{reporting}/{stations?.length ?? "–"}</dd>
        <dt className="text-slate-500">Bản tin cuối</dt><dd className="text-right text-slate-300">{lastMessageAt ? ago(new Date(lastMessageAt).toISOString(), Date.now()) : "–"}</dd>
      </dl>
    </div>
  );
}

function Sidebar() {
  const { path } = useRoute();
  const collapsed = useStore((s) => s.sidebarCollapsed);
  const toggle = useStore((s) => s.toggleSidebar);
  const cur = activeNav(path);
  const source = useStore((s) => s.source);
  const sum = useQuery({ queryKey: ["anomaly-summary", source], queryFn: () => api.anomalySummary(source, 24), refetchInterval: 60_000, retry: 0 });
  const anomalyCount = (sum.data?.groups ?? []).reduce((a, g) => a + g.n, 0);
  const alertTick = useStore((s) => s.alertTick);
  const act = useQuery({ queryKey: ["alerts", source, "active", alertTick], queryFn: () => api.alerts(source, "active"), refetchInterval: 60_000, retry: 0 });
  const alertCount = act.data?.items.length ?? 0;
  const groups = ["Theo dõi", "Thông minh", "Vận hành"] as const;
  return (
    <aside className={`flex shrink-0 flex-col border-r border-white/[0.06] bg-gradient-to-b from-ink-900 to-ink-950 transition-[width] ${collapsed ? "w-[72px]" : "w-[248px]"}`}>
      <a href={href("/")} className={`flex h-[76px] items-center gap-3 border-b border-white/[0.06] ${collapsed ? "justify-center" : "px-5"}`}>
        <Logo size={collapsed ? 38 : 42} />
        {!collapsed && (
          <div className="leading-tight">
            <p className="bg-gradient-to-r from-white to-sky-200 bg-clip-text text-[22px] font-extrabold tracking-tight text-transparent">RWAV</p>
            <p className="whitespace-nowrap text-[11.5px] text-slate-400">Thời tiết · Không khí Việt Nam</p>
          </div>
        )}
      </a>
      <nav className="flex flex-1 flex-col gap-5 overflow-y-auto px-3 py-5" aria-label="Điều hướng">
        {groups.map((g) => (
          <div key={g}>
            {!collapsed && <p className="mb-1.5 px-3 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-slate-500">{g}</p>}
            {collapsed && g !== "Theo dõi" && <div className="mx-3 mb-2 border-t border-white/[0.06]" />}
            <div className="space-y-1">
              {NAV.filter((n) => n.group === g).map((n) => {
                const on = n === cur;
                return (
                  <a key={n.path} href={href(n.path)} title={collapsed ? n.label : undefined}
                    className={`group relative flex items-center gap-3 rounded-lg py-2.5 text-[14px] transition ${collapsed ? "justify-center px-0" : "px-3"} ${
                      on ? "bg-sky-500/15 font-medium text-sky-100" : "text-slate-300 hover:bg-white/[0.05] hover:text-white"}`}>
                    {on && <span className="absolute inset-y-2 left-0 w-[3px] rounded-r bg-sky-400" />}
                    <Icon name={n.icon} size={20} className={on ? "text-sky-300" : "text-slate-400 group-hover:text-slate-200"} />
                    {!collapsed && <span className="flex-1 truncate">{n.label}</span>}
                    {!collapsed && n.path === "/alerts" && alertCount > 0 && (
                      <span className="rounded-full bg-orange-500/25 px-1.5 py-px text-[10.5px] font-semibold tabular-nums text-orange-200"
                        title="Cảnh báo đang mở">{alertCount}</span>
                    )}
                    {!collapsed && n.path === "/anomalies" && anomalyCount > 0 && (
                      <span className="rounded-full bg-rose-500/20 px-1.5 py-px text-[10.5px] font-semibold tabular-nums text-rose-200"
                        title="Số sự kiện bất thường trong 24 giờ qua">{anomalyCount > 99 ? "99+" : anomalyCount}</span>
                    )}
                    {!collapsed && n.soon && (
                      <span className="rounded bg-white/[0.06] px-1.5 py-px text-[10px] text-slate-400" title={`Hoàn thiện ở tuần ${n.soon.slice(1)}`}>{n.soon}</span>
                    )}
                  </a>
                );
              })}
            </div>
          </div>
        ))}
      </nav>
      <div className="space-y-2 border-t border-white/[0.06] p-3">
        <StatusCard collapsed={collapsed} />
        <button onClick={toggle} className="flex w-full items-center justify-center gap-2 rounded-lg py-2 text-xs text-slate-500 hover:bg-white/[0.05] hover:text-slate-200"
          aria-label={collapsed ? "Mở rộng thanh bên" : "Thu gọn thanh bên"}>
          <Icon name="chevron" size={16} className={collapsed ? "rotate-180" : ""} />{!collapsed && "Thu gọn"}
        </button>
      </div>
    </aside>
  );
}

const SOURCES: { key: Source; label: string; hint: string }[] = [
  { key: "open_meteo", label: "Dữ liệu thật", hint: "Open-Meteo, cập nhật 15–60 phút" },
  { key: "simulator", label: "Giả lập", hint: "Simulator, mỗi 10 giây (docker compose --profile sim up -d simulator)" },
  { key: "replay", label: "Phát lại", hint: "Sự kiện lịch sử phát lại qua pipeline (trang Phát lại & Giả lập)" },
];

const clock = new Intl.DateTimeFormat("vi-VN", {
  timeZone: "Asia/Ho_Chi_Minh", weekday: "long", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
});

const replayFmt = new Intl.DateTimeFormat("vi-VN", {
  timeZone: "Asia/Ho_Chi_Minh", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
});
const REPLAY_STATUS: Record<string, string> = {
  idle: "chưa phát", loading: "đang chuẩn bị", warmup: "khởi động", playing: "đang phát", paused: "tạm dừng",
  finished: "đã phát xong", stopped: "đã dừng", error: "lỗi",
};

export function replayLabel(r: ReplayState | null, clock: string | null): string {
  const t = r?.clock ?? clock;
  if (!t) return "chưa có dữ liệu phát lại";
  return `${r?.name ? r.name + " · " : ""}${replayFmt.format(new Date(t))}`;
}

/** Khi xem nguồn "Phát lại": theo dõi đồng hồ của sự kiện để "x phút trước", "24 giờ qua" tính theo nó. */
function ReplayPill() {
  const source = useStore((s) => s.source);
  const replay = useStore((s) => s.replay);
  const setReplay = useStore((s) => s.setReplay);
  const q = useQuery({ queryKey: ["replay-status"], queryFn: api.replay, refetchInterval: source === "replay" ? 10_000 : false, enabled: source === "replay" });
  useEffect(() => {
    if (q.data) setReplay(q.data.state, q.data.clock);
  }, [q.data, setReplay]);
  if (source !== "replay") return null;
  const st = replay?.status ?? "idle";
  const live = st === "playing" || st === "warmup";
  return (
    <a href={href("/replay")} title="Đang xem dữ liệu phát lại — bấm để điều khiển"
      className="hidden items-center gap-2 rounded-lg border border-violet-400/30 bg-violet-500/10 px-2.5 py-1 text-xs text-violet-100 hover:bg-violet-500/20 md:flex">
      <span className={`h-2 w-2 rounded-full ${live ? "animate-pulse bg-violet-300" : "bg-violet-400/50"}`} />
      <span className="max-w-[320px] truncate tabular-nums">{replayLabel(replay, q.data?.clock ?? null)}</span>
      <span className="text-violet-300/80">· {REPLAY_STATUS[st] ?? st}{live && replay?.speed ? ` ×${fmtNumber(replay.speed, 0)}` : ""}</span>
    </a>
  );
}

function Topbar() {
  const { path } = useRoute();
  const nav = activeNav(path);
  const { source, setSource } = useStore();
  useNow(1000);
  const now = Date.now();
  return (
    <header className="flex h-14 shrink-0 items-center gap-4 border-b border-white/[0.06] bg-ink-950/80 px-5 backdrop-blur">
      <div className="min-w-0">
        <h1 className="truncate text-[15px] font-semibold text-white">{nav.title}</h1>
        <p className="truncate text-[11.5px] text-slate-400">{nav.desc}</p>
      </div>
      <div className="ml-auto flex items-center gap-4">
        <ReplayPill />
        <Segmented label="Nguồn dữ liệu" value={source} onChange={setSource} options={SOURCES} />
        <span className="hidden text-xs tabular-nums text-slate-400 lg:inline">{clock.format(now)}</span>
      </div>
    </header>
  );
}

/** Mất WebSocket quá 8 giây -> dải báo rõ ràng (vẫn tự kết nối lại); API không trả lời -> báo luôn. */
function ConnectionBanner() {
  const ws = useStore((s) => s.ws);
  const [since, setSince] = useState<number | null>(null);
  useNow(2000);
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000, retry: 0 });
  useEffect(() => {
    setSince(ws === "open" ? null : (s) => s ?? Date.now());
  }, [ws]);
  const wsDown = since !== null && Date.now() - since > 8000;
  const apiDown = health.isError;
  if (!wsDown && !apiDown) return null;
  return (
    <div role="status" className="flex items-center gap-2 border-b border-amber-400/20 bg-amber-500/10 px-5 py-1.5 text-xs text-amber-100">
      <span className="h-2 w-2 animate-pulse rounded-full bg-amber-400" />
      {apiDown
        ? "Không kết nối được API — kiểm tra docker compose ps (service api). Trang sẽ tự thử lại."
        : "Mất kết nối realtime — đang tự kết nối lại; số liệu trên trang có thể chưa mới nhất."}
    </div>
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
        <ConnectionBanner />
        <main ref={main} className="min-h-0 flex-1 overflow-auto">
          <ErrorBoundary resetKey={path}>
            <div key={path.split("/")[1] ?? ""} className="rwav-page h-full">{children}</div>
          </ErrorBoundary>
        </main>
        <Toasts />
        <ExplainDrawer />
      </div>
    </div>
  );
}
