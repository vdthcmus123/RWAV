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

export interface NationalPoint {
  t: string;
  stations: number;
  precip_stations: number;
  [k: string]: number | string | null;
}

export interface NationalResponse {
  source: string;
  hours: number;
  points: NationalPoint[];
}

export interface ForecastHour {
  t: string;
  temperature_2m: number | null;
  apparent_temperature: number | null;
  relative_humidity_2m: number | null;
  precipitation: number | null;
  precipitation_probability: number | null;
  weather_code: number | null;
  wind_speed_10m: number | null;
  wind_gusts_10m: number | null;
  wind_direction_10m: number | null;
  uv_index: number | null;
}

export interface ForecastDay {
  date: string;
  weather_code: number | null;
  temperature_2m_max: number | null;
  temperature_2m_min: number | null;
  precipitation_sum: number | null;
  precipitation_probability_max: number | null;
  wind_gusts_10m_max: number | null;
  uv_index_max: number | null;
  aqi_max: number | null;
  pm25_mean: number | null;
}

export interface ForecastAir {
  t: string;
  pm2_5: number | null;
  pm10: number | null;
  aqi: number | null;
  level: string | null;
}

export interface ForecastResponse {
  station_id: string;
  name: string;
  generated_at: string;
  timezone: string;
  elevation: number | null;
  hourly: ForecastHour[];
  daily: ForecastDay[];
  air: ForecastAir[];
  air_error: string | null;
}

export interface SummaryResponse {
  generated_at: string;
  ws_clients: number;
  sources: { source: string; n: number; stations: number; latest: string | null; suspect: number }[];
}

export interface HealthResponse {
  status: "ok" | "degraded";
  db: boolean;
  redis: boolean;
  ws_clients: number;
  time: string;
}

