import { useQuery } from "@tanstack/react-query";
import { LiveFeed } from "../components/panels";
import { Panel, Skeleton } from "../components/ui";
import { api } from "../lib/api";
import { useNow, useStations } from "../lib/hooks";
import { ago, fmtNumber, fmtTime } from "../lib/metrics";
import { useStore } from "../store";

const STALE_MIN: Record<string, number> = { open_meteo: 90, simulator: 2, replay: 10 };

function Dot({ ok, warn }: { ok: boolean; warn?: boolean }) {
  return <span className={`inline-block h-2.5 w-2.5 rounded-full ${ok ? "bg-emerald-400" : warn ? "bg-amber-400" : "bg-rose-500"}`} />;
}

export function SystemPage() {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 10_000, retry: 0 });
  const sum = useQuery({ queryKey: ["summary"], queryFn: api.summary, refetchInterval: 10_000 });
  const { ws, messages, lastMessageAt, source } = useStore();
  const now = useNow(5000);
  const stations = useStations();
  const src = sum.data?.sources ?? [];
  const fresh = (s: { source: string; latest: string | null }) =>
    s.latest !== null && (now - new Date(s.latest).getTime()) / 60000 < (STALE_MIN[s.source] ?? 60);

  const nodes: { name: string; desc: string; ok: boolean | null }[] = [
    { name: "ingestor", desc: "Open-Meteo → raw.*", ok: src.some((s) => s.source === "open_meteo" && fresh(s)) },
    { name: "simulator", desc: "giả lập → raw.*", ok: src.some((s) => s.source === "simulator" && fresh(s)) ? true : null },
    { name: "Kafka", desc: "raw · clean · dlq", ok: null },
    { name: "qc-processor", desc: "raw.* → clean.observations", ok: src.length ? true : null },
    { name: "anomaly-processor", desc: "clean → anomalies (D1·D2·D3·D8)", ok: null },
    { name: "db-sink", desc: "clean + anomalies → TimescaleDB", ok: health.data?.db ?? null },
    { name: "API + Redis", desc: "REST · WebSocket", ok: health.data ? health.data.redis : false },
    { name: "Web", desc: `WebSocket ${ws === "open" ? "mở" : ws === "connecting" ? "đang kết nối" : "đóng"}`, ok: ws === "open" },
  ];

  return (
    <div className="space-y-3 p-3">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          { label: "API", value: health.isError ? "Mất kết nối" : health.data?.status === "ok" ? "Hoạt động" : health.data ? "Suy giảm" : "…", ok: health.data?.status === "ok" },
          { label: "TimescaleDB", value: health.data ? (health.data.db ? "OK" : "Lỗi") : "…", ok: !!health.data?.db },
          { label: "Redis", value: health.data ? (health.data.redis ? "OK" : "Lỗi") : "…", ok: !!health.data?.redis },
          { label: "Client WebSocket", value: String(health.data?.ws_clients ?? "–"), ok: (health.data?.ws_clients ?? 0) > 0 },
        ].map((c) => (
          <div key={c.label} className="rounded-xl border border-white/[0.07] bg-panel px-4 py-3">
            <p className="flex items-center gap-2 text-[11px] uppercase tracking-wide text-slate-400"><Dot ok={c.ok} /> {c.label}</p>
            <p className="mt-1.5 text-xl font-semibold text-white">{c.value}</p>
          </div>
        ))}
      </div>

      <Panel title="Pipeline" subtitle="Xanh: có dữ liệu mới · xám: không chạy / chưa đo được · đo từ bảng observations và /api/health">
        <div className="flex flex-wrap items-center gap-2 py-2">
          {nodes.map((n, i) => (
            <div key={n.name} className="flex items-center gap-2">
              <div className={`rounded-lg border px-3 py-2 ${n.ok === true ? "border-emerald-400/40 bg-emerald-400/[0.06]" : n.ok === false ? "border-rose-400/40 bg-rose-400/[0.06]" : "border-white/10 bg-white/[0.02]"}`}>
                <p className="text-[13px] font-medium text-slate-100">{n.name}</p>
                <p className="text-[11px] text-slate-400">{n.desc}</p>
              </div>
              {i < nodes.length - 1 && <span className="text-slate-600">→</span>}
            </div>
          ))}
        </div>
      </Panel>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[1.4fr_1fr]">
        <Panel title="Dữ liệu ghi vào DB trong 1 giờ qua" subtitle="Theo nguồn (GET /api/system/summary, làm mới mỗi 10 giây)">
          {sum.isLoading ? <Skeleton className="h-24" /> : (
            <table className="w-full text-sm tabular-nums">
              <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                <tr><th className="py-1.5 font-medium">Nguồn</th><th className="text-right font-medium">Bản ghi</th><th className="text-right font-medium">Điểm</th>
                  <th className="text-right font-medium">QC nghi vấn</th><th className="text-right font-medium">Mới nhất</th></tr>
              </thead>
              <tbody>
                {src.map((s) => (
                  <tr key={s.source} className="border-t border-white/[0.06]">
                    <td className="py-2"><span className="flex items-center gap-2"><Dot ok={fresh(s)} warn />{s.source}</span></td>
                    <td className="text-right">{fmtNumber(s.n, 0)}</td>
                    <td className="text-right">{s.stations}</td>
                    <td className="text-right">{s.suspect} <span className="text-slate-500">({fmtNumber(s.n ? (100 * s.suspect) / s.n : 0, 2)}%)</span></td>
                    <td className="text-right text-slate-300">{fmtTime(s.latest)} <span className="text-slate-500">· {ago(s.latest, now)}</span></td>
                  </tr>
                ))}
                {!src.length && <tr><td colSpan={5} className="py-4 text-center text-slate-500">Không có bản ghi nào trong 1 giờ qua</td></tr>}
              </tbody>
            </table>
          )}
        </Panel>
        <div className="space-y-3">
        <Panel title="Trình duyệt này" subtitle="Kết nối realtime của trang">
          <dl className="grid grid-cols-2 gap-y-2 text-sm">
            <dt className="text-slate-400">Nguồn đang xem</dt><dd className="text-right text-slate-100">{source}</dd>
            <dt className="text-slate-400">WebSocket</dt><dd className="text-right text-slate-100">{ws}</dd>
            <dt className="text-slate-400">Bản tin đã nhận</dt><dd className="text-right tabular-nums text-slate-100">{fmtNumber(messages, 0)}</dd>
            <dt className="text-slate-400">Bản tin gần nhất</dt><dd className="text-right text-slate-100">{lastMessageAt ? ago(new Date(lastMessageAt).toISOString(), now) : "–"}</dd>
          </dl>
          <p className="mt-3 text-xs text-slate-500">Throughput theo topic, consumer lag và latency p50/p95 (Prometheus) sẽ bổ sung ở tuần 12.</p>
        </Panel>
        <Panel className="h-[420px]" title="Luồng cập nhật realtime" subtitle="Bản tin mới nhất qua WebSocket" bodyClass="overflow-auto">
          <LiveFeed stations={stations.data ?? []} />
        </Panel>
        </div>
      </div>
    </div>
  );
}
