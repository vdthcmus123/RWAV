import { useEffect, useMemo, useState } from "react";
import { Icon } from "../components/Icons";
import { MiniMap } from "../components/MiniMap";
import { SafetyRadar, useTempZ } from "../components/SafetyRadar";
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
  const id = parts[1];
  const idx = useStationIndex();
  const stations = useStations();
  useEffect(() => {
    if (!id) navigate("/station/VN-HN-001");
  }, [id]);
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
  const m = item?.metrics ?? {};

  return (
    <div className="space-y-3 p-3">
      {/* đầu trang */}
      <div className="flex flex-wrap items-stretch gap-3">
        <Panel className="min-w-[320px] flex-1" bodyClass="flex flex-wrap items-center gap-5 pt-3.5">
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
              <StationPicker value={st.station_id} onChange={(id) => navigate(`/station/${id}`)} />
              <a href={href(`/compare?ids=${st.station_id}`)} className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-white/[0.06]">
                <Icon name="compare" size={14} /> So sánh
              </a>
              <a href={href(`/forecast?id=${st.station_id}`)} className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-white/[0.06]">
                <Icon name="forecast" size={14} /> Dự báo 7 ngày
              </a>
            </div>
          </div>
        </Panel>
        <div className="grid flex-[1.4] grid-cols-2 gap-2 sm:grid-cols-4">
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
          <SeriesChart stationId={st.station_id} source={source} hours={hours} baseline unit="°C"
            series={[{ metric: "temperature_2m", label: "Nhiệt độ", color: "#eb6834" }]} />
        </Panel>
        <Panel className="h-[280px]" title="Lượng mưa theo giờ" subtitle="Tổng mưa mỗi giờ (mm)">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} unit="mm"
            series={[{ metric: "precipitation", label: "Mưa", color: "#3987e5", type: "bar" }]} />
        </Panel>
        <Panel className="h-[280px]" title="Độ ẩm tương đối" subtitle="% · so với khí hậu nền cùng giờ">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} baseline unit="%" decimals={0}
            series={[{ metric: "relative_humidity_2m", label: "Độ ẩm", color: "#199e70" }]} />
        </Panel>
        <Panel className="h-[280px]" title="Gió" subtitle="km/h · tốc độ trung bình và gió giật lớn nhất mỗi giờ">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} unit="km/h" decimals={0}
            series={[{ metric: "wind_speed_10m", label: "Tốc độ gió", color: "#9085e9" }, { metric: "wind_gusts_10m", label: "Gió giật", color: "#d4cff6", dashed: true }]} />
        </Panel>
        <Panel className="h-[280px]" title="Áp suất bề mặt" subtitle="hPa · tại độ cao của điểm (không quy về mực nước biển)">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} baseline unit="hPa" decimals={0}
            series={[{ metric: "surface_pressure", label: "Áp suất", color: "#3987e5" }]} />
        </Panel>
        <Panel className="h-[280px]" title="Bụi mịn PM2.5" subtitle="Trung bình giờ (µg/m³) so với khí hậu nền CAMS cùng giờ">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} baseline unit="µg/m³" decimals={0}
            series={[{ metric: "pm2_5", label: "PM2.5", color: "#d95926" }]} />
        </Panel>
        <Panel className="h-[280px]" title="VN_AQI theo giờ" subtitle="Màu theo mức VN_AQI (QĐ 1459/QĐ-TCMT) · đường chấm: ranh giới mức">
          <SeriesChart stationId={st.station_id} source={source} hours={hours} unit="" decimals={0} aqiBands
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

/** Mức an toàn thời tiết hiện tại: đa giác + bảng điểm từng yếu tố. */
function SafetyPanel({ st, source }: { st: Station; source: string }) {
  const item = useStore((s) => s.latest[st.station_id]);
  const z = useTempZ([st.station_id], source)[st.station_id];
  const res = useMemo(() => safety(item?.metrics, z), [item, z]);
  const lab = safetyLabel(res.mean);
  return (
    <Panel title="Mức an toàn thời tiết hiện tại" subtitle={`${FACTORS.length} yếu tố, mỗi yếu tố 1–10 điểm (10 = tốt/an toàn) · diện tích đa giác càng lớn càng an toàn · so sánh giữa các điểm ở trang So sánh`}
      actions={<a href={href(`/compare?ids=${st.station_id}`)} className="rounded-md px-2 py-1 text-[11.5px] text-sky-300 hover:bg-white/[0.06]">So sánh với nơi khác</a>}>
      <div className="grid grid-cols-1 items-center gap-4 lg:grid-cols-[460px_1fr]">
        <div className="relative h-[340px]">
          <SafetyRadar series={[{ name: st.name, color: "#38bdf8", result: res }]} />
        </div>
        <div>
          <div className="mb-3 flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <p className="text-3xl font-semibold tabular-nums text-white">{fmtNumber(res.mean, 1)}<span className="text-base font-normal text-slate-400">/10</span></p>
            <span className="rounded-md px-2 py-0.5 text-sm font-semibold" style={{ background: lab.color + "26", color: lab.color }}>{lab.label}</span>
            <span className="text-sm text-slate-400">Diện tích {res.area === null ? "–" : `${fmtNumber(res.area * 100, 0)}%`} so với tối đa
              {res.missing > 0 && <span className="text-slate-500"> · thiếu {res.missing} yếu tố</span>}</span>
          </div>
          <ul className="grid grid-cols-1 gap-x-6 gap-y-1.5 xl:grid-cols-2">
            {res.factors.map((f, i) => {
              const meta = FACTORS[i];
              const c = f.score === null ? "#475569" : f.score >= 8 ? "#34d399" : f.score >= 6 ? "#a3e635" : f.score >= 4 ? "#facc15" : "#f87171";
              return (
                <li key={f.key} className="text-xs" title={meta.hint}>
                  <div className="flex items-center gap-2">
                    <span className="w-24 text-slate-300">{f.label}</span>
                    <span className="relative h-1.5 flex-1 rounded-full bg-white/[0.06]">
                      <span className="absolute inset-y-0 left-0 rounded-full" style={{ width: `${((f.score ?? 0) / 10) * 100}%`, background: c }} />
                    </span>
                    <b className="w-8 text-right tabular-nums text-white">{f.score === null ? "–" : fmtNumber(f.score, 1)}</b>
                  </div>
                  <p className="pl-[104px] text-[11px] tabular-nums text-slate-500">
                    {f.value === null ? (f.key === "stab" ? "chưa có khí hậu nền" : "chưa có số liệu") : `${fmtNumber(f.value, meta.decimals)} ${meta.unit}`} · {meta.hint}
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
