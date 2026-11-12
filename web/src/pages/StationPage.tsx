import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { Icon } from "../components/Icons";
import { MiniMap } from "../components/MiniMap";
import { SafetyRadar, useSafetyExtras } from "../components/SafetyRadar";
import { SeriesChart, useSeries } from "../components/SeriesChart";
import { StationPicker } from "../components/StationPicker";
import { AqiPill, Empty, Panel, Segmented, Skeleton } from "../components/ui";
import { useNow, useStationIndex, useStations } from "../lib/hooks";
import { ago, colorFor, fmtNumber, fmtTime, METRICS, type MetricKey } from "../lib/metrics";
import { REGION_NAME } from "../lib/regions";
import { FACTORS, safety, safetyLabel } from "../lib/safety";
import { href, navigate, useRoute } from "../lib/router";
import type { Station } from "../lib/types";
import { useStore } from "../store";

const RANGES = [
  { key: "24", label: "24 giờ" },
  { key: "72", label: "3 ngày" },
  { key: "168", label: "7 ngày" },
  { key: "720", label: "30 ngày" },
] as const;
type RangeKey = (typeof RANGES)[number]["key"];

export function StationPage() {
  const { parts } = useRoute();
  const onStation = parts[0] === "station";
  const id = onStation ? parts[1] : undefined;
  const idx = useStationIndex();
  const stations = useStations();
  useEffect(() => {
    // chỉ chuyển về Hà Nội khi đang ở đúng trang Địa điểm mà thiếu mã điểm — không kéo người dùng quay lại
    // khi họ vừa bấm sang trang khác (lúc đó trang này còn render một nhịp với đường dẫn mới)
    if (onStation && !id) navigate("/station/VN-HN-001");
  }, [onStation, id]);
  if (stations.isLoading || !id) return <div className="p-4"><Skeleton className="h-40" /></div>;
  const st = idx[id];
  if (!st) return <div className="p-6"><Empty icon="alert" title={`Không có điểm ${id}`} hint={<a className="text-sky-300 underline" href={href("/station/VN-HN-001")}>Về Hà Nội</a>} /></div>;
  return <StationView st={st} />;
}

