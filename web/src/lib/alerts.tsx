// Nhãn, màu và biểu tượng cho cảnh báo (tuần 8). Màu mức độ là bảng "status" dành riêng — luôn đi kèm chữ + biểu tượng.
import { nowMs } from "./metrics";
import type { AlertStatus, HazardType, Severity } from "./types";

export const SEVERITY: Record<Severity, { label: string; color: string; bg: string; rank: number }> = {
  info: { label: "Thông tin", color: "#94a3b8", bg: "rgba(148,163,184,0.14)", rank: 0 },
  low: { label: "Thấp", color: "#facc15", bg: "rgba(250,204,21,0.14)", rank: 1 },
  medium: { label: "Trung bình", color: "#fb923c", bg: "rgba(251,146,60,0.16)", rank: 2 },
  high: { label: "Cao", color: "#f87171", bg: "rgba(248,113,113,0.16)", rank: 3 },
  extreme: { label: "Rất cao", color: "#e879f9", bg: "rgba(232,121,249,0.16)", rank: 4 },
};

export const STATUS: Record<AlertStatus, { label: string; color: string }> = {
  open: { label: "Đang mở", color: "#fbbf24" },
  escalated: { label: "Leo thang", color: "#f87171" },
  resolved: { label: "Đã kết thúc", color: "#34d399" },
};

export const HAZARD: Record<HazardType, { label: string; glyph: string }> = {
  heat: { label: "Nắng nóng", glyph: "M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z" },
  cold: { label: "Rét", glyph: "M12 2v20M4.9 7l14.2 10M4.9 17 19.1 7M9 4l3 2 3-2M9 20l3-2 3 2" },
  heavy_rain: { label: "Mưa lớn", glyph: "M7 15h10a4 4 0 0 0 .6-7.96A6 6 0 0 0 6.1 6.3 4.4 4.4 0 0 0 7 15zM8 18l-1 3M12 18l-1 3M16 18l-1 3" },
  strong_wind: { label: "Gió mạnh", glyph: "M3 8h11a3 3 0 1 0-3-3M3 12h16a3 3 0 1 1-3 3M3 16h8" },
  air_quality: { label: "Không khí", glyph: "M7 18h10a4 4 0 0 0 .6-7.96A6 6 0 0 0 6.1 9.3 4.4 4.4 0 0 0 7 18zM9 13.5h.01M12 15h.01M15 13.5h.01M12 12h.01" },
  storm: { label: "Bão", glyph: "M21 12a9 9 0 1 1-9-9M12 8a4 4 0 1 0 4 4" },
  anomaly: { label: "Bất thường", glyph: "M3 12h4l3-8 4 16 3-8h4" },
};

export function HazardIcon({ type, size = 18, color = "currentColor" }: { type: HazardType; size?: number; color?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d={HAZARD[type]?.glyph ?? HAZARD.anomaly.glyph} />
    </svg>
  );
}

export function durationText(fromIso: string, toIso?: string | null): string {
  const ms = (toIso ? new Date(toIso).getTime() : nowMs()) - new Date(fromIso).getTime();
  const m = Math.max(0, Math.round(ms / 60000));
  if (m < 60) return `${m} phút`;
  const h = Math.floor(m / 60);
  if (h < 48) return `${h} giờ ${m % 60 ? `${m % 60} phút` : ""}`.trim();
  return `${Math.floor(h / 24)} ngày ${h % 24} giờ`;
}
