// Cảnh báo (tuần 8): danh sách theo trạng thái, timeline vòng đời, điểm bị ảnh hưởng, ngưỡng đang áp dụng.
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { MiniMap } from "../components/MiniMap";
import { Empty, ErrorBox, Kpi, Panel, Segmented, Skeleton } from "../components/ui";
import { durationText, HazardIcon, SEVERITY, STATUS } from "../lib/alerts";
import { api } from "../lib/api";
import { useNow, useStationIndex } from "../lib/hooks";
import { ago, fmtNumber, fmtTime } from "../lib/metrics";
import { REGION_NAME } from "../lib/regions";
import { navigate, useRoute } from "../lib/router";
import type { AlertItem, HazardRules } from "../lib/types";
import { useStore } from "../store";

type Tab = "active" | "resolved" | "all";

export function Alerts() {
  const source = useStore((s) => s.source);
  const tick = useStore((s) => s.alertTick);
  const { query } = useRoute();
  const [tab, setTab] = useState<Tab>("active");
  const list = useQuery({ queryKey: ["alerts", source, "all", tick], queryFn: () => api.alerts(source, "all", 24 * 7), refetchInterval: 60_000 });
  const items = list.data?.items ?? [];
  const shown = items.filter((a) => (tab === "all" ? true : tab === "active" ? a.status !== "resolved" : a.status === "resolved"));
  const selectedId = query.get("id") ?? shown[0]?.alert_id ?? null;

  const k = useMemo(() => {
    const active = items.filter((a) => a.status !== "resolved");
    const top = active.reduce<AlertItem | null>((m, a) => (!m || SEVERITY[a.severity].rank > SEVERITY[m.severity].rank ? a : m), null);
    return { active: active.length, esc: active.filter((a) => a.status === "escalated").length, top,
      stations: new Set(active.flatMap((a) => a.station_ids)).size, resolved: items.length - active.length };
  }, [items]);

  return (
    <div className="space-y-3 p-3">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        <Kpi label="Đang diễn ra" value={k.active} sub="mở hoặc leo thang" accent={k.active ? STATUS.open.color : undefined} />
        <Kpi label="Leo thang" value={k.esc} sub="mức tăng hoặc lan rộng" accent={k.esc ? STATUS.escalated.color : undefined} />
        <Kpi label="Mức cao nhất" value={k.top ? SEVERITY[k.top.severity].label : "–"} accent={k.top ? SEVERITY[k.top.severity].color : undefined}
          sub={k.top ? `${k.top.title} · ${REGION_NAME[k.top.region] ?? k.top.region}` : "không có cảnh báo"} />
        <Kpi label="Điểm bị ảnh hưởng" value={k.stations} sub="trong các cảnh báo đang diễn ra" />
        <Kpi label="Đã kết thúc (7 ngày)" value={k.resolved} sub="sau khi qua ngưỡng hysteresis" accent={STATUS.resolved.color} />
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[440px_1fr]">
        <Panel title="Danh sách cảnh báo" subtitle="Gom theo hazard và vùng khí hậu · mới cập nhật trước"
          actions={<Segmented size="xs" label="Trạng thái" value={tab} onChange={setTab}
            options={[{ key: "active", label: "Đang diễn ra" }, { key: "resolved", label: "Đã kết thúc" }, { key: "all", label: "Tất cả" }]} />}
          className="xl:h-[calc(100dvh-56px-24px-104px)]" bodyClass="overflow-auto">
          {list.isError ? <ErrorBox error={list.error} /> : list.isLoading ? <Skeleton className="h-40" /> : !shown.length ? (
            <Empty title={tab === "resolved" ? "Chưa có cảnh báo nào kết thúc trong 7 ngày" : "Không có cảnh báo đang diễn ra"}
              hint={source === "replay" ? "Bơm kịch bản thử: python scripts/inject_hazards.py" : "alert-manager mở cảnh báo khi số liệu chạm ngưỡng ở bảng bên dưới"} />
          ) : (
            <ul className="space-y-2">
              {shown.map((a) => <AlertCard key={a.alert_id} a={a} selected={a.alert_id === selectedId} />)}
            </ul>
          )}
        </Panel>
        <div className="space-y-3">
          {selectedId ? <AlertDetailView id={selectedId} /> : <Panel><Empty title="Chọn một cảnh báo để xem chi tiết" /></Panel>}
        </div>
      </div>
      <RulesTable />
    </div>
  );
}

