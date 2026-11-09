import maplibregl, {
  type ExpressionSpecification,
  type GeoJSONSource,
  type MapLayerMouseEvent,
  type StyleSpecification,
} from "maplibre-gl";
import { useEffect, useMemo, useRef, useState } from "react";
import { colorExpression, colorFor, fmtValue, METRICS } from "../lib/metrics";
import type { Station } from "../lib/types";
import { useStore } from "../store";

// Bản đồ nền: OpenFreeMap "dark" (vector, dữ liệu OpenStreetMap; miễn phí, không cần API key).
// Không tải được (mất mạng, dịch vụ đổi) -> dùng nền tối trơn để vẫn thấy các điểm trạm.
const BASE_STYLE_URL = "https://tiles.openfreemap.org/styles/dark";
const FALLBACK_STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: "bg", type: "background", paint: { "background-color": "#0b0f17" } }],
};
// Khung nhìn ban đầu: đất liền + Hoàng Sa + Trường Sa
const VN_BOUNDS: [[number, number], [number, number]] = [[101.8, 7.8], [115.6, 23.5]];

// Vị trí xấp xỉ một số đảo (vẽ chấm nhỏ, không phải đường biên chính thức)
const ISLAND_DOTS: [number, number][] = [
  [111.61, 16.53], [112.33, 16.83], [111.72, 16.45], [111.5, 16.08], [112.05, 16.25], [112.27, 16.95], [111.2, 15.78],
  [112.73, 16.67], [111.92, 8.64], [114.36, 10.38], [114.33, 11.43], [114.36, 10.18], [114.3, 9.75], [112.83, 8.85],
  [115.8, 10.73], [114.28, 11.05], [115.53, 9.92], [113.92, 7.98], [113.3, 8.1], [114.08, 10.92],
];

// Nhãn chủ quyền: luôn hiển thị Hoàng Sa, Trường Sa thuộc Việt Nam
const ISLANDS: { name: string; lngLat: [number, number] }[] = [
  { name: "QĐ. Hoàng Sa (Việt Nam)", lngLat: [112.0, 17.35] },
  { name: "QĐ. Trường Sa (Việt Nam)", lngLat: [114.4, 11.95] },
];
const FRESH_MS = 4000;

function escapeHtml(s: string) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
}

