"""Bộ tool cho LLM (mục 10.2 RWAV.md): truy vấn TimescaleDB có kiểm soát thay vì để LLM tự viết SQL.

Mỗi tool = khai báo (tên, mô tả, tham số kiểu OpenAPI mà Gemini hiểu) + hàm async trả về dict JSON gọn:
số đã làm tròn sẵn (LLM chép lại đúng con số, hậu kiểm so được), thời gian theo giờ Việt Nam dạng "14:00 12/06",
tên trạm kèm mã. Tham số sai -> {"error": "..."} để LLM tự sửa, không ném ngoại lệ ra ngoài.

    reg = ToolRegistry(pool, stations)          # pool: asyncpg Pool (hoặc Connection)
    result = await reg.call("compare_to_baseline", {"station": "VN-HN-001", "metric": "temperature_2m"})
    reg.declarations()                          # đưa cho LLM
"""

from __future__ import annotations

import inspect
import json
import re
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

VN = timedelta(hours=7)
REGION_NAME = {"tbb": "Tây Bắc Bộ", "dbb": "Đông Bắc Bộ", "dbbb": "Đồng bằng Bắc Bộ", "btb": "Bắc Trung Bộ",
               "ttb": "Trung Trung Bộ", "ntb": "Nam Trung Bộ", "tn": "Tây Nguyên", "nb": "Nam Bộ"}
MACRO = {"tbb": "mien_bac", "dbb": "mien_bac", "dbbb": "mien_bac", "btb": "mien_trung", "ttb": "mien_trung",
         "ntb": "mien_trung", "tn": "mien_trung", "nb": "mien_nam"}
HAZARD_NAME = {"heat": "nắng nóng", "cold": "rét", "heavy_rain": "mưa lớn", "strong_wind": "gió mạnh",
               "air_quality": "ô nhiễm không khí", "anomaly": "bất thường kéo dài"}
HAZARD_METRIC = {"heat": "temperature_2m", "cold": "temperature_2m", "heavy_rain": "precipitation",
                 "strong_wind": "wind_gusts_10m", "air_quality": "pm2_5", "anomaly": "temperature_2m"}
HAZARD_NOTEBOOKS = {"heat": ["01_eda_temperature", "04_climatology"], "cold": ["01_eda_temperature", "04_climatology"],
                    "heavy_rain": ["02_eda_precipitation"], "strong_wind": ["02_eda_precipitation"],
                    "air_quality": ["03_eda_air_quality"], "anomaly": ["04_climatology", "01_eda_temperature"]}

# tên chuẩn -> (cột bảng observations, cột obs_hourly, cột obs_daily, đơn vị, tên tiếng Việt)
METRICS: dict[str, tuple[str, str | None, str | None, str, str]] = {
    "temperature_2m": ("temperature_2m", "temp_avg", "temp_avg", "°C", "nhiệt độ"),
    "relative_humidity_2m": ("relative_humidity", "rh_avg", "rh_avg", "%", "độ ẩm"),
    "precipitation": ("precipitation", "precip_sum", "precip_sum", "mm", "lượng mưa"),
    "wind_speed_10m": ("wind_speed_10m", "wind_avg", None, "km/h", "tốc độ gió"),
    "wind_gusts_10m": ("wind_gusts_10m", "gust_max", "gust_max", "km/h", "gió giật"),
    "surface_pressure": ("surface_pressure", "pressure_avg", None, "hPa", "áp suất"),
    "pm2_5": ("pm2_5", "pm25_avg", "pm25_avg", "µg/m³", "PM2.5"),
    "pm10": ("pm10", "pm10_avg", None, "µg/m³", "PM10"),
    "aqi": ("aqi", "aqi_max", "aqi_max", "", "VN_AQI"),
}
SOURCES = ("open_meteo", "simulator", "replay")


def r1(x: Any, nd: int = 1) -> float | None:
    """Làm tròn cho LLM; None giữ nguyên."""
    if x is None:
        return None
    try:
        v = round(float(x), nd)
    except (TypeError, ValueError):
        return None
    return 0.0 if v == 0 else v