function AlertCard({ a, selected }: { a: AlertItem; selected: boolean }) {
  const sev = SEVERITY[a.severity];
  const now = useNow(30_000);
  const done = a.status === "resolved";
  return (
    <li>
      <button onClick={() => navigate(`/alerts?id=${a.alert_id}`)}
        className={`flex w-full gap-3 rounded-xl border p-3 text-left transition ${selected ? "border-white/25 bg-white/[0.06]" : "border-white/[0.07] hover:bg-white/[0.03]"} ${done ? "opacity-70" : ""}`}
        style={{ borderLeft: `3px solid ${done ? STATUS.resolved.color : sev.color}` }}>
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg" style={{ background: sev.bg }}>
          <HazardIcon type={a.hazard_type} color={sev.color} />
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-2">
            <span className="truncate text-sm font-semibold text-white">{a.title}</span>
            <span className="ml-auto shrink-0 rounded px-1.5 py-0.5 text-[10.5px] font-semibold" style={{ color: STATUS[a.status].color, background: "rgba(255,255,255,0.05)" }}>
              {STATUS[a.status].label}
            </span>
          </span>
          <span className="block text-xs text-slate-400">{REGION_NAME[a.region] ?? a.region} · {a.station_ids.length} điểm · mức {sev.label.toLowerCase()}</span>
          <span className="block text-[11px] text-slate-500">
            Bắt đầu {ago(a.started_at, now)} · {done ? `kéo dài ${durationText(a.started_at, a.resolved_at)}` : `cập nhật ${ago(a.updated_at, now)}`}
          </span>
        </span>
      </button>
    </li>
  );
}

function AlertDetailView({ id }: { id: string }) {
  const tick = useStore((s) => s.alertTick);
  const latest = useStore((s) => s.latest);
  const idx = useStationIndex();
  const rules = useQuery({ queryKey: ["alert-rules"], queryFn: api.alertRules, staleTime: 300_000 });
  const q = useQuery({ queryKey: ["alert", id, tick], queryFn: () => api.alert(id) });
  if (q.isError) return <Panel><ErrorBox error={q.error} /></Panel>;
  if (!q.data) return <Skeleton className="h-96" />;
  const a = q.data;
  const sev = SEVERITY[a.severity];
  const rule = rules.data?.hazards[a.hazard_type];
  const metricKey = rule?.input && ["temperature_2m", "wind_gusts_10m", "aqi"].includes(rule.input) ? rule.input : null;
  const stations = a.station_ids.map((sid) => idx[sid]).filter(Boolean);
  return (
    <>
      <Panel bodyClass="pt-4">
        <div className="flex flex-wrap items-start gap-4">
          <span className="grid h-12 w-12 place-items-center rounded-xl" style={{ background: sev.bg }}><HazardIcon type={a.hazard_type} size={24} color={sev.color} /></span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-xl font-semibold text-white">{a.title}</h2>
              <span className="rounded-md px-2 py-0.5 text-xs font-semibold" style={{ color: sev.color, background: sev.bg }}>Mức {sev.label.toLowerCase()}</span>
              <span className="rounded-md bg-white/[0.06] px-2 py-0.5 text-xs font-semibold" style={{ color: STATUS[a.status].color }}>{STATUS[a.status].label}</span>
            </div>
            <p className="mt-1 text-sm text-slate-300">{a.summary}</p>
            <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-1 text-xs sm:grid-cols-4">
              <div><dt className="text-slate-500">Vùng</dt><dd className="text-slate-200">{REGION_NAME[a.region] ?? a.region}</dd></div>
              <div><dt className="text-slate-500">Bắt đầu</dt><dd className="text-slate-200">{fmtTime(a.started_at)}</dd></div>
              <div><dt className="text-slate-500">{a.resolved_at ? "Kết thúc" : "Đã kéo dài"}</dt>
                <dd className="text-slate-200">{a.resolved_at ? `${fmtTime(a.resolved_at)} (${durationText(a.started_at, a.resolved_at)})` : durationText(a.started_at)}</dd></div>
              <div><dt className="text-slate-500">Đỉnh</dt><dd className="text-slate-200">{fmtNumber(a.peak_value, 1)} {rule?.unit ?? ""}
                {a.peak_station_id && <span className="text-slate-500"> · {idx[a.peak_station_id]?.name ?? a.peak_station_id}</span>}</dd></div>
            </dl>
          </div>
        </div>
      </Panel>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-[1fr_260px]">
        <Panel title="Điểm bị ảnh hưởng" subtitle={metricKey ? "Giá trị hiện tại của biến xét ngưỡng · bấm để mở điểm" : `Hazard theo ${rule?.input === "temp_mean_24h" ? "nhiệt độ trung bình 24 giờ" : rule?.input === "precip_sum_24h" ? "tổng mưa 24 giờ" : "sự kiện bất thường"} (tính ở alert-manager)`}
          bodyClass="max-h-[300px] overflow-auto">
          <ul className="divide-y divide-white/[0.06]">
            {stations.map((s) => {
              const v = metricKey ? latest[s.station_id]?.metrics?.[metricKey] : null;
              return (
                <li key={s.station_id}>
                  <a href={`#/station/${s.station_id}`} className="flex items-center gap-3 py-1.5 text-sm hover:bg-white/[0.03]">
                    <span className="flex-1 text-slate-100">{s.name}<span className="text-slate-500"> · {s.province}</span></span>
                    {s.station_id === a.peak_station_id && <span className="rounded bg-white/[0.06] px-1.5 text-[10.5px] text-slate-300">đỉnh</span>}
                    {metricKey && <span className="tabular-nums text-slate-300">{fmtNumber(v as number | null, 1)} {rule?.unit}</span>}
                  </a>
                </li>
              );
            })}
          </ul>
        </Panel>
        <Panel title="Vị trí">
          <div className="grid place-items-center">
            <MiniMap width={210} highlight={[...new Set(stations.map((s) => s.province))]}
              points={stations.map((s) => ({ lon: s.lon, lat: s.lat, color: sev.color, label: s.name }))} />
          </div>
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-[1fr_1fr]">
        <Panel title="Vòng đời" subtitle="Mở → Leo thang (mức tăng / lan rộng) → Kết thúc (hết ngưỡng liên tục ≥ thời gian giữ)">
          <ol className="relative ml-2 border-l border-white/10 pl-5">
            {a.history.map((h, i) => {
              const c = h.new_status === "resolved" ? STATUS.resolved.color : SEVERITY[h.new_severity].color;
              return (
                <li key={i} className="mb-3 last:mb-0">
                  <span className="absolute -left-[5px] mt-1.5 h-2.5 w-2.5 rounded-full" style={{ background: c }} />
                  <p className="text-sm text-slate-100">{STATUS[h.new_status].label}
                    <span className="text-slate-400"> · mức {SEVERITY[h.new_severity].label.toLowerCase()}</span>
                    {h.old_severity && h.old_severity !== h.new_severity && <span className="text-slate-500"> (từ {SEVERITY[h.old_severity].label.toLowerCase()})</span>}
                  </p>
                  <p className="text-xs text-slate-500">{fmtTime(h.changed_at)}</p>
                </li>
              );
            })}
            {!a.history.length && <li className="text-sm text-slate-500">Chưa có lịch sử (db-sink chưa ghi).</li>}
          </ol>
        </Panel>
        <Panel title="Insight Card" subtitle="Diễn giải bằng AI kèm bằng chứng số liệu — tuần 10">
          <div className="space-y-2 text-sm text-slate-400">
            <p>insight-worker sẽ nhận cảnh báo này từ topic <code className="text-slate-300">alerts</code>, lấy số liệu hiện tại, độ lệch so với khí hậu nền, lịch sử 72 giờ và sự kiện tương tự, rồi sinh thẻ gồm: chuyện gì đang xảy ra, bối cảnh, vì sao, tác động và khuyến nghị.</p>
            <p className="text-xs text-slate-500">Mọi con số trong thẻ sẽ được hậu kiểm với kết quả truy vấn DB.</p>
          </div>
        </Panel>
      </div>
    </>
  );
}

