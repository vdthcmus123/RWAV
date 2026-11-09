// Bản đồ Việt Nam 34 tỉnh/thành (từ 7/2025): không dùng nền bản đồ ngoài — chỉ lãnh thổ Việt Nam
// được vẽ (tô màu theo tỉnh hoặc theo điểm đo), có QĐ Hoàng Sa và QĐ Trường Sa.
import type { Feature, MultiPolygon, Position } from "geojson";
import maplibregl, { type StyleSpecification } from "maplibre-gl";
import { useEffect, useMemo, useRef, useState } from "react";
import { groupBy, val, type GroupStat } from "../lib/aggregate";
import type { ProvinceProps, VnGeo } from "../lib/api";
import { useGeo, useNow } from "../lib/hooks";
import {
  AQI_LEVELS, METRIC_ORDER, METRICS, ago, colorExpression, colorFor, fmtNumber, fmtValue, stateColorExpression,
  type MetricKey,
} from "../lib/metrics";
import { navigate } from "../lib/router";
import type { LatestMap } from "../lib/state";
import type { Station } from "../lib/types";
import { useStore } from "../store";
import { Icon } from "./Icons";
import { Segmented } from "./ui";

const VN_BOUNDS: [[number, number], [number, number]] = [[102.1, 6.7], [117.9, 23.45]];
const NEUTRAL_FILL = "#16233a";
const STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: "bg", type: "background", paint: { "background-color": "#060a12" } }],
};
const ISLANDS: { name: string; at: [number, number] }[] = [
  { name: "QĐ. Hoàng Sa (Việt Nam)", at: [112.0, 17.25] },
  { name: "QĐ. Trường Sa (Việt Nam)", at: [114.6, 12.0] },
];

type Hover =
  | { kind: "province"; x: number; y: number; name: string }
  | { kind: "station"; x: number; y: number; id: string };

function mainBBox(f: Feature<MultiPolygon, ProvinceProps>): [[number, number], [number, number]] {
  // khung của mảnh lớn nhất (bỏ đảo xa như Trường Sa để zoom vừa đất liền)
  let best: Position[] = f.geometry.coordinates[0][0];
  let bestN = 0;
  for (const poly of f.geometry.coordinates) if (poly[0].length > bestN) [best, bestN] = [poly[0], poly[0].length];
  const xs = best.map((p) => p[0]);
  const ys = best.map((p) => p[1]);
  return [[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]];
}

export function VietnamMap({ stations }: { stations: Station[] }) {
  const geo = useGeo();
  return (
    <div className="relative h-full w-full overflow-hidden rounded-xl border border-white/[0.07] bg-[#060a12]">
      {geo.data ? <MapInner stations={stations} geo={geo.data} /> : (
        <div className="grid h-full place-items-center text-sm text-slate-500">
          {geo.isError ? "Không tải được ranh giới tỉnh (public/geo/vn34.json)" : "Đang tải bản đồ…"}
        </div>
      )}
    </div>
  );
}

