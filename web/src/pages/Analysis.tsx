// Phân tích hiện trạng: các biểu đồ phân bố của số liệu mới nhất trên toàn bộ điểm đo.
import { useMemo } from "react";
import { Panel } from "../components/ui";
import { RainPanel, RegionStrip, TempHumidity, WindPanel } from "../components/panels";
import { val } from "../lib/aggregate";
import { useStations } from "../lib/hooks";
import { aqiLevel, colorFor, fmtNumber, METRIC_ORDER, METRICS } from "../lib/metrics";
import { MACRO_COLOR, MACRO_ORDER, REGION_TO_MACRO } from "../lib/regions";
import type { LatestMap } from "../lib/state";
import type { Station } from "../lib/types";
import { useStore } from "../store";

export function Analysis() {
  const { data: stations = [] } = useStations();
  const latest = useStore((s) => s.latest);
  const metric = useStore((s) => s.metric);
  const setMetric = useStore((s) => s.setMetric);
  return (
    <div className="space-y-3 p-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex flex-wrap gap-1 rounded-lg border border-white/10 bg-panel p-1" role="tablist" aria-label="Biến phân tích">
          {METRIC_ORDER.map((m) => (
            <button key={m} role="tab" aria-selected={metric === m} onClick={() => setMetric(m)}
              className={`rounded-md px-2.5 py-1 text-xs transition ${metric === m ? "bg-white font-semibold text-ink-900" : "text-slate-300 hover:bg-white/10"}`}>
              {METRICS[m].short}
            </button>
          ))}
        </div>
        <p className="text-xs text-slate-500">Số liệu mới nhất của từng điểm · biến đang chọn dùng chung với bản đồ Tổng quan</p>
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[1.25fr_1fr]">
        <Panel className="h-[360px]" title={`${METRICS[metric].label} theo vùng`}
          subtitle={`${METRICS[metric].unit || "Chỉ số"} · mỗi chấm là một điểm đo · vạch trắng: trung bình vùng · bấm chấm để mở điểm`}>
          <RegionStrip stations={stations} latest={latest} metric={metric} />
        </Panel>
        <Panel className="h-[360px]" title="Tóm tắt theo miền" subtitle="Số liệu mới nhất, gộp theo 3 miền" bodyClass="overflow-auto">
          <MacroTable stations={stations} latest={latest} />
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <WindPanel latest={latest} className="h-[340px]" />
        <Panel className="h-[340px]" title="Nhiệt độ – độ ẩm" subtitle="Trục ngang °C, trục dọc % · mỗi chấm là một điểm đo, màu theo miền">
          <TempHumidity stations={stations} latest={latest} />
        </Panel>
        <RainPanel stations={stations} latest={latest} className="h-[340px]" />
      </div>
    </div>
  );
}

function MacroTable({ stations, latest }: { stations: Station[]; latest: LatestMap }) {
  const rows = useMemo(() => MACRO_ORDER.map((m) => {
    const ids = stations.filter((s) => REGION_TO_MACRO[s.region_code] === m).map((s) => s.station_id);
    const vals = (k: string) => ids.map((id) => val(latest, id, k)).filter((v): v is number => v !== null);
    const mean = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
    const t = vals("temperature_2m");
    const aqi = vals("aqi");
    return {
      m, n: ids.length, t: mean(t), tmin: t.length ? Math.min(...t) : null, tmax: t.length ? Math.max(...t) : null,
      rh: mean(vals("relative_humidity_2m")), rain: vals("precip_1h").filter((v) => v >= 0.1).length,
      gust: vals("wind_gusts_10m").length ? Math.max(...vals("wind_gusts_10m")) : null,
      pm: mean(vals("pm2_5")), aqi: aqi.length ? Math.max(...aqi) : null,
    };
  }), [stations, latest]);
  return (
    <table className="w-full min-w-[520px] text-[13px] tabular-nums">
      <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
        <tr><th className="py-1.5 font-medium">Miền</th><th className="whitespace-nowrap pl-3 text-right font-medium">Nhiệt TB</th><th className="whitespace-nowrap pl-3 text-right font-medium">Thấp – cao</th>
          <th className="whitespace-nowrap pl-3 text-right font-medium">Ẩm TB</th><th className="whitespace-nowrap pl-3 text-right font-medium">Có mưa</th><th className="whitespace-nowrap pl-3 text-right font-medium">PM2.5 TB</th>
          <th className="whitespace-nowrap pl-3 text-right font-medium">AQI max</th></tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.m} className="border-t border-white/[0.06]">
            <td className="py-2.5"><span className="flex items-center gap-2 whitespace-nowrap text-slate-100"><span className="h-2.5 w-2.5 rounded-full" style={{ background: MACRO_COLOR[r.m] }} />{r.m}</span>
              <span className="pl-[18px] text-[11px] text-slate-500">{r.n} điểm</span></td>
            <td className="whitespace-nowrap pl-3 text-right"><span className="inline-flex items-center gap-1.5 text-white">
              <span className="h-2 w-2 rounded-full" style={{ background: colorFor("temperature_2m", r.t) }} />{fmtNumber(r.t, 1)}°</span></td>
            <td className="whitespace-nowrap pl-3 text-right text-slate-300">{fmtNumber(r.tmin, 1)} – {fmtNumber(r.tmax, 1)}°</td>
            <td className="whitespace-nowrap pl-3 text-right text-slate-300">{fmtNumber(r.rh, 0)}%</td>
            <td className="whitespace-nowrap pl-3 text-right text-slate-300">{r.rain}/{r.n}</td>
            <td className="whitespace-nowrap pl-3 text-right text-slate-300">{fmtNumber(r.pm, 0)}</td>
            <td className="whitespace-nowrap pl-3 text-right">{r.aqi === null ? "–" : (
              <span className="rounded px-1.5 py-0.5 text-[11px] font-semibold" style={{ background: aqiLevel(r.aqi).color, color: aqiLevel(r.aqi).text }}>{r.aqi}</span>)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
