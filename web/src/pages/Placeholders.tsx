// Các màn hình sẽ hoàn thiện ở các tuần sau: hiển thị rõ phạm vi, không dùng số liệu giả.
import { useQuery } from "@tanstack/react-query";
import { useMemo, type ReactNode } from "react";
import { Icon, type IconName } from "../components/Icons";
import { AqiPill, Panel } from "../components/ui";
import { api } from "../lib/api";
import { useStations } from "../lib/hooks";
import { ago, fmtNumber } from "../lib/metrics";
import { useStore } from "../store";

function Soon({ icon, week, title, children }: { icon: IconName; week: string; title: string; children: ReactNode }) {
  return (
    <Panel bodyClass="flex items-start gap-4 pt-4">
      <div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-sky-500/10 text-sky-300"><Icon name={icon} size={22} /></div>
      <div>
        <p className="text-sm font-semibold text-white">{title} <span className="ml-1 rounded bg-white/[0.06] px-1.5 py-0.5 text-[11px] font-normal text-slate-400">{week}</span></p>
        <div className="mt-1 text-[13px] leading-relaxed text-slate-400">{children}</div>
      </div>
    </Panel>
  );
}

function Table({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <table className="w-full text-[13px]">
      <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
        <tr>{head.map((h) => <th key={h} className="py-1.5 pr-3 font-medium">{h}</th>)}</tr>
      </thead>
      <tbody>{rows.map((r, i) => <tr key={i} className="border-t border-white/[0.06]">{r.map((c, j) => <td key={j} className="py-2 pr-3 text-slate-300">{c}</td>)}</tr>)}</tbody>
    </table>
  );
}

const SEV: Record<string, string> = { low: "bg-amber-300/15 text-amber-200", medium: "bg-orange-400/15 text-orange-200", high: "bg-rose-500/20 text-rose-200", extreme: "bg-fuchsia-500/20 text-fuchsia-200", info: "bg-sky-400/15 text-sky-200" };
const Sev = ({ s }: { s: string }) => <span className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${SEV[s] ?? SEV.info}`}>{s}</span>;

// ------------------------------------------------------------------ Cảnh báo
export function Alerts() {
  const stations = useStations();
  const latest = useStore((s) => s.latest);
  const checks = useMemo(() => {
    const rules = [
      { name: "Nắng nóng (tham khảo nhiệt độ hiện tại ≥ 35 °C)", sev: "low", test: (m: Record<string, unknown>) => (m.temperature_2m as number) >= 35, show: (m: Record<string, unknown>) => `${fmtNumber(m.temperature_2m as number, 1)} °C` },
      { name: "Gió mạnh (gió giật ≥ 62 km/h, cấp 8)", sev: "medium", test: (m: Record<string, unknown>) => (m.wind_gusts_10m as number) >= 62, show: (m: Record<string, unknown>) => `${fmtNumber(m.wind_gusts_10m as number, 0)} km/h` },
      { name: "Không khí Xấu trở lên (AQI ≥ 151)", sev: "medium", test: (m: Record<string, unknown>) => (m.aqi as number) >= 151, show: (m: Record<string, unknown>) => <AqiPill v={m.aqi as number} size="sm" /> },
      { name: "Lạnh (tham khảo nhiệt độ hiện tại ≤ 13 °C)", sev: "medium", test: (m: Record<string, unknown>) => typeof m.temperature_2m === "number" && (m.temperature_2m as number) <= 13, show: (m: Record<string, unknown>) => `${fmtNumber(m.temperature_2m as number, 1)} °C` },
    ];
    return rules.map((r) => ({ ...r, hits: (stations.data ?? []).filter((s) => { const m = latest[s.station_id]?.metrics; return m && r.test(m); }) }));
  }, [stations.data, latest]);

  return (
    <div className="grid grid-cols-1 gap-3 p-3 xl:grid-cols-[1.2fr_1fr]">
      <div className="space-y-3">
        <Soon icon="alert" week="Tuần 8" title="alert-manager chưa chạy">
          Cảnh báo chính thức sẽ do <code className="text-slate-300">alert-manager</code> sinh từ topic <code className="text-slate-300">anomalies</code> và số liệu:
          gom nhóm theo hazard + vùng, cooldown 3 giờ, hysteresis khi đóng, chỉ thông báo khi mở / leo thang / kết thúc. Trang này sẽ có danh sách theo trạng thái,
          timeline vòng đời, Insight Card và bản đồ vùng ảnh hưởng.
        </Soon>
        <Panel title="Kiểm tra nhanh theo số liệu hiện tại" subtitle="Áp ngưỡng tức thời lên số liệu mới nhất — chỉ để xem trước, chưa phải cảnh báo (cảnh báo thật xét Tmax/Tavg ngày, mưa 24 giờ…)">
          <div className="space-y-3">
            {checks.map((c) => (
              <div key={c.name}>
                <p className="flex items-center gap-2 text-[13px] text-slate-200"><Sev s={c.sev} /> {c.name}
                  <span className="ml-auto text-xs tabular-nums text-slate-400">{c.hits.length} điểm</span></p>
                {c.hits.length > 0 && (
                  <ul className="mt-1.5 flex flex-wrap gap-1.5">
                    {c.hits.map((s) => (
                      <li key={s.station_id}><a href={`#/station/${s.station_id}`} className="flex items-center gap-1.5 rounded-md border border-white/10 px-2 py-1 text-xs text-slate-200 hover:bg-white/[0.06]">
                        {s.name} <span className="tabular-nums text-slate-400">{c.show(latest[s.station_id]!.metrics)}</span></a></li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>
        </Panel>
      </div>
      <div className="space-y-3">
        <Panel title="Ngưỡng hazard (hazard_rules.yaml)" subtitle="Theo QĐ 18/2021/QĐ-TTg (nắng nóng, rét) và VN_AQI (QĐ 1459/QĐ-TCMT)">
          <Table head={["Hazard", "Điều kiện", "Mức"]} rows={[
            ["Nắng nóng", "Tmax 35 – < 37 °C", <Sev s="low" />],
            ["Nắng nóng gay gắt", "Tmax 37 – < 39 °C", <Sev s="medium" />],
            ["Nắng nóng đặc biệt gay gắt", "Tmax ≥ 39 °C", <Sev s="high" />],
            ["Rét đậm", "Tavg ngày ≤ 15 °C", <Sev s="medium" />],
            ["Rét hại", "Tavg ngày ≤ 13 °C", <Sev s="high" />],
            ["Mưa lớn / rất lớn", "Mưa 24 giờ ≥ 50 / ≥ 100 mm", <><Sev s="medium" /> <Sev s="high" /></>],
            ["Gió mạnh", "Gió giật ≥ 62 km/h (cấp 8)", <Sev s="medium" />],
            ["Không khí", "AQI 151–200 / 201–300 / > 300", <><Sev s="medium" /> <Sev s="high" /> <Sev s="extreme" /></>],
            ["Bất thường mạnh", "|z| > 3 kéo dài ≥ 24 giờ", <Sev s="info" />],
          ]} />
        </Panel>
        <Panel title="Vòng đời cảnh báo">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {["Open", "Escalated", "Resolved"].map((s, i) => (
              <span key={s} className="flex items-center gap-2">
                <span className={`rounded-full border px-3 py-1 ${i === 0 ? "border-amber-300/40 text-amber-200" : i === 1 ? "border-rose-400/40 text-rose-200" : "border-emerald-400/40 text-emerald-200"}`}>{s}</span>
                {i < 2 && <span className="text-slate-500">→</span>}
              </span>
            ))}
          </div>
          <p className="mt-2 text-xs text-slate-500">Open → Escalated khi mức độ tăng hoặc lan rộng; đóng khi không thoả điều kiện liên tục ≥ 2 giờ (hysteresis).</p>
        </Panel>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Bất thường