def vn_time(t: datetime | None, with_date: bool = True) -> str | None:
    if t is None:
        return None
    lt = (t if t.tzinfo else t.replace(tzinfo=UTC)).astimezone(UTC) + VN
    return lt.strftime("%H:%M %d/%m" if with_date else "%H:%M")


def parse_time(s: str | None) -> datetime | None:
    """'2026-06-11T14:00', '2026-06-11 14:00' (giờ VN) hoặc ISO có múi giờ -> datetime UTC."""
    if not s:
        return None
    t = datetime.fromisoformat(str(s).strip().replace("Z", "+00:00").replace(" ", "T"))
    if t.tzinfo is None:
        t = (t - VN).replace(tzinfo=UTC)
    return t.astimezone(UTC)


def fold(s: str) -> str:
    """Bỏ dấu, chữ thường: 'Hà Nội' -> 'ha noi' (để tìm tên địa điểm không phân biệt dấu)."""
    s = unicodedata.normalize("NFD", s.replace("đ", "d").replace("Đ", "D"))
    return re.sub(r"\s+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).strip().lower()


# ---------------------------------------------------------------- khai báo tool
@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    fn: Callable[..., Awaitable[dict]]

    def declaration(self) -> dict:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}


def _obj(props: dict[str, dict], required: list[str] | None = None) -> dict:
    out: dict[str, Any] = {"type": "object", "properties": props}
    if required:
        out["required"] = required
    return out


S = {"type": "string"}
I = {"type": "integer"}  # noqa: E741
METRIC_ARG = {"type": "string", "enum": list(METRICS), "description": "tên biến chuẩn"}
SOURCE_ARG = {"type": "string", "enum": list(SOURCES),
              "description": "nguồn dữ liệu; bỏ trống = nguồn của cảnh báo đang xét (mặc định open_meteo)"}