function MapInner({ stations, geo }: { stations: Station[]; geo: VnGeo }) {
  const metric = useStore((s) => s.metric);
  const setMetric = useStore((s) => s.setMetric);
  const latest = useStore((s) => s.latest);
  const mode = useStore((s) => s.mapMode);
  const setMode = useStore((s) => s.setMapMode);
  const province = useStore((s) => s.province);
  const setProvince = useStore((s) => s.setProvince);
  const now = useNow(1000);

  const box = useRef<HTMLDivElement>(null);
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const [ready, setReady] = useState(false);
  const [zoom, setZoom] = useState(5);
  const [hover, setHover] = useState<Hover | null>(null);
  const hoverId = useRef<string | null>(null);

  const stats = useMemo(() => groupBy(stations, latest, metric, "province"), [stations, latest, metric]);
  const statsRef = useRef(stats);
  statsRef.current = stats;
  const provByName = useMemo(
    () => Object.fromEntries(geo.provinces.features.map((f) => [f.properties.name, f])), [geo]);
  const stById = useMemo(() => Object.fromEntries(stations.map((s) => [s.station_id, s])), [stations]);

  // ---- khởi tạo bản đồ (một lần)
  useEffect(() => {
    if (!container.current) return;
    const map = new maplibregl.Map({
      container: container.current,
      style: STYLE,
      bounds: VN_BOUNDS,
      fitBoundsOptions: { padding: 16 },
      attributionControl: false,
      dragRotate: false,
      pitchWithRotate: false,
      renderWorldCopies: false,
      maxBounds: [[92, 0], [128, 30]],
      minZoom: 3.5,
      maxZoom: 10,
    });
    map.touchZoomRotate.disableRotation();
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
    map.addControl(new maplibregl.AttributionControl({
      compact: true, customAttribution: "Ranh giới 34 tỉnh: Nguyễn Duy Liêm (2025) · Số liệu: Open-Meteo",
    }), "bottom-right");
    mapRef.current = map;

    map.on("load", () => {
      map.addSource("prov", { type: "geojson", data: geo.provinces, promoteId: "name" });
      map.addSource("borders", { type: "geojson", data: geo.borders });
      map.addSource("outline", { type: "geojson", data: geo.outline });
      map.addSource("stations", { type: "geojson", data: { type: "FeatureCollection", features: [] } });

      map.addLayer({ id: "prov-fill", type: "fill", source: "prov", paint: {
        "fill-color": NEUTRAL_FILL,
        "fill-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 1, 0.9],
      } });
      map.addLayer({ id: "outline-glow", type: "line", source: "outline", paint: {
        "line-color": "#38bdf8", "line-opacity": 0.28, "line-blur": 5,
        "line-width": ["interpolate", ["linear"], ["zoom"], 4, 5, 8, 10],
      } });
      map.addLayer({ id: "borders", type: "line", source: "borders", layout: { "line-join": "round" }, paint: {
        "line-color": "#e8eef7", "line-opacity": 0.78,
        "line-width": ["interpolate", ["linear"], ["zoom"], 4, 0.7, 6, 1.1, 9, 1.8],
      } });
      map.addLayer({ id: "outline", type: "line", source: "outline", layout: { "line-join": "round" }, paint: {
        "line-color": "#f1f5f9", "line-opacity": 0.95,
        "line-width": ["interpolate", ["linear"], ["zoom"], 4, 0.9, 8, 2],
      } });
      map.addLayer({ id: "prov-hover", type: "line", source: "prov", paint: {
        "line-color": "#ffffff", "line-width": 2.2,
        "line-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 1, 0],
      } });
      map.addLayer({ id: "prov-sel", type: "line", source: "prov", filter: ["==", ["get", "name"], ""], paint: {
        "line-color": "#ffffff", "line-width": 3,
      } });
      map.addLayer({ id: "st-pulse", type: "circle", source: "stations", filter: ["==", ["get", "fresh"], 1], paint: {
        "circle-radius": 13, "circle-color": "#ffffff", "circle-opacity": 0.16, "circle-blur": 0.6,
      } });
      map.addLayer({ id: "st", type: "circle", source: "stations", paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 2.6, 6, 4.2, 9, 7.5],
        "circle-color": "#94a3b8",
        "circle-stroke-color": "#060a12",
        "circle-stroke-width": 1.4,
      } });

      for (const isl of ISLANDS) {
        const el = document.createElement("div");
        el.className = "island-label";
        el.style.pointerEvents = "none";
        el.textContent = isl.name;
        new maplibregl.Marker({ element: el, anchor: "bottom" }).setLngLat(isl.at).addTo(map);
      }
      for (const f of geo.provinces.features) {
        // maplibre đặt opacity trực tiếp lên phần tử marker -> ẩn/hiện nhãn ở thẻ con
        const el = document.createElement("div");
        const span = document.createElement("span");
        span.className = "prov-label";
        span.textContent = f.properties.name;
        el.style.pointerEvents = "none"; // nhãn không chặn hover/click của bản đồ
        el.appendChild(span);
        new maplibregl.Marker({ element: el, anchor: "center" }).setLngLat([f.properties.lx, f.properties.ly]).addTo(map);
      }
      setReady(true);
    });

    map.on("zoom", () => setZoom(map.getZoom()));
    map.on("mousemove", (e) => {
      const st = map.queryRenderedFeatures(e.point, { layers: ["st"] })[0];
      const pv = st ? undefined : map.queryRenderedFeatures(e.point, { layers: ["prov-fill"] })[0];
      const name = (pv?.properties?.name as string | undefined) ?? null;
      if (hoverId.current !== name) {
        if (hoverId.current) map.setFeatureState({ source: "prov", id: hoverId.current }, { hover: false });
        if (name) map.setFeatureState({ source: "prov", id: name }, { hover: true });
        hoverId.current = name;
      }
      map.getCanvas().style.cursor = st || pv ? "pointer" : "";
      if (st) setHover({ kind: "station", x: e.point.x, y: e.point.y, id: st.properties!.id as string });
      else if (name) setHover({ kind: "province", x: e.point.x, y: e.point.y, name });
      else setHover(null);
    });
    map.getCanvas().addEventListener("mouseleave", () => {
      if (hoverId.current) map.setFeatureState({ source: "prov", id: hoverId.current }, { hover: false });
      hoverId.current = null;
      setHover(null);
    });
    map.on("click", (e) => {
      const st = map.queryRenderedFeatures(e.point, { layers: ["st"] })[0];
      if (st) return navigate(`/station/${st.properties!.id as string}`);
      const pv = map.queryRenderedFeatures(e.point, { layers: ["prov-fill"] })[0];
      const name = pv?.properties?.name as string | undefined;
      const cur = useStore.getState().province;
      useStore.getState().setProvince(name && name !== cur ? name : null);
    });

    const ro = new ResizeObserver(() => map.resize());
    ro.observe(container.current);
    return () => {
      ro.disconnect();
      map.remove();
      mapRef.current = null;
    };
  }, [geo]);

  // ---- tô màu tỉnh (feature-state) + màu điểm theo biến
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    map.setPaintProperty("prov-fill", "fill-color", mode === "province" ? stateColorExpression(metric) : NEUTRAL_FILL);
    map.setPaintProperty("st", "circle-color", colorExpression(metric));
    map.setPaintProperty("st", "circle-stroke-color", mode === "province" ? "#060a12" : "#e2e8f0");
    map.setPaintProperty("st", "circle-stroke-width", mode === "province" ? 1.4 : 0.8);
    map.setPaintProperty("st", "circle-radius", mode === "province"
      ? ["interpolate", ["linear"], ["zoom"], 4, 2.6, 6, 4.2, 9, 7.5]
      : ["interpolate", ["linear"], ["zoom"], 4, 4, 6, 6.5, 9, 10]);
  }, [ready, metric, mode]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    for (const f of geo.provinces.features) {
      const s = stats[f.properties.name];
      map.setFeatureState({ source: "prov", id: f.properties.name }, { v: s?.value ?? null });
    }
  }, [ready, stats, geo]);

  // ---- dữ liệu điểm đo (nhấp nháy 4 giây sau khi có số liệu mới)
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const features = stations.map((s) => {
      const v = val(latest, s.station_id, metric);
      const upd = latest[s.station_id]?.updated_at ?? 0;
      return {
        type: "Feature" as const,
        geometry: { type: "Point" as const, coordinates: [s.lon, s.lat] },
        properties: { id: s.station_id, fresh: now - upd < 4000 ? 1 : 0, ...(v === null ? {} : { v }) },
      };
    });
    (map.getSource("stations") as maplibregl.GeoJSONSource).setData({ type: "FeatureCollection", features });
  }, [ready, stations, latest, metric, now]);

  // ---- chọn tỉnh: viền trắng + zoom tới tỉnh
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    map.setFilter("prov-sel", ["==", ["get", "name"], province ?? ""]);
    const f = province ? provByName[province] : null;
    if (f) map.fitBounds(mainBBox(f), { padding: 70, maxZoom: 8.6, duration: 700 });
    else map.fitBounds(VN_BOUNDS, { padding: 16, duration: 700 });
  }, [ready, province, provByName]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setProvince(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setProvince]);

  const showLabels = zoom >= 6.6;
  const selStat = province ? stats[province] : null;

  return (
    <div ref={box} className={`absolute inset-0 ${showLabels ? "labels-on" : ""}`}>
      <div ref={container} style={{ position: "absolute", inset: 0 }} aria-label="Bản đồ Việt Nam theo tỉnh/thành" />

      {/* chọn biến */}
      <div className="absolute left-3 right-3 top-3 z-10 flex flex-wrap items-start justify-between gap-2">
        <div className="flex flex-wrap gap-1 rounded-lg border border-white/10 bg-ink-950/80 p-1 backdrop-blur" role="tablist" aria-label="Biến hiển thị">
          {METRIC_ORDER.map((m) => (
            <button key={m} role="tab" aria-selected={metric === m} onClick={() => setMetric(m)}
              className={`rounded-md px-2.5 py-1 text-xs transition ${
                metric === m ? "bg-white font-semibold text-ink-900" : "text-slate-300 hover:bg-white/10"}`}>
              {METRICS[m].short}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2">
          <Segmented size="xs" label="Cách tô màu" value={mode} onChange={setMode}
            options={[{ key: "province", label: "Theo tỉnh", hint: "Tô màu mỗi tỉnh theo số liệu các điểm trong tỉnh" },
              { key: "station", label: "Theo điểm đo", hint: "Chỉ tô màu từng điểm đo" }]} />
        </div>
      </div>

      {province && selStat !== undefined && (
        <ProvinceCard name={province} stat={selStat} props={provByName[province]?.properties} metric={metric} onClose={() => setProvince(null)} />
      )}

      <div className="pointer-events-none absolute bottom-3 left-3 z-10">
        <Legend metric={metric} mode={mode} />
      </div>

      {hover && <Tooltip hover={hover} stats={stats} metric={metric} stById={stById} latest={latest} now={now}
        width={box.current?.clientWidth ?? 800} height={box.current?.clientHeight ?? 600} props={provByName} />}
    </div>
  );
}

function Tooltip({ hover, stats, metric, stById, latest, now, width, height, props }: {
  hover: Hover; stats: Record<string, GroupStat>; metric: MetricKey; stById: Record<string, Station>;
  latest: LatestMap; now: number; width: number; height: number;
  props: Record<string, Feature<MultiPolygon, ProvinceProps>>;
}) {
  const left = Math.min(hover.x + 14, width - 250);
  const top = Math.min(hover.y + 14, height - 150);
  const meta = METRICS[metric];
  let body: React.ReactNode;
  if (hover.kind === "station") {
    const s = stById[hover.id];
    const it = latest[hover.id];
    const v = val(latest, hover.id, metric);
    body = (
      <>
        <p className="font-semibold text-white">{s?.name ?? hover.id}</p>
        <p className="text-[11px] text-slate-400">{s?.province} · {s?.kind === "grid" ? "điểm lưới" : "trung tâm tỉnh"}</p>
        <p className="mt-1.5 flex items-center gap-2">
          <span className="h-2.5 w-2.5 rounded-full" style={{ background: colorFor(metric, v) }} />
          <span className="text-slate-300">{meta.label}:</span>
          <b className="tabular-nums text-white">{fmtValue(metric, v)}</b>
        </p>
        <p className="mt-1 text-[11px] text-slate-500">
          Cập nhật {ago(metric === "aqi" || metric === "pm2_5" ? it?.aq_time : it?.event_time, now)} · bấm để xem chi tiết
        </p>
      </>
    );
  } else {
    const st = stats[hover.name];
    const p = props[hover.name]?.properties;
    const merged = p && p.merged.includes(",") ? p.merged : null;
    body = (
      <>
        <p className="font-semibold text-white">{p?.kind === "Thành phố" && !hover.name.startsWith("TP") ? "TP. " : ""}{hover.name}</p>
        {merged && <p className="text-[11px] text-slate-400">Gồm: {merged}</p>}
        {st && st.n > 0 ? (
          <>
            <p className="mt-1.5 flex items-center gap-2">
              <span className="h-2.5 w-2.5 rounded-sm" style={{ background: colorFor(metric, st.value) }} />
              <span className="text-slate-300">{metric === "aqi" ? "AQI cao nhất" : `${meta.label} TB`}:</span>
              <b className="tabular-nums text-white">{fmtValue(metric, st.value)}</b>
            </p>
            {st.n > 1 && (
              <p className="text-[11px] text-slate-400">
                Thấp nhất {fmtNumber(st.min, meta.decimals)} · cao nhất {fmtNumber(st.max, meta.decimals)} {meta.unit}
              </p>
            )}
            <p className="mt-1 text-[11px] text-slate-500">{st.n}/{st.total} điểm có số liệu · bấm để xem tỉnh</p>
          </>
        ) : <p className="mt-1 text-[11px] text-slate-500">Chưa có số liệu</p>}
      </>
    );
  }
  return (
    <div className="pointer-events-none absolute z-20 w-max max-w-[240px] rounded-lg border border-white/10 bg-[#0b1220]/95 px-3 py-2 text-xs shadow-xl backdrop-blur"
      style={{ left, top }}>
      {body}
    </div>
  );
}

function ProvinceCard({ name, stat, props, metric, onClose }: {
  name: string; stat: GroupStat | null; props?: ProvinceProps; metric: MetricKey; onClose: () => void;
}) {
  const meta = METRICS[metric];
  return (
    <div className="absolute right-3 top-14 z-10 w-[260px] rounded-xl border border-white/10 bg-ink-950/90 p-3 text-xs shadow-2xl backdrop-blur">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-sm font-semibold text-white">{name}</p>
          {props && (
            <p className="text-[11px] text-slate-400">
              {props.kind} · {fmtNumber(props.area_km2, 0)} km² · {fmtNumber(props.population / 1e6, 2)} triệu dân
            </p>
          )}
        </div>
        <button onClick={onClose} className="rounded p-1 text-slate-400 hover:bg-white/10 hover:text-white" aria-label="Bỏ chọn tỉnh (Esc)">
          <Icon name="close" size={14} />
        </button>
      </div>
      <ul className="mt-2 max-h-56 space-y-1 overflow-auto">
        {(stat?.items ?? []).map(({ station, v }) => (
          <li key={station.station_id}>
            <a href={`#/station/${station.station_id}`} className="flex items-center gap-2 rounded-md px-1.5 py-1 hover:bg-white/[0.06]">
              <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: colorFor(metric, v) }} />
              <span className="flex-1 truncate text-slate-200">{station.name}</span>
              <b className="tabular-nums text-white">{fmtNumber(v, meta.decimals)}</b>
              <span className="w-8 text-slate-500">{meta.unit}</span>
            </a>
          </li>
        ))}
        {!stat?.n && <li className="py-2 text-slate-500">Chưa có số liệu {meta.label.toLowerCase()}.</li>}
      </ul>
    </div>
  );
}