function StationView({ st }: { st: Station }) {
  const source = useStore((s) => s.source);
  const item = useStore((s) => s.latest[st.station_id]);
  const [range, setRange] = useState<RangeKey>("72");
  const hours = Number(range);
  const now = useNow(5000);
  const anq = useQuery({ queryKey: ["anomalies", source, "station", st.station_id, hours],
    queryFn: () => api.anomalies(source, hours, { station_id: st.station_id, limit: 2000 }), refetchInterval: 60_000 });
  const liveAn = useStore((s) => s.liveAnomalies);
  const anomalies = useMemo(() => {
    const items = anq.data?.items ?? [];
    const seen = new Set(items.map((a) => a.anomaly_id));
    return [...liveAn.filter((a) => a.station_id === st.station_id && !seen.has(a.anomaly_id)), ...items];
  }, [anq.data, liveAn, st.station_id]);
  const m = item?.metrics ?? {};

  return (
    <div className="space-y-3 p-3">
      {/* đầu trang */}
      <div className="grid grid-cols-1 items-stretch gap-3 2xl:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <Panel className="min-w-0" bodyClass="flex flex-wrap items-center gap-5 pt-3.5">
          <MiniMap width={120} points={[{ lon: st.lon, lat: st.lat }]} highlight={[st.province]} />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-xl font-semibold text-white">{st.name}</h2>
              <span className="rounded bg-white/[0.06] px-1.5 py-0.5 text-[11px] text-slate-400">{st.station_id}</span>
              <span className="rounded bg-white/[0.06] px-1.5 py-0.5 text-[11px] text-slate-400">{st.kind === "grid" ? "Điểm lưới" : "Trung tâm tỉnh"}</span>
            </div>
            <p className="mt-1 text-sm text-slate-300">{st.province} · {REGION_NAME[st.region_code] ?? st.region}</p>
            <p className="mt-0.5 text-xs tabular-nums text-slate-500">
              {fmtNumber(st.lat, 4)}° B, {fmtNumber(st.lon, 4)}° Đ · độ cao {st.elevation_m ?? "–"} m ·
              thời tiết cập nhật {ago(item?.event_time, now)} ({fmtTime(item?.event_time)}) · bụi {ago(item?.aq_time, now)}
            </p>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <StationPicker className="min-w-0 max-w-[260px]" value={st.station_id} onChange={(id) => navigate(`/station/${id}`)} />
              <a href={href(`/compare?ids=${st.station_id}`)} className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-white/[0.06]">
                <Icon name="compare" size={14} /> So sánh
              </a>
              <a href={href(`/forecast?id=${st.station_id}`)} className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-white/[0.06]">
                <Icon name="forecast" size={14} /> Dự báo 7 ngày
              </a>
            </div>
          </div>
        </Panel>
        <div className="grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-4">
          <Now metric="temperature_2m" v={m.temperature_2m} />
          <Now metric="relative_humidity_2m" v={m.relative_humidity_2m} />
          <Now metric="precip_1h" v={m.precip_1h} />
          <Now metric="surface_pressure" v={m.surface_pressure} />
          <WindNow speed={m.wind_speed_10m} dir={m.wind_direction_10m} />
          <Now metric="wind_gusts_10m" v={m.wind_gusts_10m} />
          <Now metric="pm2_5" v={m.pm2_5} />
          <div className="rounded-xl border border-white/[0.07] bg-panel px-3 py-2.5">
            <p className="text-[11px] text-slate-400">VN_AQI giờ</p>
            <div className="mt-1.5"><AqiPill v={m.aqi} /></div>
            <p className="mt-1 text-[11px] text-slate-500">PM10 {fmtNumber(m.pm10, 0)} µg/m³</p>
          </div>
        </div>
      </div>

      <SafetyPanel st={st} source={source} />

      <div className="flex items-center justify-between">
        <TempHeadline st={st} source={source} hours={hours} />
        <Segmented label="Khoảng thời gian" value={range} onChange={setRange} options={RANGES.map((r) => ({ key: r.key, label: r.label }))} />
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <Panel className="h-[330px] lg:col-span-2" title="Nhiệt độ so với khí hậu nền"
          subtitle="°C · khí hậu nền: trung bình và khoảng p05–p95 của cùng tháng, cùng giờ (ERA5 1995–2024) tại điểm này">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} anomalies={anomalies} baseline unit="°C"
            series={[{ metric: "temperature_2m", label: "Nhiệt độ", color: "#eb6834" }]} />
        </Panel>
        <Panel className="h-[280px]" title="Lượng mưa theo giờ" subtitle="Tổng mưa mỗi giờ (mm)">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} anomalies={anomalies} unit="mm"
            series={[{ metric: "precipitation", label: "Mưa", color: "#3987e5", type: "bar" }]} />
        </Panel>
        <Panel className="h-[280px]" title="Độ ẩm tương đối" subtitle="% · so với khí hậu nền cùng giờ">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} anomalies={anomalies} baseline unit="%" decimals={0}
            series={[{ metric: "relative_humidity_2m", label: "Độ ẩm", color: "#199e70" }]} />
        </Panel>
        <Panel className="h-[280px]" title="Gió" subtitle="km/h · tốc độ trung bình và gió giật lớn nhất mỗi giờ">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} anomalies={anomalies} unit="km/h" decimals={0}
            series={[{ metric: "wind_speed_10m", label: "Tốc độ gió", color: "#9085e9" }, { metric: "wind_gusts_10m", label: "Gió giật", color: "#d4cff6", dashed: true }]} />
        </Panel>
        <Panel className="h-[280px]" title="Áp suất bề mặt" subtitle="hPa · tại độ cao của điểm (không quy về mực nước biển)">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} anomalies={anomalies} baseline unit="hPa" decimals={0}
            series={[{ metric: "surface_pressure", label: "Áp suất", color: "#3987e5" }]} />
        </Panel>
        <Panel className="h-[280px]" title="Bụi mịn PM2.5" subtitle="Trung bình giờ (µg/m³) so với khí hậu nền CAMS cùng giờ">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} anomalies={anomalies} baseline unit="µg/m³" decimals={0}
            series={[{ metric: "pm2_5", label: "PM2.5", color: "#d95926" }]} />
        </Panel>
        <Panel className="h-[280px]" title="VN_AQI theo giờ" subtitle="Màu theo mức VN_AQI (QĐ 1459/QĐ-TCMT) · đường chấm: ranh giới mức">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} anomalies={anomalies} unit="" decimals={0} aqiBands
            series={[{ metric: "aqi", label: "AQI", color: "#c98500" }]} />
        </Panel>
      </div>
    </div>
  );
}

