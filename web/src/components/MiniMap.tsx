import { useMemo } from "react";
import { useGeo } from "../lib/hooks";

const X0 = 102.1, X1 = 117.9, Y0 = 6.7, Y1 = 23.45, KX = 0.96;

/** Bản đồ định vị nhỏ (SVG) — 34 tỉnh, tô sáng tỉnh của điểm, kèm các điểm đánh dấu. */
export function MiniMap({ points, highlight, width = 150 }: {
  points: { lon: number; lat: number; color?: string; label?: string }[]; highlight?: string[]; width?: number;
}) {
  const geo = useGeo();
  const w = (X1 - X0) * KX;
  const h = Y1 - Y0;
  const height = (width * h) / w;
  const s = width / w;
  const px = (lon: number) => (lon - X0) * KX * s;
  const py = (lat: number) => (Y1 - lat) * s;
  const paths = useMemo(() => (geo.data?.provinces.features ?? []).map((f) => ({
    name: f.properties.name,
    d: f.geometry.coordinates.map((poly) => poly.map((ring) =>
      "M" + ring.map(([x, y]) => `${px(x).toFixed(1)},${py(y).toFixed(1)}`).join("L") + "Z").join("")).join(""),
  })), [geo.data, s]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Vị trí trên bản đồ Việt Nam">
      {paths.map((p) => (
        <path key={p.name} d={p.d} fill={highlight?.includes(p.name) ? "#1e4f86" : "#18263b"}
          stroke={highlight?.includes(p.name) ? "#9ec5f4" : "#3b4b63"} strokeWidth={0.5} />
      ))}
      {points.map((p, i) => (
        <circle key={i} cx={px(p.lon)} cy={py(p.lat)} r={3.6} fill={p.color ?? "#f2b14c"} stroke="#060a12" strokeWidth={1.3}>
          {p.label && <title>{p.label}</title>}
        </circle>
      ))}
    </svg>
  );
}