@dataclass
class ToolRegistry:
    db: Any                                   # asyncpg Pool/Connection: có fetch, fetchrow, fetchval
    stations: list[Any]                       # rwav_common.stations.Station
    default_source: str = "open_meteo"
    rules: dict[str, Any] = field(default_factory=dict)   # nội dung hazard_rules.yaml (để trả ngưỡng)
    log: list[dict] = field(default_factory=list)          # nhật ký gọi tool (làm evidence)

    def __post_init__(self) -> None:
        self.by_id = {s.station_id: s for s in self.stations}
        self.tools: dict[str, Tool] = {t.name: t for t in self._build()}

    # ------------------------------------------------------------ tiện ích
    def declarations(self, names: list[str] | None = None) -> list[dict]:
        return [t.declaration() for n, t in self.tools.items() if names is None or n in names]

    async def call(self, name: str, args: dict | None = None) -> dict:
        args = dict(args or {})
        tool = self.tools.get(name)
        result: dict
        if tool is None:
            result = {"error": f"không có tool {name}"}
        else:
            try:
                inspect.signature(tool.fn).bind(**args)
            except TypeError as e:
                result = {"error": f"tham số không hợp lệ: {e}"}
            else:
                try:
                    result = await tool.fn(**args)
                except ValueError as e:
                    result = {"error": str(e)}
                except Exception as e:  # noqa: BLE001 — trả lỗi cho LLM thay vì làm hỏng cả lượt
                    result = {"error": f"{type(e).__name__}: {e}"}
        self.log.append({"tool": name, "args": args, "result": result})
        return result

    async def clock(self, source: str | None = None) -> datetime:
        """'Bây giờ' của nguồn: giờ máy, hoặc đồng hồ phát lại với nguồn replay (rwav_common/clock.py)."""
        src = self._src(source)
        if src != "replay" or self.db is None:
            return datetime.now(UTC)
        try:
            t = await self.db.fetchval("SELECT rwav_now($1)", src)
        except Exception:  # noqa: BLE001
            t = None
        return t or datetime.now(UTC)

    def station_label(self, sid: str) -> str:
        s = self.by_id.get(sid)
        return f"{s.name} ({sid})" if s else sid

    def resolve(self, place: str | None) -> list[Any]:
        """station_id, tên điểm, tên tỉnh hoặc mã/tên vùng -> danh sách trạm (tối đa 8)."""
        if not place:
            return []
        p = place.strip()
        if p in self.by_id:
            return [self.by_id[p]]
        f = fold(p).replace(" ", "")
        for code, name in REGION_NAME.items():
            if f in (code, fold(name).replace(" ", "")):
                return [s for s in self.stations if s.region_code == code][:8]

        def key(x: str) -> str:
            return fold(x).replace(" ", "")
        exact = [s for s in self.stations if key(s.name) == f or key(s.province) == f]
        if exact:
            centers = [s for s in exact if s.kind == "province_center"]
            return (centers + [s for s in exact if s not in centers])[:8]
        return [s for s in self.stations if f in key(s.name) or f in key(s.province)][:8]

    def _one(self, station: str) -> Any:
        got = self.resolve(station)
        if not got:
            raise ValueError(f"không tìm thấy địa điểm '{station}'")
        return got[0]

    def _src(self, source: str | None) -> str:
        s = source or self.default_source
        if s not in SOURCES:
            raise ValueError(f"nguồn không hợp lệ: {s}")
        return s

    # ------------------------------------------------------------ các tool
    def _build(self) -> list[Tool]:
        return [
            Tool("get_current_conditions",
                 "Số liệu mới nhất (nhiệt độ, độ ẩm, mưa 1 giờ, gió, gió giật, áp suất, PM2.5, AQI) của một điểm, "
                 "một tỉnh hoặc một vùng (mã tbb/dbb/dbbb/btb/ttb/ntb/tn/nb hoặc tên vùng).",
                 _obj({"place": S, "source": SOURCE_ARG}, ["place"]), self.get_current_conditions),
            Tool("get_timeseries",
                 "Chuỗi thời gian theo giờ hoặc theo ngày của một biến tại một điểm, kèm thống kê min/max/trung bình "
                 "(mưa: thêm tổng `sum`). Hỏi 'N ngày qua' thì dùng bucket hour với hours = 24×N (đủ 24×N giờ); "
                 "bucket day là theo ngày lịch nên ngày đầu và ngày cuối có thể thiếu giờ.",
                 _obj({"station": S, "metric": METRIC_ARG, "hours": {**I, "description": "số giờ, tối đa 720"},
                       "bucket": {"type": "string", "enum": ["hour", "day"]},
                       "end": {**S, "description": "mốc kết thúc 'YYYY-MM-DDTHH:MM' giờ VN; bỏ trống = bây giờ"},
                       "source": SOURCE_ARG}, ["station", "metric"]), self.get_timeseries),
            Tool("compare_to_baseline",
                 "So giá trị hiện tại (hoặc trung bình 24 giờ) với khí hậu nền cùng tháng, cùng giờ tại điểm đó: "
                 "trung bình, độ lệch chuẩn, các phân vị, chênh lệch và z-score.",
                 _obj({"station": S, "metric": METRIC_ARG,
                       "period": {"type": "string", "enum": ["now", "24h"]},
                       "at": {**S, "description": "xét tại thời điểm 'YYYY-MM-DDTHH:MM' giờ VN thay vì mới nhất"},
                       "source": SOURCE_ARG}, ["station", "metric"]), self.compare_to_baseline),
            Tool("get_anomalies", "Các sự kiện bất thường gần đây (lọc theo vùng, điểm, biến).",
                 _obj({"region": S, "station": S, "metric": METRIC_ARG, "hours": I, "source": SOURCE_ARG}),
                 self.get_anomalies),
            Tool("get_active_alerts", "Các cảnh báo đang mở (lọc theo vùng nếu có).",
                 _obj({"region": S, "source": SOURCE_ARG}), self.get_active_alerts),
            Tool("get_alert_detail",
                 "Chi tiết một cảnh báo: mức, các điểm bị ảnh hưởng và giá trị hiện tại, lịch sử đổi mức, "
                 "ngưỡng áp dụng.",
                 _obj({"alert_id": S}, ["alert_id"]), self.get_alert_detail),
            Tool("top_extremes", "Các điểm có giá trị cao nhất (hoặc thấp nhất) của một biến trong N giờ qua "
                 "(mưa: tổng lượng mưa trong N giờ).",
                 _obj({"metric": METRIC_ARG, "hours": I, "n": I, "order": {"type": "string", "enum": ["max", "min"]},
                       "region": S, "source": SOURCE_ARG}, ["metric"]), self.top_extremes),
            Tool("find_similar_events",
                 "Các cảnh báo cùng loại đã xảy ra trước đây (cùng vùng nếu có) trong dữ liệu hệ thống đã lưu.",
                 _obj({"hazard_type": {"type": "string", "enum": list(HAZARD_NAME)}, "region": S, "station": S,
                       "source": SOURCE_ARG}, ["hazard_type"]), self.find_similar_events),
            Tool("get_forecast",
                 "Dự báo thời tiết và chất lượng không khí 1–3 ngày tới cho một điểm hoặc tỉnh (Open-Meteo): nhiệt "
                 "độ cao/thấp nhất, lượng mưa, khả năng mưa, gió giật, chỉ số UV, AQI cao nhất mỗi ngày.",
                 _obj({"place": S, "days": {**I, "description": "1–3"}}, ["place"]), self.get_forecast),
            Tool("get_insight_facts",
                 "Các phát hiện từ phân tích dữ liệu lịch sử (EDA): mùa vụ, chu kỳ ngày, tương quan, nguy cơ… "
                 "cho một điểm, vùng hoặc toàn quốc.",
                 _obj({"scope": {**S, "description": "station_id, mã vùng, tên tỉnh hoặc 'national'"},
                       "topic": S, "hazard_type": {"type": "string", "enum": list(HAZARD_NAME)}}),
                 self.get_insight_facts),
        ]

    async def get_current_conditions(self, place: str, source: str | None = None) -> dict:
        sts = self.resolve(place)
        if not sts:
            return {"error": f"không tìm thấy địa điểm '{place}'"}
        src = self._src(source)
        rows = await self.db.fetch(SQL_CURRENT, src, [s.station_id for s in sts])
        out = []
        for r in rows:
            out.append({"station": self.station_label(r["station_id"]), "time": vn_time(r["event_time"]),
                        "temperature_c": r1(r["temperature_2m"]), "humidity_pct": r1(r["relative_humidity"], 0),
                        "precip_1h_mm": r1(r["precip_1h"]), "wind_kmh": r1(r["wind_speed_10m"]),
                        "gust_kmh": r1(r["wind_gusts_10m"]), "pressure_hpa": r1(r["surface_pressure"]),
                        "pm2_5": r1(r["pm2_5"]), "aqi": r1(r["aqi"], 0)})
        return {"source": src, "stations": out} if out else {"source": src, "stations": [],
                                                              "note": "chưa có số liệu trong 6 giờ qua"}

    async def get_timeseries(self, station: str, metric: str, hours: int = 72, bucket: str = "hour",
                             end: str | None = None, source: str | None = None) -> dict:
        st = self._one(station)
        if metric not in METRICS:
            return {"error": f"biến không hợp lệ: {metric}"}
        src = self._src(source)
        hours = max(1, min(int(hours), 720))
        col = METRICS[metric][1 if bucket == "hour" else 2]
        if col is None:
            return {"error": f"{metric} không có tổng hợp theo {bucket}"}
        view = "obs_hourly" if bucket == "hour" else "obs_daily"
        t_end = parse_time(end) or await self.clock(src)
        rows = await self.db.fetch(
            f"SELECT bucket, {col} AS v FROM {view} WHERE station_id = $1 AND source = $2 "
            f"AND bucket > $4::timestamptz - make_interval(hours => $3::int) AND bucket <= $4::timestamptz "
            f"AND {col} IS NOT NULL ORDER BY bucket",
            st.station_id, src, hours, t_end)
        vals = [float(r["v"]) for r in rows]
        if not vals:
            return {"station": self.station_label(st.station_id), "metric": metric, "points": [],
                    "note": "chưa có số liệu"}
        step = max(1, len(rows) // 48)                      # tối đa ~48 điểm để gọn ngữ cảnh
        pts = [[vn_time(r["bucket"]), r1(r["v"])] for r in rows[::step]]
        imax = max(range(len(vals)), key=vals.__getitem__)
        imin = min(range(len(vals)), key=vals.__getitem__)
        extra = {"sum": r1(sum(vals))} if metric == "precipitation" else {}   # mưa: tổng lượng trong khoảng
        return {"station": self.station_label(st.station_id), "metric": metric, "unit": METRICS[metric][3],
                "bucket": bucket, "hours": hours, "n": len(vals), **extra, "mean": r1(sum(vals) / len(vals)),
                "max": r1(vals[imax]), "max_time": vn_time(rows[imax]["bucket"]),
                "min": r1(vals[imin]), "min_time": vn_time(rows[imin]["bucket"]),
                "first": r1(vals[0]), "last": r1(vals[-1]), "change": r1(vals[-1] - vals[0]), "points": pts}

    async def compare_to_baseline(self, station: str, metric: str, period: str = "now", at: str | None = None,
                                  source: str | None = None) -> dict:
        st = self._one(station)
        if metric not in METRICS:
            return {"error": f"biến không hợp lệ: {metric}"}
        src = self._src(source)
        col = METRICS[metric][0]
        t_at = parse_time(at)
        if t_at is not None:
            row = await self.db.fetchrow(
                f"SELECT {col} AS v, event_time AS t FROM observations WHERE station_id = $1 AND source = $2 "
                f"AND {col} IS NOT NULL "
                f"AND event_time BETWEEN $3 - interval '90 minutes' AND $3 + interval '90 minutes' "
                f"ORDER BY abs(extract(epoch FROM event_time - $3)) LIMIT 1", st.station_id, src, t_at)
            period = "now"
        elif period == "24h":
            row = await self.db.fetchrow(
                f"SELECT avg({col}) AS v, max(event_time) AS t, count(*) AS n FROM observations "
                f"WHERE station_id = $1 AND source = $2 AND event_time > rwav_now($2) - interval '24 hours' "
                f"AND {col} IS NOT NULL", st.station_id, src)
        else:
            row = await self.db.fetchrow(
                f"SELECT {col} AS v, event_time AS t FROM observations WHERE station_id = $1 AND source = $2 "
                f"AND {col} IS NOT NULL AND event_time > rwav_now($2) - interval '6 hours' "
                f"ORDER BY event_time DESC LIMIT 1",
                st.station_id, src)
        if row is None or row["v"] is None:
            return {"station": self.station_label(st.station_id), "metric": metric, "note": "chưa có số liệu"}
        t = row["t"]
        local = t.astimezone(UTC) + VN
        if period == "24h":
            c = await self.db.fetchrow(
                "SELECT avg(mean) AS mean, avg(std) AS std, avg(p05) AS p05, avg(p50) AS p50, avg(p95) AS p95, "
                "avg(p99) AS p99, avg(p01) AS p01, min(n_samples) AS n FROM climatology "
                "WHERE station_id = $1 AND metric = $2 AND month = $3", st.station_id, metric, local.month)
        else:
            c = await self.db.fetchrow(
                "SELECT mean, std, p01, p05, p50, p95, p99, n_samples AS n FROM climatology "
                "WHERE station_id = $1 AND metric = $2 AND month = $3 AND hour = $4",
                st.station_id, metric, local.month, local.hour)
        v = float(row["v"])
        out = {"station": self.station_label(st.station_id), "metric": metric, "unit": METRICS[metric][3],
               "period": "trung bình 24 giờ qua" if period == "24h" else
               ("giá trị tại thời điểm hỏi" if t_at is not None else "giá trị mới nhất"),
               "time": vn_time(t), "value": r1(v), "month": local.month,
               "hour": None if period == "24h" else local.hour}
        if c is None or c["mean"] is None:
            out["note"] = "chưa có khí hậu nền cho điểm/biến này"
            return out
        std = float(c["std"] or 0)
        diff = v - float(c["mean"])
        band = ("trên p99: thuộc 1% cao nhất" if c["p99"] is not None and v > c["p99"] else
                "p95–p99: thuộc 5% cao nhất" if c["p95"] is not None and v > c["p95"] else
                "dưới p01: thuộc 1% thấp nhất" if c["p01"] is not None and v < c["p01"] else
                "p01–p05: thuộc 5% thấp nhất" if c["p05"] is not None and v < c["p05"] else
                "p05–p95: trong khoảng thường gặp")
        out.update({"baseline_mean": r1(c["mean"]), "baseline_std": r1(std), "p05": r1(c["p05"]),
                    "p50": r1(c["p50"]), "p95": r1(c["p95"]), "p99": r1(c["p99"]), "diff": r1(diff),
                    "z": r1(diff / std, 2) if std > 0 else None, "band": band,
                    "baseline_years": "khí hậu nền ERA5/CAMS", "n_samples": int(c["n"] or 0)})
        return out

    async def get_anomalies(self, region: str | None = None, station: str | None = None, metric: str | None = None,
                            hours: int = 24, source: str | None = None) -> dict:
        src = self._src(source)
        ids = None
        if station:
            ids = [s.station_id for s in self.resolve(station)]
        elif region:
            ids = [s.station_id for s in self.resolve(region)] or None
            if ids is None:
                return {"error": f"không rõ vùng '{region}'"}
            ids = [s.station_id for s in self.stations if s.region_code == self.by_id[ids[0]].region_code]
        rows = await self.db.fetch(
            "SELECT station_id, event_time, metric, value, expected, deviation, anomaly_type FROM anomaly_events "
            "WHERE source = $1 AND event_time > rwav_now($1) - make_interval(hours => $2) "
            "AND ($3::text[] IS NULL OR station_id = ANY($3)) AND ($4::text IS NULL OR metric = $4) "
            "ORDER BY event_time DESC LIMIT 20", src, max(1, min(int(hours), 720)), ids, metric)
        return {"source": src, "hours": hours, "count": len(rows), "events": [
            {"station": self.station_label(r["station_id"]), "time": vn_time(r["event_time"]), "metric": r["metric"],
             "value": r1(r["value"]), "expected": r1(r["expected"]), "z": r1(r["deviation"], 2),
             "type": r["anomaly_type"]} for r in rows]}

    async def get_active_alerts(self, region: str | None = None, source: str | None = None) -> dict:
        src = self._src(source)
        code = None
        if region:
            got = self.resolve(region)
            code = got[0].region_code if got else region
        rows = await self.db.fetch(
            "SELECT * FROM alerts WHERE source = $1 AND status <> 'resolved' AND ($2::text IS NULL OR region = $2) "
            "ORDER BY updated_at DESC LIMIT 20", src, code)
        return {"source": src, "count": len(rows), "alerts": [self._alert_brief(r) for r in rows]}

    def _alert_brief(self, r) -> dict:
        return {"alert_id": str(r["alert_id"]), "title": r["title"] or HAZARD_NAME.get(r["hazard_type"]),
                "hazard_type": r["hazard_type"], "severity": r["severity"], "status": r["status"],
                "region": REGION_NAME.get(r["region"], r["region"]), "n_stations": len(r["station_ids"] or []),
                "peak_value": r1(r["peak_value"]),
                "peak_station": self.station_label(r["peak_station_id"]) if r["peak_station_id"] else None,
                "started": vn_time(r["started_at"]), "updated": vn_time(r["updated_at"]),
                "resolved": vn_time(r["resolved_at"])}

    async def get_alert_detail(self, alert_id: str) -> dict:
        import uuid

        try:
            aid = uuid.UUID(str(alert_id))
        except ValueError:
            return {"error": "alert_id không hợp lệ"}
        r = await self.db.fetchrow("SELECT * FROM alerts WHERE alert_id = $1", aid)
        if r is None:
            return {"error": "không có cảnh báo này"}
        hist = await self.db.fetch(
            "SELECT changed_at, old_status, new_status, old_severity, new_severity FROM alert_history "
            "WHERE alert_id = $1 ORDER BY changed_at", aid)
        out = self._alert_brief(r)
        out["source"] = r["source"]
        out["summary"] = r["summary"]
        out["duration_h"] = r1(((r["resolved_at"] or r["updated_at"]) - r["started_at"]).total_seconds() / 3600)
        metric = HAZARD_METRIC.get(r["hazard_type"], "temperature_2m")
        if r["hazard_type"] == "air_quality":
            metric = "aqi"
        cur = await self.db.fetch(SQL_CURRENT, r["source"], list(r["station_ids"] or []))
        col = {"temperature_2m": "temperature_2m", "aqi": "aqi", "wind_gusts_10m": "wind_gusts_10m",
               "precipitation": "precip_1h"}.get(metric, "temperature_2m")
        out["stations"] = [{"station": self.station_label(c["station_id"]), "current": r1(c[col]),
                            "time": vn_time(c["event_time"])} for c in cur][:12]
        out["unit"] = METRICS.get(metric, ("", "", "", ""))[3]
        out["history"] = [{"time": vn_time(h["changed_at"]), "status": h["new_status"], "severity": h["new_severity"]}
                          for h in hist]
        rule = (self.rules.get("hazards") or {}).get(r["hazard_type"])
        if rule:
            out["thresholds"] = [{"threshold": lv.get("threshold"), "label": lv.get("label"),
                                  "severity": lv.get("severity")} for lv in rule.get("levels", [])]
            out["threshold_input"] = rule.get("input")
            out["threshold_unit"] = rule.get("unit")
        return out

    async def top_extremes(self, metric: str, hours: int = 24, n: int = 5, order: str = "max",
                           region: str | None = None, source: str | None = None) -> dict:
        if metric not in METRICS or METRICS[metric][1] is None:
            return {"error": f"biến không hợp lệ: {metric}"}
        src = self._src(source)
        col = METRICS[metric][1]
        agg = "min" if order == "min" else "max"
        if metric == "precipitation" and order != "min":
            agg = "sum"                                   # mưa: tổng lượng trong khoảng thời gian
        ids = None
        if region:
            got = self.resolve(region)
            if not got:
                return {"error": f"không rõ vùng '{region}'"}
            ids = [s.station_id for s in self.stations if s.region_code == got[0].region_code]
        rows = await self.db.fetch(
            f"SELECT station_id, {agg}({col}) AS v FROM obs_hourly WHERE source = $1 "
            f"AND bucket > rwav_now($1) - make_interval(hours => $2) AND {col} IS NOT NULL "
            f"AND ($3::text[] IS NULL OR station_id = ANY($3)) GROUP BY 1 "
            f"ORDER BY 2 {'ASC' if agg == 'min' else 'DESC'} "
            f"LIMIT $4", src, max(1, min(int(hours), 720)), ids, max(1, min(int(n), 15)))
        what = {"sum": f"tổng {hours} giờ", "max": "giá trị theo giờ cao nhất", "min": "giá trị theo giờ thấp nhất"}
        return {"metric": metric, "unit": METRICS[metric][3], "order": order, "hours": hours, "aggregate": what[agg],
                "items": [{"station": self.station_label(r["station_id"]), "value": r1(r["v"])} for r in rows]}

    async def find_similar_events(self, hazard_type: str, region: str | None = None, station: str | None = None,
                                  source: str | None = None) -> dict:
        src = self._src(source)
        code = None
        if station or region:
            got = self.resolve(station or region)
            code = got[0].region_code if got else None
        rows = await self.db.fetch(
            "SELECT * FROM alerts WHERE source = $1 AND hazard_type = $2 AND ($3::text IS NULL OR region = $3) "
            "ORDER BY started_at DESC LIMIT 8", src, hazard_type, code)
        return {"hazard_type": hazard_type, "count": len(rows), "events": [self._alert_brief(r) for r in rows],
                "note": "chỉ gồm cảnh báo hệ thống đã ghi nhận từ khi vận hành"}

    async def get_forecast(self, place: str, days: int = 2) -> dict:
        import httpx

        from services.api.forecast import fetch_forecast

        st = self._one(place)
        days = max(1, min(int(days), 3))
        now = datetime.now(UTC)
        hit = _FORECAST_CACHE.get(st.station_id)
        if hit is None or now - hit[0] > timedelta(minutes=30):
            async with httpx.AsyncClient(timeout=20) as client:
                data = await fetch_forecast(client, st.lat, st.lon)
            _FORECAST_CACHE[st.station_id] = (now, data)
        else:
            data = hit[1]
        today = (now + VN).strftime("%Y-%m-%d")
        out = []
        for d in data.get("daily", []):
            if d["date"] < today or len(out) >= days:
                continue
            out.append({"date": f"{d['date'][8:10]}/{d['date'][5:7]}", "temp_max_c": r1(d.get("temperature_2m_max")),
                        "temp_min_c": r1(d.get("temperature_2m_min")), "rain_mm": r1(d.get("precipitation_sum")),
                        "rain_prob_pct": r1(d.get("precipitation_probability_max"), 0),
                        "gust_max_kmh": r1(d.get("wind_gusts_10m_max")), "uv_max": r1(d.get("uv_index_max")),
                        "aqi_max": r1(d.get("aqi_max"), 0)})
        return {"station": self.station_label(st.station_id), "source": "dự báo Open-Meteo", "days": out}

    async def get_insight_facts(self, scope: str | None = None, topic: str | None = None,
                                hazard_type: str | None = None) -> dict:
        scopes = ["national"]
        if scope and scope != "national":
            got = self.resolve(scope)
            if got:
                s = got[0]
                scopes += [s.station_id, s.region_code, MACRO.get(s.region_code, "")]
            else:
                scopes.append(scope)
        nbs = HAZARD_NOTEBOOKS.get(hazard_type or "", None)
        rows = await self.db.fetch(
            "SELECT fact_id, topic, scope, statement, source_notebook FROM insight_facts WHERE scope = ANY($1) "
            "AND ($2::text IS NULL OR topic = $2) AND ($3::text[] IS NULL OR source_notebook = ANY($3)) "
            "ORDER BY (scope = 'national'), fact_id LIMIT 12", scopes, topic, nbs)
        return {"count": len(rows), "facts": [{"fact_id": r["fact_id"], "topic": r["topic"], "scope": r["scope"],
                                               "statement": r["statement"]} for r in rows]}


_FORECAST_CACHE: dict[str, tuple[datetime, dict]] = {}

SQL_CURRENT = """
WITH w AS (
  SELECT DISTINCT ON (station_id) station_id, event_time, temperature_2m, relative_humidity, wind_speed_10m,
         wind_gusts_10m, surface_pressure
  FROM observations WHERE source = $1 AND station_id = ANY($2) AND event_time > rwav_now($1) - interval '6 hours'
    AND temperature_2m IS NOT NULL ORDER BY station_id, event_time DESC
), a AS (
  SELECT DISTINCT ON (station_id) station_id, pm2_5, aqi FROM observations
  WHERE source = $1 AND station_id = ANY($2) AND event_time > rwav_now($1) - interval '6 hours' AND pm2_5 IS NOT NULL
  ORDER BY station_id, event_time DESC
), p AS (
  SELECT station_id, sum(precipitation) AS precip_1h FROM observations
  WHERE source = $1 AND station_id = ANY($2) AND event_time > rwav_now($1) - interval '1 hour' GROUP BY 1
)
SELECT w.*, a.pm2_5, a.aqi, p.precip_1h FROM w LEFT JOIN a USING (station_id) LEFT JOIN p USING (station_id)
ORDER BY w.station_id
"""


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