export interface LiveMessage {
  type: "observation" | "system" | "anomaly" | "alert" | "insight" | "replay";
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

export type Source = "open_meteo" | "simulator" | "replay";

export type AnomalyType = "spike" | "drift" | "level_shift" | "persistent" | "stuck" | "unknown";

export interface AnomalyItem {
  anomaly_id: string;
  station_id: string;
  source: string;
  event_time: string;
  metric: string;
  value: number;
  expected: number;
  deviation: number;
  score: number | null;
  anomaly_type: AnomalyType;
  detectors: Record<string, number>;
}

export interface AnomalyList {
  source: string;
  hours: number;
  items: AnomalyItem[];
}

export interface AnomalyHeatmap {
  source: string;
  hours: number;
  cells: { station_id: string; t: string; n: number; max_dev: number; max_score: number }[];
}

export interface AnomalySummary {
  source: string;
  hours: number;
  groups: { metric: string; anomaly_type: AnomalyType; n: number; stations: number; max_score: number }[];
}

// ---- Đánh giá detector (tuần 9)
export type DetectorKey = "d1" | "d2" | "d3" | "d4" | "d6" | "d7" | "d8" | "rules" | "ensemble" | "pipeline";
export type InjectedType = "spike" | "level_shift" | "drift" | "stuck" | "persistent";

export interface DetectorMetrics {
  precision?: number;
  recall?: number;
  f1?: number;
  event_precision: number;
  event_recall: number;
  event_f1: number;
  delay_h?: number | null;
  delay_min?: number | null;
  fp_per_station_day: number | null;
  alarms: number;
  false_alarms: number;
  events: number;
  events_detected?: number;
  recall_by_type: Partial<Record<InjectedType, number | null>>;
  recall_qc_by_type?: Partial<Record<InjectedType, number | null>>;
  recall_with_qc?: number;
  throughput?: number | null;
}

export interface DetectorRow {
  detector: DetectorKey;
  label: string;
  metrics: DetectorMetrics;
}

export interface DetectorEvalResponse {
  offline: null | {
    run_id: string;
    created_at: string;
    meta: {
      val_year?: number; test_year?: number; stations?: string[]; labels_test?: number; label_counts?: Record<string, number>;
      records_test?: number; every_days?: number; thresholds?: Record<string, number>; throughput?: Record<string, number>;
      ensemble?: { weights: Record<string, number>; vote: number };
    };
    validation: DetectorRow[];
    test: DetectorRow[];
  };
  online: null | { run_id: string; created_at: string; label: string; metrics: DetectorMetrics; meta: { hours?: number; stations?: number } };
  config: null | { mode?: string; ensemble?: { weights?: Record<string, number>; vote?: number } };
}

export type Severity = "info" | "low" | "medium" | "high" | "extreme";
export type AlertStatus = "open" | "escalated" | "resolved";
export type HazardType = "heat" | "cold" | "heavy_rain" | "strong_wind" | "air_quality" | "storm" | "anomaly";

export interface AlertItem {
  alert_id: string;
  source: string;
  hazard_type: HazardType;
  severity: Severity;
  status: AlertStatus;
  region: string;
  title: string;
  station_ids: string[];
  started_at: string;
  updated_at: string;
  resolved_at: string | null;
  peak_value: number | null;
  peak_station_id: string | null;
  summary: string;
}

export interface AlertHistory {
  changed_at: string;
  old_status: AlertStatus | null;
  new_status: AlertStatus;
  old_severity: Severity | null;
  new_severity: Severity;
}

export interface AlertDetail extends AlertItem {
  history: AlertHistory[];
  insight?: Insight | null;
}

// ---- Insight Card (tuần 10)
export interface InsightContent {
  title: string;
  what: string;
  context: string;
  why: string;
  impact: string;
  recommendation: string;
  confidence: "low" | "medium" | "high";
  fact_ids: number[];
  alert_title?: string;
  alert_status?: AlertStatus;
}

export interface InsightEvidence {
  tool: string;
  args: Record<string, unknown>;
  result: Record<string, unknown>;
}

export interface BulletinContent {
  title: string;
  headline: string;
  temperature: string;
  rain: string;
  air: string;
  alerts: string;
  outlook: string;
  advice: string;
}

export interface Insight {
  insight_id: string;
  alert_id: string | null;
  created_at: string;
  content: InsightContent & Partial<BulletinContent>;
  model: string | null;
  prompt_version: string | null;
  source: string | null;
  severity: Severity | null;
  mode: "llm" | "template" | null;
  verified: boolean | null;
  meta: { fallback_reason?: string | null; issues?: string[]; requests?: number; latency_ms?: number;
    usage?: { total_tokens?: number } } | null;
  evidence?: InsightEvidence[];
}

export interface HazardRuleCfg {
  label: string;
  input: string;
  unit: string;
  direction: "high" | "low";
  margin: number;
  hold_minutes: number;
  levels: { threshold: number; severity: Severity; label: string }[];
}

export interface HazardRules {
  cooldown_minutes: number;
  hazards: Record<string, HazardRuleCfg>;
}

// ---- Phát lại & giám sát (tuần 12)
export interface ReplayEvent {
  id: string;
  name: string;
  period: string;
  start: string;
  end: string;
  hours: number;
  warmup_hours: number;
  speed: number;
  metric: string;
  focus: string[];
  description: string;
  highlights: string[];
  stations_available: number | null;
  stations_total: number | null;
  focus_available: string[];
}

export type ReplayStatus = "idle" | "loading" | "warmup" | "playing" | "paused" | "finished" | "stopped" | "error";

export interface ReplayState {
  status: ReplayStatus;
  event?: string;
  name?: string;
  period?: string;
  start?: string;
  end?: string;
  hours_total?: number;
  hours_done?: number;
  warmup_hours?: number;
  stations?: number;
  focus?: string[];
  metric?: string;
  clock?: string | null;
  progress?: number;
  sent?: number;
  speed?: number;
  message?: string;
  started_at?: string;
  updated_at?: string;
}

export interface ReplayResponse {
  online: boolean;
  events: ReplayEvent[];
  state: ReplayState;
  clock: string | null;
}

export interface PipelineGroup {
  group: string;
  state: string | null;
  members: number | null;
  lag: Record<string, number>;
  lag_total: number;
}

export interface LatencyStats {
  n: number;
  p50: number | null;
  p95: number | null;
  max: number | null;
}

export interface PipelineResponse {
  available: boolean;
  generated_at?: string;
  interval_s?: number;
  topics?: { topic: string; rate: number | null; total: number }[];
  groups?: PipelineGroup[];
  latency?: LatencyStats & { by_source: Record<string, LatencyStats> };
  dlq_ratio?: number | null;
  history?: { t: string; rates: Record<string, number | null>; lag: Record<string, number>; p50: number | null; p95: number | null }[];
  db: { alerts_open?: Record<string, number>; anomalies_1h?: Record<string, number>; insights_24h?: Record<string, number> };
  ai: { llm_calls: number; llm_tokens: number; chats: number };
  ws_clients: number;
}
