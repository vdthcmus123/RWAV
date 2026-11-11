// Lớp AI phía web (tuần 10–11): đọc luồng SSE của /api/ai/*, tóm tắt kết quả tool cho người đọc.
export interface ToolEvent {
  id: number;
  name: string;
  args: Record<string, unknown>;
  result?: Record<string, unknown>;
}

export type AiEvent =
  | { type: "question"; text: string }
  | { type: "text"; text: string }
  | { type: "tool_call"; id: number; name: string; args: Record<string, unknown> }
  | { type: "tool_result"; id: number; name: string; args: Record<string, unknown>; result: Record<string, unknown> }
  | { type: "verify"; ok: boolean; checked: number; unmatched: string[] }
  | { type: "done"; model: string; prompt_version: string; usage: { total_tokens?: number }; requests: number; latency_ms: number; tools: string[] }
  | { type: "error"; message: string };

/** Gửi POST và đọc luồng `data: {...}\n\n`; gọi onEvent cho từng sự kiện. Ném lỗi khi HTTP không 200. */
export async function streamAi(url: string, body: unknown, onEvent: (e: AiEvent) => void, signal?: AbortSignal): Promise<void> {
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify(body),
    signal,
  });
  if (!r.ok || !r.body) {
    let detail = "";
    try {
      detail = ((await r.json()) as { detail?: string }).detail ?? "";
    } catch {
      /* không phải JSON */
    }
    throw new Error(detail || `${r.status} ${r.statusText}`);
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      const data = block.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trim()).join("");
      if (!data) continue;
      try {
        onEvent(JSON.parse(data) as AiEvent);
      } catch {
        /* bỏ khối hỏng */
      }
    }
  }
}

export const TOOL_LABEL: Record<string, string> = {
  get_alert_detail: "Chi tiết cảnh báo",
  compare_to_baseline: "So với khí hậu nền",
  get_timeseries: "Chuỗi số liệu",
  get_insight_facts: "Phát hiện từ dữ liệu lịch sử",
  find_similar_events: "Cảnh báo tương tự trước đây",
  get_current_conditions: "Số liệu hiện tại",
  get_anomalies: "Bất thường gần đây",
  top_extremes: "Nơi cao/thấp nhất",
  get_active_alerts: "Cảnh báo đang mở",
  get_forecast: "Dự báo",
};

const METRIC_VI: Record<string, string> = {
  temperature_2m: "nhiệt độ", relative_humidity_2m: "độ ẩm", precipitation: "mưa", wind_speed_10m: "gió",
  wind_gusts_10m: "gió giật", surface_pressure: "áp suất", pm2_5: "PM2.5", pm10: "PM10", aqi: "AQI",
};

/** "So với khí hậu nền · Hà Nội, nhiệt độ" — nhãn ngắn cho một lần gọi tool. */
export function toolTitle(name: string, args: Record<string, unknown>): string {
  const where = (args.place ?? args.station ?? args.region ?? args.scope ?? "") as string;
  const metric = args.metric ? METRIC_VI[String(args.metric)] ?? String(args.metric) : "";
  const bits = [where, metric].filter(Boolean).join(", ");
  return `${TOOL_LABEL[name] ?? name}${bits ? ` · ${bits}` : ""}`;
}

export const vn = (v: unknown) => (typeof v === "number" ? v.toLocaleString("vi-VN", { maximumFractionDigits: 2 }) : String(v ?? "–"));

/** Một dòng tóm tắt kết quả tool cho người đọc (không in JSON thô). */
export function summarizeTool(tool: string, r: Record<string, unknown> | undefined): string {
  if (!r) return "";
  if (r.error) return `lỗi: ${String(r.error)}`;
  const u = (r.unit as string) ?? "";
  switch (tool) {
    case "compare_to_baseline":
      if (r.baseline_mean === undefined) return String(r.note ?? "");
      return `${r.period} (${r.time}): ${vn(r.value)} ${u} · trung bình nhiều năm ${vn(r.baseline_mean)} ${u} · chênh ${vn(r.diff)} ${u} · z = ${vn(r.z)} · ${String(r.band ?? "")}`;
    case "get_timeseries":
      return r.n ? `${vn(r.n)} mốc · thấp nhất ${vn(r.min)} ${u} (${r.min_time}) · cao nhất ${vn(r.max)} ${u} (${r.max_time}) · trung bình ${vn(r.mean)} ${u}` : String(r.note ?? "");
    case "get_alert_detail":
      return `${r.title} · ${vn(r.n_stations)} điểm · đỉnh ${vn(r.peak_value)} ${u} tại ${r.peak_station} · từ ${r.started}`;
    case "get_insight_facts": {
      const f = (r.facts as { fact_id: number; statement: string }[]) ?? [];
      return f.length ? f.slice(0, 3).map((x) => `#${x.fact_id} ${x.statement}`).join(" · ") + (f.length > 3 ? ` · … (+${f.length - 3})` : "") : "không có";
    }
    case "find_similar_events":
      return `${vn(r.count)} cảnh báo cùng loại`;
    case "top_extremes": {
      const it = (r.items as { station: string; value: number }[]) ?? [];
      return `${r.aggregate ?? ""}: ` + it.map((x) => `${x.station}: ${vn(x.value)} ${u}`).join(" · ");
    }
    case "get_anomalies":
      return `${vn(r.count)} sự kiện bất thường`;
    case "get_active_alerts":
      return `${vn(r.count)} cảnh báo đang mở`;
    case "get_current_conditions": {
      const st = (r.stations as { station: string; time: string; temperature_c?: number; pm2_5?: number }[]) ?? [];
      return st.length ? st.map((x) => `${x.station} (${x.time}): ${vn(x.temperature_c)} °C, PM2.5 ${vn(x.pm2_5)}`).join(" · ") : String(r.note ?? "");
    }
    case "get_forecast": {
      const d = (r.days as { date: string; temp_min_c: number; temp_max_c: number; rain_prob_pct: number }[]) ?? [];
      return `${r.station}: ` + d.map((x) => `${x.date} ${vn(x.temp_min_c)}–${vn(x.temp_max_c)} °C, mưa ${vn(x.rain_prob_pct)}%`).join(" · ");
    }
    default:
      return JSON.stringify(r).slice(0, 200);
  }
}