function Legend({ metric, mode }: { metric: MetricKey; mode: "province" | "station" }) {
  const meta = METRICS[metric];
  const how = mode === "province" ? (metric === "aqi" ? "Tỉnh: AQI cao nhất trong tỉnh" : "Tỉnh: trung bình các điểm đo") : "Màu theo từng điểm đo";
  return (
    <div className="w-[248px] rounded-xl border border-white/10 bg-ink-950/85 p-3 text-xs text-slate-300 backdrop-blur">
      <p className="mb-2 font-medium text-slate-100">{meta.label}{meta.unit ? ` (${meta.unit})` : ""}</p>
      {meta.kind === "categorical" ? (
        <div className="grid grid-cols-3 gap-x-2 gap-y-1.5">
          {AQI_LEVELS.map((l) => (
            <div key={l.label} className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm" style={{ background: l.color }} />
              <span className="text-[11px]">{l.label}</span>
            </div>
          ))}
        </div>
      ) : (
        <>
          <div className="h-2.5 rounded-full" style={{
            background: `linear-gradient(to right, ${meta.stops.map(([x, c]) => {
              const lo = meta.stops[0][0];
              const hi = meta.stops[meta.stops.length - 1][0];
              return `${c} ${((x - lo) / (hi - lo)) * 100}%`;
            }).join(", ")})`,
          }} />
          <div className="mt-1 flex justify-between text-[11px] tabular-nums text-slate-400">
            <span>≤ {fmtNumber(meta.stops[0][0], meta.stops[0][0] % 1 ? 1 : 0)}{metric === "temperature_2m" ? " · lạnh" : ""}</span>
            {metric === "temperature_2m" && <span>25</span>}
            <span>{metric === "temperature_2m" ? "nóng · " : ""}≥ {fmtNumber(meta.stops[meta.stops.length - 1][0], 0)}</span>
          </div>
        </>
      )}
      <p className="mt-2 flex items-center gap-1.5 text-[11px] text-slate-500">
        <span className="h-2 w-2 rounded-sm" style={{ background: NEUTRAL_FILL }} /> chưa có số liệu · {how}
      </p>
    </div>
  );
}