export function MapView({ stations }: { stations: Station[] }) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const [ready, setReady] = useState(false);
  const [tick, setTick] = useState(0);
  const metric = useStore((s) => s.metric);
  const latest = useStore((s) => s.latest);
  const selected = useStore((s) => s.selected);
  const select = useStore((s) => s.select);
  const byId = useMemo(() => Object.fromEntries(stations.map((s) => [s.station_id, s])), [stations]);

  // khởi tạo bản đồ một lần
  useEffect(() => {
    if (!container.current) return;
    const map = new maplibregl.Map({
      container: container.current,
      style: BASE_STYLE_URL,
      bounds: VN_BOUNDS,
      fitBoundsOptions: { padding: { top: 110, bottom: 30, left: 30, right: 30 } },
      minZoom: 3.5,
      maxZoom: 11,
      attributionControl: { compact: true },
    });
    mapRef.current = map;
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
    let loaded = false;
    map.on("error", (e) => {
      // lỗi tải style nền trước khi bản đồ sẵn sàng -> chuyển sang nền dự phòng
      if (!loaded && /style|openfreemap|Failed to fetch/i.test(String(e.error?.message ?? ""))) {
        map.setStyle(FALLBACK_STYLE);
      }
    });
    map.on("load", () => {
      loaded = true;
      map.addSource("islands", {
        type: "geojson",
        data: {
          type: "FeatureCollection",
          features: ISLAND_DOTS.map((c) => ({ type: "Feature", geometry: { type: "Point", coordinates: c }, properties: {} })),
        },
      });
      map.addLayer({
        id: "islands",
        type: "circle",
        source: "islands",
        paint: { "circle-radius": 1.8, "circle-color": "#cbd5e1", "circle-opacity": 0.8 },
      });
      map.addSource("stations", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({
        id: "st-pulse",
        type: "circle",
        source: "stations",
        filter: ["==", ["get", "fresh"], 1],
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 12, 9, 20],
          "circle-color": "#ffffff",
          "circle-opacity": 0.16,
        },
      });
      map.addLayer({
        id: "st",
        type: "circle",
        source: "stations",
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 5.5, 9, 11],
          "circle-color": "#6b7280",
          "circle-stroke-color": "#0b0f17",
          "circle-stroke-width": 1.2,
        },
      });
      map.addLayer({
        id: "st-selected",
        type: "circle",
        source: "stations",
        filter: ["==", ["get", "id"], ""],
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, 10, 9, 16],
          "circle-color": "rgba(0,0,0,0)",
          "circle-stroke-color": "#ffffff",
          "circle-stroke-width": 2,
        },
      });
      for (const isl of ISLANDS) {
        const el = document.createElement("div");
        el.className = "island-label";
        el.textContent = isl.name;
        new maplibregl.Marker({ element: el, anchor: "bottom" }).setLngLat(isl.lngLat).addTo(map);
      }
      setReady(true);
    });

    const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 10, className: "rwav-popup" });
    map.on("mousemove", "st", (e: MapLayerMouseEvent) => {
      map.getCanvas().style.cursor = "pointer";
      const f = e.features?.[0];
      if (!f) return;
      const p = f.properties as { name: string; province: string; label: string; color: string };
      popup
        .setLngLat(e.lngLat)
        .setHTML(
          `<div class="font-semibold">${escapeHtml(p.name)}</div>` +
            `<div class="text-xs opacity-70">${escapeHtml(p.province)}</div>` +
            `<div class="mt-1 flex items-center gap-1.5"><span class="swatch" style="background:${p.color}"></span>${escapeHtml(p.label)}</div>`,
        )
        .addTo(map);
    });
    map.on("mouseleave", "st", () => {
      map.getCanvas().style.cursor = "";
      popup.remove();
    });
    map.on("click", "st", (e: MapLayerMouseEvent) => {
      const id = e.features?.[0]?.properties?.id as string | undefined;
      if (id) useStore.getState().select(id);
    });
    return () => {
      popup.remove();
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // nhịp 1 s để tắt hiệu ứng "vừa cập nhật"
  useEffect(() => {
    const t = setInterval(() => setTick((x) => x + 1), 1000);
    return () => clearInterval(t);
  }, []);

  // màu theo biến đang chọn
  useEffect(() => {
    if (!ready || !mapRef.current) return;
    mapRef.current.setPaintProperty("st", "circle-color", colorExpression(metric) as ExpressionSpecification);
  }, [ready, metric]);

  // dữ liệu điểm
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const now = Date.now();
    const features = stations.map((s) => {
      const it = latest[s.station_id];
      const v = it?.metrics[metric];
      const props: Record<string, unknown> = {
        id: s.station_id,
        name: s.name,
        province: s.province,
        fresh: it && now - it.updated_at < FRESH_MS ? 1 : 0,
        label: `${METRICS[metric].label}: ${fmtValue(metric, typeof v === "number" ? v : null)}`,
        color: colorFor(metric, typeof v === "number" ? v : null),
      };
      if (typeof v === "number") props.v = v;
      return {
        type: "Feature" as const,
        geometry: { type: "Point" as const, coordinates: [s.lon, s.lat] },
        properties: props,
      };
    });
    (map.getSource("stations") as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features });
  }, [ready, stations, latest, metric, tick]);

  // vòng chọn
  useEffect(() => {
    if (!ready || !mapRef.current) return;
    mapRef.current.setFilter("st-selected", ["==", ["get", "id"], selected ?? ""]);
    const s = selected ? byId[selected] : null;
    if (s) mapRef.current.easeTo({ center: [s.lon, s.lat], zoom: Math.max(mapRef.current.getZoom(), 6), duration: 600 });
  }, [ready, selected, byId]);

  // phím Esc bỏ chọn
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && select(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [select]);

  // Khung ngoài giữ vị trí tuyệt đối; khung trong để MapLibre quản lý (CSS của MapLibre đặt
  // position: relative cho .maplibregl-map và thắng class Tailwind trong @layer utilities).
  return (
    <div className="absolute inset-0">
      <div ref={container} style={{ width: "100%", height: "100%" }} aria-label="Bản đồ trạm quan trắc" />
    </div>
  );
}
