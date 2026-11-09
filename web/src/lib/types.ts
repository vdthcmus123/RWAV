export interface Station {
  station_id: string;
  name: string;
  province: string;
  region: string;
  region_code: string;
  lat: number;
  lon: number;
  elevation_m: number | null;
  kind: "province_center" | "grid" | "aqi_station";
}

export type Metrics = Record<string, number | null | undefined>;

export interface LatestItem {
  station_id: string;
  event_time: string | null;
  aq_time: string | null;
  qc_flag: string | null;
  metrics: Metrics;
}

export interface LatestResponse {
  source: string;
  generated_at: string;
  items: LatestItem[];
}

export interface SeriesPoint {
  t: string;
  v: number | null;
  mean: number | null;
  std: number | null;
  p05: number | null;
  p95: number | null;
  n: number;
}

export interface SeriesResponse {
  station_id: string;
  metric: string;
  source: string;
  bucket: "raw" | "hour" | "day";
  baseline: boolean;
  points: SeriesPoint[];
}

export interface LiveMessage {
  type: "observation" | "system" | "anomaly" | "alert";
  ts: string;
  data: {
    station_id?: string;
    source?: string;
    event_time?: string;
    qc_flag?: string | null;
    qc_reasons?: string[];
    metrics?: Metrics;
    [k: string]: unknown;
  };
}

export type Source = "open_meteo" | "simulator";
