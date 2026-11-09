// Bộ biểu tượng nét (24×24, stroke = currentColor) — tránh phụ thuộc thư viện icon.
import type { SVGProps } from "react";

const P: Record<string, string> = {
  dashboard: "M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z",
  pin: "M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21zM12 12.2a2.6 2.6 0 1 0 0-5.2 2.6 2.6 0 0 0 0 5.2z",
  compare: "M4 20V10M10 20V4M16 20v-7M22 20H2",
  analysis: "M21 12a9 9 0 1 1-9-9v9zM15 3.3A9 9 0 0 1 20.7 9H15z",
  forecast: "M7 18h10a4 4 0 0 0 .6-7.96A6 6 0 0 0 6.1 9.3 4.4 4.4 0 0 0 7 18zM12 2v2M4.2 5.2l1.4 1.4M19.8 5.2l-1.4 1.4",
  anomaly: "M3 12h4l3-8 4 16 3-8h4",
  alert: "M18 8a6 6 0 1 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0",
  ai: "M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8zM19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9z",
  replay: "M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M10 9l5 3-5 3z",
  system: "M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01",
  chevron: "M15 18l-6-6 6-6",
  close: "M18 6 6 18M6 6l12 12",
  reset: "M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5",
  external: "M14 4h6v6M20 4l-9 9M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5",
  layers: "M12 3 2 8l10 5 10-5zM2 13l10 5 10-5",
  dot: "M12 12m-3 0a3 3 0 1 0 6 0 3 3 0 1 0-6 0",
  plus: "M12 5v14M5 12h14",
  info: "M12 16v-4M12 8h.01M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z",
};

export type IconName = keyof typeof P;

export function Icon({ name, size = 18, ...rest }: { name: IconName; size?: number } & SVGProps<SVGSVGElement>) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden {...rest}>
      <path d={P[name]} />
    </svg>
  );
}

// Biểu tượng thời tiết (đường nét + điểm nhấn màu) cho trang Dự báo
export function WxGlyph({ icon, size = 40 }: { icon: string; size?: number }) {
  const sun = <g stroke="#f2b14c" strokeWidth={1.8} strokeLinecap="round"><circle cx="12" cy="12" r="4" fill="#f2b14c33" />
    <path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4" /></g>;
  const cloud = (x = 0, y = 0, fill = "#cbd5e133") => (
    <path transform={`translate(${x} ${y})`} d="M7.5 18h9a3.5 3.5 0 0 0 .4-6.98A5 5 0 0 0 7.3 10a4 4 0 0 0 .2 8z"
      stroke="#cbd5e1" strokeWidth={1.6} fill={fill} strokeLinejoin="round" />
  );
  const drops = (n: number, color = "#3987e5") => (
    <g stroke={color} strokeWidth={1.8} strokeLinecap="round">
      {Array.from({ length: n }, (_, i) => <path key={i} d={`M${8 + i * 4} 20l-1 2.5`} />)}
    </g>
  );
  const body: Record<string, React.ReactNode> = {
    sun,
    partly: <><g transform="translate(-3 -3) scale(.8)">{sun}</g>{cloud(2, 1)}</>,
    cloud: cloud(0, -1),
    fog: <>{cloud(0, -3)}<path d="M5 20h14M7 22.5h10" stroke="#94a3b8" strokeWidth={1.6} strokeLinecap="round" /></>,
    drizzle: <>{cloud(0, -3)}{drops(2, "#6da7ec")}</>,
    rain: <>{cloud(0, -3)}{drops(3)}</>,
    heavy: <>{cloud(0, -3, "#3987e533")}{drops(4, "#2a78d6")}</>,
    storm: <>{cloud(0, -3, "#6250d633")}<path d="M12.5 16.5 10 20.5h3l-2 3.5" stroke="#f2b14c" strokeWidth={1.8} fill="none" strokeLinecap="round" strokeLinejoin="round" /></>,
  };
  return <svg width={size} height={size} viewBox="0 0 24 25" fill="none" aria-hidden>{body[icon] ?? body.cloud}</svg>;
}