export function Anomalies() {
  return (
    <div className="grid grid-cols-1 gap-3 p-3 xl:grid-cols-2">
      <div className="space-y-3">
        <Soon icon="anomaly" week="Tuần 7" title="anomaly-processor đang được xây dựng">
          Bộ lọc vùng / biến / detector / loại, heatmap trạm × thời gian và bảng chi tiết sẽ đọc từ <code className="text-slate-300">GET /api/anomalies</code>.
          Hiện có thể xem độ lệch so với khí hậu nền ở trang <a className="text-sky-300 underline" href="#/station/VN-HN-001">Địa điểm</a> (tooltip hiện z-score).
        </Soon>
        <Panel title="Ba tầng bất thường">
          <Table head={["Tầng", "Câu hỏi", "Xử lý ở"]} rows={[
            ["1. Lỗi dữ liệu", "Dữ liệu có đáng tin không?", <code>qc-processor</code>],
            ["2. Bất thường khí tượng", "Khác thường so với chính nơi đó, mùa đó, giờ đó?", <code>anomaly-processor</code>],
            ["3. Nguy hiểm", "Có gây tác động, cần cảnh báo không?", <code>alert-manager</code>],
          ]} />
        </Panel>
      </div>
      <Panel title="Các detector" subtitle="D1, D2, D3, D8 làm ở tuần 7; D6 (river) ở tuần 9">
        <Table head={["#", "Phương pháp", "Ý tưởng"]} rows={[
          ["D1", "Ngưỡng cố định", "So với ngưỡng tuyệt đối"],
          ["D2", "Climatology z-score", "z = (x − mean[m,h]) / std[m,h], |z| > 3"],
          ["D3", "Percentile", "x > p99 hoặc < p01 của khí hậu nền"],
          ["D4", "EWMA / CUSUM", "Bắt drift, level shift"],
          ["D5", "STL residual", "Tách xu hướng + mùa, xét phần dư"],
          ["D6", "Half-Space Trees", "ML online trên stream, đa biến"],
          ["D7", "Isolation Forest", "ML batch, huấn luyện định kỳ"],
          ["D8", "Persistent anomaly", "z > 2 liên tục ≥ N giờ (đợt nóng/lạnh)"],
        ]} />
      </Panel>
    </div>
  );
}