function RulesTable() {
  const q = useQuery({ queryKey: ["alert-rules"], queryFn: api.alertRules, staleTime: 300_000 });
  const r: HazardRules | undefined = q.data;
  return (
    <Panel title="Ngưỡng đang áp dụng" subtitle={`Đọc từ config/hazard_rules.yaml · QĐ 18/2021/QĐ-TTg, QĐ 1459/QĐ-TCMT · không gửi lại thông báo cùng mức trong ${r?.cooldown_minutes ?? 180} phút`}>
      {q.isError ? <ErrorBox error={q.error} /> : !r ? <Skeleton className="h-24" /> : (
        <table className="w-full text-[13px]">
          <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
            <tr><th className="py-1.5 font-medium">Hazard</th><th className="font-medium">Đầu vào</th><th className="font-medium">Các mức</th><th className="font-medium">Kết thúc khi</th></tr>
          </thead>
          <tbody>
            {Object.entries(r.hazards).map(([key, h]) => (
              <tr key={key} className="border-t border-white/[0.06] align-top">
                <td className="py-2 text-slate-100"><span className="flex items-center gap-2"><HazardIcon type={key as AlertItem["hazard_type"]} size={16} color="#94a3b8" />{h.label}</span></td>
                <td className="text-slate-400">{INPUT_LABEL[h.input] ?? h.input}</td>
                <td><span className="flex flex-wrap gap-1.5">{h.levels.map((l) => (
                  <span key={l.label} className="rounded px-1.5 py-0.5 text-[11.5px]" style={{ color: SEVERITY[l.severity].color, background: SEVERITY[l.severity].bg }}>
                    {l.label} {h.direction === "high" ? "≥" : "≤"} {fmtNumber(l.threshold, l.threshold % 1 ? 1 : 0)} {h.unit}</span>))}</span></td>
                <td className="text-slate-400">{h.hold_minutes ? `${h.direction === "high" ? "<" : ">"} ${fmtNumber(h.levels[0].threshold + (h.direction === "high" ? -h.margin : h.margin), 0)} ${h.unit} liên tục ${h.hold_minutes} phút` : "không còn sự kiện mới sau 7 giờ"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  );
}

const INPUT_LABEL: Record<string, string> = {
  temperature_2m: "Nhiệt độ hiện tại", temp_mean_24h: "Nhiệt độ TB 24 giờ", precip_sum_24h: "Tổng mưa 24 giờ",
  wind_gusts_10m: "Gió giật", aqi: "VN_AQI giờ", anomaly_persistent: "Bất thường persistent ≥ 24 giờ (|z|)",
};
