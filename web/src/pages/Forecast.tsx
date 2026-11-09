import { useQuery } from "@tanstack/react-query";
import type { EChartsOption } from "echarts";
import { useMemo } from "react";
import { EChart } from "../components/EChart";
import { WxGlyph } from "../components/Icons";
import { StationPicker } from "../components/StationPicker";
import { AqiPill, Empty, ErrorBox, Panel, Skeleton } from "../components/ui";
import { api } from "../lib/api";
import { axisBase, INK, legendBase, num, tipRow, tooltipBase } from "../lib/chart";
import { useStationIndex } from "../lib/hooks";
import { aqiLevel, fmtNumber, fmtTime } from "../lib/metrics";
import { navigate, useRoute } from "../lib/router";
import { dayLabel, hourVN, todayVN, weatherInfo } from "../lib/weather";
import type { ForecastAir, ForecastHour } from "../lib/types";

// Chuỗi giờ của Open-Meteo là giờ địa phương 'YYYY-MM-DDTHH:MM' -> trục dạng category để không lệch múi giờ
const hLabel = (t: string) => (t.endsWith("T00:00") ? `${Number(t.slice(8, 10))}/${Number(t.slice(5, 7))}` : `${t.slice(11, 13)}h`);
const tipTime = (t: string) => `${dayLabel(t.slice(0, 10))} · ${t.slice(11, 16)}`;