/** Câu tóm tắt tính từ dữ liệu: nhiệt độ giờ gần nhất lệch bao nhiêu so với khí hậu nền. */
function TempHeadline({ st, source, hours }: { st: Station; source: string; hours: number }) {
  const [q] = useSeries(st.station_id, source, hours, ["temperature_2m"]);
  const last = useMemo(() => [...(q.data?.points ?? [])].reverse().find((p) => p.v !== null && p.mean !== null), [q.data]);
  if (!last || last.v === null || last.mean === null) return <p className="text-sm text-slate-400">Chuỗi thời gian theo giờ · nguồn {source === "simulator" ? "giả lập" : "Open-Meteo"}</p>;
  const d = last.v - last.mean;
  const z = last.std ? d / last.std : null;
  const word = Math.abs(d) < 0.5 ? "xấp xỉ" : d > 0 ? "cao hơn" : "thấp hơn";
  return (
    <p className="text-sm text-slate-300">
      Lúc {fmtTime(last.t)}: <b className="text-white">{fmtNumber(last.v, 1)} °C</b>, {word} trung bình cùng giờ
      {Math.abs(d) >= 0.5 && <> <b className={d > 0 ? "text-orange-300" : "text-sky-300"}>{fmtNumber(Math.abs(d), 1)} °C</b></>}
      {z !== null && <span className="text-slate-500"> (z = {fmtNumber(z, 1)})</span>}
    </p>
  );
}

function Now({ metric, v }: { metric: MetricKey; v: number | null | undefined }) {
  const meta = METRICS[metric];
  return (
    <div className="relative overflow-hidden rounded-xl border border-white/[0.07] bg-panel px-3 py-2.5">
      <span className="absolute inset-y-0 left-0 w-[3px]" style={{ background: colorFor(metric, v) }} />
      <p className="text-[11px] text-slate-400">{meta.label}</p>
      <p className="mt-1 text-xl font-semibold tabular-nums text-white">
        {fmtNumber(v, meta.decimals)} <span className="text-xs font-normal text-slate-400">{meta.unit}</span>
      </p>
    </div>
  );
}

const DIRS = ["Bắc", "Đông Bắc", "Đông", "Đông Nam", "Nam", "Tây Nam", "Tây", "Tây Bắc"];
function WindNow({ speed, dir }: { speed: number | null | undefined; dir: number | null | undefined }) {
  return (
    <div className="relative overflow-hidden rounded-xl border border-white/[0.07] bg-panel px-3 py-2.5">
      <span className="absolute inset-y-0 left-0 w-[3px]" style={{ background: colorFor("wind_speed_10m", speed) }} />
      <p className="text-[11px] text-slate-400">Gió</p>
      <p className="mt-1 flex items-center gap-1.5 text-xl font-semibold tabular-nums text-white">
        {typeof dir === "number" && (
          <svg width="16" height="16" viewBox="0 0 24 24" style={{ transform: `rotate(${dir + 180}deg)` }} aria-label={`Hướng ${Math.round(dir)}°`}>
            <path d="M12 3l5 16-5-4-5 4z" fill="#e2e8f0" />
          </svg>
        )}
        {fmtNumber(speed, 0)} <span className="text-xs font-normal text-slate-400">km/h</span>
      </p>
      <p className="text-[11px] text-slate-500">{typeof dir === "number" ? `Hướng ${DIRS[Math.round(dir / 45) % 8]}` : "–"}</p>
    </div>
  );
}