// ------------------------------------------------------------------ AI Analyst
const QUESTIONS = ["Hôm nay nơi nào nóng bất thường nhất so với cùng kỳ?", "Chất lượng không khí Hà Nội 3 ngày qua thế nào?",
  "So sánh lượng mưa Huế và Đà Nẵng tuần này", "Có đợt rét nào đang diễn ra ở Bắc Bộ không?", "Vì sao AQI ở Biên Hòa tăng chiều nay?"];
export function Analyst() {
  return (
    <div className="grid grid-cols-1 gap-3 p-3 xl:grid-cols-[1.3fr_1fr]">
      <Panel className="min-h-[420px]" title="Trợ lý phân tích (tiếng Việt)" subtitle="Câu trả lời sẽ kèm biểu đồ/bảng và danh sách tool đã gọi để kiểm chứng">
        <div className="flex h-full flex-col">
          <div className="flex-1 space-y-2">
            <p className="text-xs text-slate-500">Câu hỏi gợi ý:</p>
            <div className="flex flex-wrap gap-2">
              {QUESTIONS.map((q) => <span key={q} className="rounded-full border border-white/10 px-3 py-1.5 text-xs text-slate-300">{q}</span>)}
            </div>
          </div>
          <div className="mt-4 flex items-center gap-2 rounded-xl border border-white/10 bg-black/20 px-3 py-2.5 text-sm text-slate-500">
            <Icon name="ai" size={16} /> Chat sẽ bật ở tuần 11 (POST /api/ai/chat, SSE streaming)
          </div>
        </div>
      </Panel>
      <div className="space-y-3">
        <Soon icon="ai" week="Tuần 10–11" title="Lớp AI chưa bật">
          Nguyên tắc: số liệu đến từ DB, LLM chỉ diễn giải; tool-calling có kiểm soát (không tự viết SQL); mọi insight kèm bằng chứng; prompt có phiên bản.
        </Soon>
        <Panel title="Bộ tool cho LLM">
          <ul className="space-y-1 text-[13px] text-slate-300">
            {["get_current_conditions", "get_timeseries", "compare_to_baseline", "get_anomalies", "get_active_alerts", "get_alert_detail", "top_extremes", "find_similar_events", "get_insight_facts"]
              .map((t) => <li key={t}><code className="text-sky-200">{t}</code></li>)}
          </ul>
        </Panel>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Replay & Simulator
export function Replay() {
  const sum = useQuery({ queryKey: ["summary"], queryFn: api.summary, refetchInterval: 15_000 });
  const sim = sum.data?.sources.find((s) => s.source === "simulator");
  return (
    <div className="grid grid-cols-1 gap-3 p-3 xl:grid-cols-2">
      <div className="space-y-3">
        <Soon icon="replay" week="Tuần 12" title="Replayer và điều khiển kịch bản">
          Chọn sự kiện lịch sử (bão Yagi 9/2024, đợt nóng 2023…), tốc độ phát ×60 – ×3600, play/pause và chọn kịch bản bất thường có nhãn
          (spike, drift, stuck, heatwave) qua <code className="text-slate-300">POST /api/replay</code> và <code className="text-slate-300">POST /api/simulator/scenario</code>.
        </Soon>
        <Panel title="Simulator hiện tại">
          <p className="text-[13px] text-slate-300">
            Trạng thái: {sim ? <span className="text-emerald-300">đang chạy · {sim.stations} điểm · bản tin cuối {ago(sim.latest)}</span>
              : <span className="text-slate-400">không có dữ liệu giả lập trong 1 giờ qua</span>}
          </p>
          <pre className="mt-3 overflow-auto rounded-lg bg-black/30 p-3 text-xs text-slate-300">{`docker compose --profile sim up -d simulator   # bật
docker compose stop simulator                  # tắt
python scripts/inject_faults.py                # bơm lỗi có nhãn để kiểm tra QC`}</pre>
          <p className="mt-2 text-xs text-slate-500">Bật xong, chọn “Giả lập” ở góc trên để xem luồng dữ liệu mỗi 10 giây.</p>
        </Panel>
      </div>
      <Panel title="Sự kiện dự kiến cho replay">
        <Table head={["Sự kiện", "Thời gian", "Điểm nhấn"]} rows={[
          ["Bão Yagi (số 3)", "9/2024", "Gió giật mạnh Quảng Ninh – Hải Phòng, mưa lớn diện rộng Bắc Bộ"],
          ["Đợt nắng nóng", "4–5/2023", "Tmax kỷ lục ở Bắc Trung Bộ, Tây Bắc"],
          ["Đợt rét hại", "1/2016", "Nhiệt độ rất thấp ở vùng núi phía Bắc"],
          ["Ô nhiễm bụi mùa khô", "12/2023 – 1/2024", "PM2.5 cao kéo dài ở Hà Nội"],
        ]} />
      </Panel>
    </div>
  );
}