export function Forecast() {
  const { query } = useRoute();
  const id = query.get("id") || "VN-HN-001";
  const idx = useStationIndex();
  const st = idx[id];
  const q = useQuery({ queryKey: ["forecast", id], queryFn: () => api.forecast(id), staleTime: 15 * 60_000, retry: 1 });
  const nowH = hourVN();
  const today = todayVN();
  const hours = useMemo(() => (q.data?.hourly ?? []).filter((h) => h.t >= nowH), [q.data, nowH]);
  const air = useMemo(() => (q.data?.air ?? []).filter((h) => h.t >= nowH), [q.data, nowH]);

  return (
    <div className="space-y-3 p-3">
      <Panel bodyClass="flex flex-wrap items-center gap-3 pt-3.5">
        <StationPicker value={id} onChange={(nid) => navigate(`/forecast?id=${nid}`)} className="w-64" />
        {st && <span className="text-sm text-slate-400">{st.province} · {fmtNumber(st.lat, 2)}° B, {fmtNumber(st.lon, 2)}° Đ</span>}
        <span className="ml-auto text-xs text-slate-500">
          Nguồn: Open-Meteo Forecast (mô hình tổ hợp) và CAMS cho bụi · {q.data ? `lấy lúc ${fmtTime(q.data.generated_at)}, làm mới sau 30 phút` : ""}
        </span>
      </Panel>

      {q.isError ? <Panel><ErrorBox error={q.error} /></Panel> : q.isLoading || !q.data ? (
        <div className="grid grid-cols-7 gap-2">{Array.from({ length: 7 }, (_, i) => <Skeleton key={i} className="h-44" />)}</div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-7">
            {q.data.daily.map((d) => {
              const wx = weatherInfo(d.weather_code);
              return (
                <div key={d.date} className={`rounded-xl border px-3 py-3 ${d.date === today ? "border-sky-400/40 bg-sky-500/[0.07]" : "border-white/[0.07] bg-panel"}`}>
                  <p className="text-xs font-medium text-slate-300">{dayLabel(d.date, today)}</p>
                  <div className="mt-1 flex items-center gap-2"><WxGlyph icon={wx.icon} size={40} />
                    <p className="text-[11.5px] leading-tight text-slate-300">{wx.label}</p></div>
                  <p className="mt-1 tabular-nums"><b className="text-lg text-white">{fmtNumber(d.temperature_2m_max, 0)}°</b>
                    <span className="text-slate-400"> / {fmtNumber(d.temperature_2m_min, 0)}°</span></p>
                  <p className="mt-1 text-[11.5px] tabular-nums text-sky-300">
                    {fmtNumber(d.precipitation_sum, 1)} mm · {fmtNumber(d.precipitation_probability_max, 0)}%
                  </p>
                  <p className="text-[11px] tabular-nums text-slate-500">Gió giật {fmtNumber(d.wind_gusts_10m_max, 0)} km/h · UV {fmtNumber(d.uv_index_max, 0)}</p>
                  <div className="mt-1.5">{d.aqi_max !== null ? <AqiPill v={d.aqi_max} size="sm" /> : <span className="text-[11px] text-slate-600">AQI: ngoài tầm dự báo</span>}</div>
                </div>
              );
            })}
          </div>

          <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
            <Panel className="h-[300px]" title="Nhiệt độ theo giờ" subtitle="°C · nhiệt độ không khí và cảm nhận · kéo thanh dưới để xem đủ 7 ngày">
              <TempChart hours={hours} />
            </Panel>
            <Panel className="h-[300px]" title="Mưa theo giờ" subtitle="Lượng mưa dự báo (mm)">
              <BarChart hours={hours} k="precipitation" unit="mm" color="#3987e5" d={1} />
            </Panel>
            <Panel className="h-[300px]" title="Khả năng có mưa" subtitle="Xác suất mưa theo giờ (%)">
              <BarChart hours={hours} k="precipitation_probability" unit="%" color="#6da7ec" d={0} max={100} />
            </Panel>
            <Panel className="h-[300px]" title="VN_AQI dự báo theo giờ" subtitle={q.data.air_error ? "Không lấy được dự báo bụi" : "Từ PM2.5/PM10 CAMS, NowCast 12 giờ · màu theo mức VN_AQI"}>
              {air.length ? <AqiChart air={air} /> : <Empty title="Không có dự báo chất lượng không khí" hint={q.data.air_error ?? undefined} />}
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}

const zoom = (n: number) => [{ type: "inside" as const, start: 0, end: Math.min(100, (72 / Math.max(n, 1)) * 100) },
  { type: "slider" as const, height: 14, bottom: 4, start: 0, end: Math.min(100, (72 / Math.max(n, 1)) * 100), borderColor: "transparent",
    backgroundColor: "rgba(255,255,255,0.03)", fillerColor: "rgba(57,135,229,0.18)", handleStyle: { color: "#94a3b8" },
    textStyle: { color: INK.muted }, labelFormatter: "" }];

function TempChart({ hours }: { hours: ForecastHour[] }) {
  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 40, right: 14, top: 28, bottom: 44 },
    legend: { ...legendBase, top: 0, right: 0 },
    dataZoom: zoom(hours.length),
    tooltip: { ...tooltipBase, trigger: "axis", formatter: (ps: unknown) => {
      const i = (ps as { dataIndex: number }[])[0]?.dataIndex ?? 0;
      const h = hours[i];
      const wx = weatherInfo(h.weather_code);
      return `<div style="margin-bottom:4px;color:${INK.secondary}">${tipTime(h.t)} · ${wx.label}</div>` +
        tipRow("#eb6834", "Nhiệt độ", `${num(h.temperature_2m)} °C`) + tipRow("#f2b14c", "Cảm nhận", `${num(h.apparent_temperature)} °C`) +
        tipRow("transparent", "Độ ẩm", `${num(h.relative_humidity_2m, 0)} %`) + tipRow("transparent", "Gió / giật", `${num(h.wind_speed_10m, 0)} / ${num(h.wind_gusts_10m, 0)} km/h`);
    } },
    xAxis: { type: "category", data: hours.map((h) => h.t), ...axisBase, boundaryGap: false,
      axisLabel: { ...axisBase.axisLabel, formatter: hLabel, hideOverlap: true } },
    yAxis: { type: "value", ...axisBase, scale: true },
    series: [
      { name: "Nhiệt độ", type: "line", symbol: "none", smooth: 0.3, data: hours.map((h) => h.temperature_2m), lineStyle: { width: 2, color: "#eb6834" }, itemStyle: { color: "#eb6834" },
        markLine: { silent: true, symbol: "none", lineStyle: { color: INK.axis, type: "dotted" }, label: { show: false },
          data: hours.map((h, i) => (h.t.endsWith("T00:00") ? { xAxis: i } : null)).filter(Boolean) as { xAxis: number }[] } },
      { name: "Cảm nhận", type: "line", symbol: "none", smooth: 0.3, data: hours.map((h) => h.apparent_temperature), lineStyle: { width: 1.5, type: "dashed", color: "#f2b14c" }, itemStyle: { color: "#f2b14c" } },
    ],
  }), [hours]);
  return hours.length ? <EChart option={option} /> : <Empty title="Không có dữ liệu dự báo" />;
}