/** Mức an toàn thời tiết hiện tại: đa giác + điểm từng yếu tố theo cấp của tiêu chuẩn. */
function SafetyPanel({ st, source }: { st: Station; source: string }) {
  const item = useStore((s) => s.latest[st.station_id]);
  const extra = useSafetyExtras([st.station_id], source)[st.station_id];
  const res = useMemo(() => safety({ m: item?.metrics, ...extra }), [item, extra]);
  const lab = safetyLabel(res);
  const hoursOf = (k: string) => (k === "cold" ? extra?.tavgHours : extra?.pmHours);
  return (
    <Panel title="Mức an toàn thời tiết hiện tại"
      subtitle={`${FACTORS.length} yếu tố, mỗi yếu tố chấm theo cấp của một tiêu chuẩn đã công bố (cấp tốt nhất = 10, xấu nhất = 1) · diện tích càng lớn càng an toàn`}
      actions={<a href={href(`/compare?ids=${st.station_id}`)} className="rounded-md px-2 py-1 text-[11.5px] text-sky-300 hover:bg-white/[0.06]">So sánh với nơi khác</a>}>
      <div className="grid grid-cols-1 items-center gap-4 lg:grid-cols-[440px_1fr]">
        <div className="relative h-[340px]">
          <SafetyRadar series={[{ name: st.name, color: "#38bdf8", result: res }]} />
        </div>
        <div>
          <div className="mb-3 flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <p className="text-3xl font-semibold tabular-nums text-white">{fmtNumber(res.mean, 1)}<span className="text-base font-normal text-slate-400">/10</span></p>
            <span className="rounded-md px-2 py-0.5 text-sm font-semibold" style={{ background: lab.color + "26", color: lab.color }}>{lab.label}</span>
            <span className="text-sm text-slate-400">Diện tích {res.area === null ? "–" : `${fmtNumber(res.area * 100, 0)}%`} so với tối đa
              {res.missing > 0 && <span className="text-slate-500"> · thiếu {res.missing} yếu tố</span>}</span>
            {lab.capped && res.worst && (
              <span className="text-xs text-orange-300">Nhãn bị giới hạn bởi “{res.worst.label}: {res.worst.category}”</span>
            )}
          </div>
          <ul className="grid grid-cols-1 gap-x-6 gap-y-2 xl:grid-cols-2">
            {res.factors.map((f, i) => {
              const meta = FACTORS[i];
              const c = f.score === null ? "#475569" : f.score >= 8 ? "#34d399" : f.score >= 6 ? "#a3e635" : f.score >= 4 ? "#facc15" : "#f87171";
              return (
                <li key={f.key} className="text-xs">
                  <div className="flex items-center gap-2">
                    <span className="w-20 text-slate-300">{f.label}</span>
                    <span className="flex flex-1 gap-[2px]" aria-label={f.level === null ? "chưa có" : `cấp ${f.level + 1}/${f.levels}`}>
                      {Array.from({ length: f.levels }, (_, k) => (
                        <span key={k} className="h-1.5 flex-1 rounded-sm" style={{ background: f.level !== null && k <= f.levels - 1 - f.level ? c : "rgba(255,255,255,0.06)" }} />
                      ))}
                    </span>
                    <b className="w-8 text-right tabular-nums text-white">{f.score === null ? "–" : fmtNumber(f.score, 1)}</b>
                  </div>
                  <p className="pl-[88px] text-[11px] tabular-nums text-slate-500">
                    {f.value === null ? <span className="text-amber-300/80">{MISSING_WHY[f.key] ?? "chưa có số liệu"}</span>
                      : <><span className="text-slate-300">{fmtNumber(f.value, meta.decimals)} {meta.unit}</span> · {f.category}</>}
                    {(f.key === "cold" || f.key === "pm") && f.value !== null && (hoursOf(f.key) ?? 24) < 18 && (
                      <span className="text-amber-300/80"> · tạm tính từ {hoursOf(f.key)}/24 giờ</span>
                    )}
                    {" · "}<span className="text-slate-600">{meta.source}</span>
                  </p>
                </li>
              );
            })}
          </ul>
        </div>
      </div>
    </Panel>
  );
}

const MISSING_WHY: Record<string, string> = {
  cold: "chưa có số liệu nhiệt độ 24 giờ qua",
  pm: "chưa có số liệu PM2.5 24 giờ qua",
  uv: "chưa lấy được chỉ số UV (cần build lại API)",
  aqi: "chưa đủ số liệu để tính AQI giờ",
};
