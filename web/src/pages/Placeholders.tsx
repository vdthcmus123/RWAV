// Các màn hình sẽ hoàn thiện ở các tuần sau: hiển thị rõ phạm vi, không dùng số liệu giả.
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Icon, type IconName } from "../components/Icons";
import { Panel } from "../components/ui";
import { api } from "../lib/api";
import { ago } from "../lib/metrics";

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
