import type { FeatureCollection, MultiLineString, MultiPolygon } from "geojson";
import type {
  AlertDetail, AlertItem, DetectorEvalResponse, HazardRules, Insight, PipelineResponse, ReplayResponse, AnomalyHeatmap, AnomalyList, AnomalySummary, ForecastResponse, HealthResponse, LatestResponse, NationalResponse, SeriesResponse, Station, SummaryResponse,
} from "./types";

async function postJSON<T>(url: string, body: unknown): Promise<T> {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) {
    let detail = "";
    try {
      const d = (await r.json()) as { detail?: unknown };
      detail = typeof d.detail === "string" ? d.detail : JSON.stringify(d.detail ?? "");
    } catch {
      /* body không phải JSON */
    }
    throw new Error(detail || `${r.status} ${r.statusText}`);
  }
  return (await r.json()) as T;
}

async function getJSON<T>(url: string): Promise<T> {
  const r = await fetch(url, { headers: { Accept: "application/json" } });
  if (!r.ok) {
    let detail = "";
    try {
      detail = ((await r.json()) as { detail?: string }).detail ?? "";
    } catch {
      /* body không phải JSON */
    }
    throw new Error(detail || `${r.status} ${r.statusText}`);
  }
  return (await r.json()) as T;
}

export const api = {
  stations: () => getJSON<Station[]>("/api/stations"),
  latest: (source: string) => getJSON<LatestResponse>(`/api/observations/latest?source=${source}`),
  timeseries: (stationId: string, metric: string, source: string, hours = 72, bucket = "hour") =>
    getJSON<SeriesResponse>(
      `/api/stations/${stationId}/timeseries?metric=${metric}&source=${source}&hours=${hours}&bucket=${bucket}`,
    ),
  national: (source: string, hours = 48) => getJSON<NationalResponse>(`/api/national/hourly?source=${source}&hours=${hours}`),
  forecast: (stationId: string) => getJSON<ForecastResponse>(`/api/stations/${stationId}/forecast`),
  summary: () => getJSON<SummaryResponse>("/api/system/summary"),
  anomalies: (source: string, hours = 24, f: { station_id?: string; metric?: string; anomaly_type?: string; limit?: number } = {}) => {
    const p = new URLSearchParams({ source, hours: String(hours), limit: String(f.limit ?? 1000) });
    for (const k of ["station_id", "metric", "anomaly_type"] as const) if (f[k]) p.set(k, f[k]!);
    return getJSON<AnomalyList>(`/api/anomalies?${p.toString()}`);
  },
  alerts: (source: string, status: "active" | "resolved" | "all" = "all", hours = 168) =>
    getJSON<{ source: string; items: AlertItem[] }>(`/api/alerts?source=${source}&status=${status}&hours=${hours}`),
  alert: (id: string) => getJSON<AlertDetail>(`/api/alerts/${id}`),
  bulletin: (source: string) => getJSON<{ source: string; bulletin: Insight | null }>(`/api/insights/bulletin/latest?source=${source}`),
  generateBulletin: async (source: string) => {
    const r = await fetch(`/api/insights/bulletin?source=${source}`, { method: "POST" });
    if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
    return (await r.json()) as { queued: boolean };
  },
  regenerateInsight: async (id: string) => {
    const r = await fetch(`/api/alerts/${id}/insight`, { method: "POST" });
    if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
    return (await r.json()) as { queued: boolean };
  },
  alertRules: () => getJSON<HazardRules>("/api/alerts/rules"),
  anomalyHeatmap: (source: string, hours = 72) => getJSON<AnomalyHeatmap>(`/api/anomalies/heatmap?source=${source}&hours=${hours}`),
  anomalySummary: (source: string, hours = 24) => getJSON<AnomalySummary>(`/api/anomalies/summary?source=${source}&hours=${hours}`),
  detectorEval: () => getJSON<DetectorEvalResponse>("/api/eval/detectors"),
  health: () => getJSON<HealthResponse>("/api/health"),
  pipeline: () => getJSON<PipelineResponse>("/api/system/pipeline"),
  replay: () => getJSON<ReplayResponse>("/api/replay"),
  aiStatus: () => getJSON<{ enabled: boolean; model?: string; max_per_hour?: number }>("/api/ai/status"),
  replayStart: (event: string, speed: number) => postJSON<{ queued: boolean }>("/api/replay/start", { event, speed }),
  replayControl: (action: "pause" | "resume" | "stop" | "speed", speed?: number) =>
    postJSON<{ queued: boolean }>("/api/replay/control", { action, speed }),
  simInject: (body: { station_id: string; metric: string; anomaly_type: string; magnitude?: number | null; minutes?: number | null }) =>
    postJSON<{ queued: boolean }>("/api/simulator/inject", body),
  geo: () => getJSON<VnGeo>("/geo/vn34.json"),
};

// ---- Ranh giới 34 tỉnh/thành (từ 7/2025), đã đơn giản hoá: scripts/build_vn_geo.py
export interface ProvinceProps {
  name: string;
  code: string;
  kind: string;
  merged: string;
  area_km2: number;
  population: number;
  lx: number;
  ly: number;
}
export interface VnGeo {
  provinces: FeatureCollection<MultiPolygon, ProvinceProps>;
  borders: FeatureCollection<MultiLineString>;
  outline: FeatureCollection<MultiLineString>;
}