function BarChart({ hours, k, unit, color, d, max }: { hours: ForecastHour[]; k: keyof ForecastHour; unit: string; color: string; d: number; max?: number }) {
  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 40, right: 14, top: 14, bottom: 44 },
    dataZoom: zoom(hours.length),
    tooltip: { ...tooltipBase, trigger: "axis", formatter: (ps: unknown) => {
      const i = (ps as { dataIndex: number }[])[0]?.dataIndex ?? 0;
      return `<div style="margin-bottom:4px;color:${INK.secondary}">${tipTime(hours[i].t)}</div>${tipRow(color, "", `${num(hours[i][k] as number | null, d)} ${unit}`)}`;
    } },
    xAxis: { type: "category", data: hours.map((h) => h.t), ...axisBase, axisLabel: { ...axisBase.axisLabel, formatter: hLabel, hideOverlap: true } },
    yAxis: { type: "value", ...axisBase, ...(max ? { max } : {}) },
    series: [{ type: "bar", data: hours.map((h) => h[k] as number | null), barMaxWidth: 6, itemStyle: { color, borderRadius: [2, 2, 0, 0] } }],
  }), [hours, k, unit, color, d, max]);
  return <EChart option={option} />;
}

function AqiChart({ air }: { air: ForecastAir[] }) {
  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 40, right: 74, top: 14, bottom: 44 },
    dataZoom: zoom(air.length),
    tooltip: { ...tooltipBase, trigger: "axis", formatter: (ps: unknown) => {
      const a = air[(ps as { dataIndex: number }[])[0]?.dataIndex ?? 0];
      const c = a.aqi === null ? "#6b7280" : aqiLevel(a.aqi).color;
      return `<div style="margin-bottom:4px;color:${INK.secondary}">${tipTime(a.t)}</div>` +
        tipRow(c, "VN_AQI", a.aqi === null ? "–" : `${a.aqi} · ${aqiLevel(a.aqi).label}`) +
        tipRow("transparent", "PM2.5", `${num(a.pm2_5, 0)} µg/m³`) + tipRow("transparent", "PM10", `${num(a.pm10, 0)} µg/m³`);
    } },
    xAxis: { type: "category", data: air.map((a) => a.t), ...axisBase, axisLabel: { ...axisBase.axisLabel, formatter: hLabel, hideOverlap: true } },
    yAxis: { type: "value", ...axisBase, min: 0, max: (v: { max: number }) => Math.max(100, Math.ceil(v.max / 50) * 50) },
    series: [{ type: "bar", barMaxWidth: 6,
      data: air.map((a) => ({ value: a.aqi, itemStyle: { color: a.aqi === null ? "transparent" : aqiLevel(a.aqi).color, borderRadius: [2, 2, 0, 0] } })),
      markLine: { silent: true, symbol: "none", lineStyle: { color: INK.axis, type: "dotted" },
        label: { color: INK.muted, fontSize: 10, formatter: "{b}", position: "end" },
        data: [{ yAxis: 50, name: "Tốt" }, { yAxis: 100, name: "Trung bình" }, { yAxis: 150, name: "Kém" }] } }],
  }), [air]);
  return <EChart option={option} />;
}
