"""Máy trạng thái cảnh báo (mục 9 RWAV.md) — logic thuần, không Kafka/DB, test được.

Mỗi (nguồn, hazard, trạm) có một StationState:
  - vào trạng thái hoạt động khi giá trị chạm ngưỡng thấp nhất của hazard;
  - chỉ thoát khi giá trị ra khỏi (ngưỡng thấp nhất ∓ margin) LIÊN TỤC `hold` (hysteresis), hoặc không còn tín hiệu
    sau `expire` (hazard theo sự kiện).
Các trạm gom thành một cảnh báo theo (nguồn, hazard, vùng):
  open ──(mức tăng / lan rộng)──► escalated ──► … ──(mọi trạm đã thoát)──► resolved
Mức của cảnh báo không giảm khi đang mở (chỉ leo thang). Mỗi lần đổi trạng thái/mức -> phát Alert và (nếu không
trong cooldown) gửi thông báo. Thay đổi danh sách trạm/đỉnh -> phát Alert cập nhật, tối đa mỗi `min_update`.
Thời gian dùng event_time của số liệu (không dùng đồng hồ máy) để phát lại/bơm dữ liệu quá khứ vẫn đúng.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from rwav_common.schemas import Alert

SEVERITY_ORDER = ["info", "low", "medium", "high", "extreme"]
NAMESPACE = uuid.UUID("0b8c5a9e-61a4-4d34-a8a1-0e7a6c2d5f11")


@dataclass(frozen=True)
class Level:
    threshold: float
    severity: str
    label: str


@dataclass(frozen=True)
class HazardRule:
    hazard: str
    label: str
    input: str
    unit: str
    direction: str                 # "high" | "low"
    levels: tuple[Level, ...]      # tăng dần theo mức độ
    margin: float = 0.0
    hold: timedelta = timedelta(hours=2)
    expire: timedelta | None = None
    min_hours: float = 0.0

    def level_of(self, v: float) -> int | None:
        """Chỉ số mức cao nhất đạt được (None nếu chưa chạm mức thấp nhất)."""
        hit = None
        for i, lv in enumerate(self.levels):
            if (v >= lv.threshold) if self.direction == "high" else (v <= lv.threshold):
                hit = i
        return hit

    def is_clear(self, v: float) -> bool:
        """Đã ra khỏi vùng nguy hiểm kể cả biên hysteresis."""
        t0 = self.levels[0].threshold
        return v < t0 - self.margin if self.direction == "high" else v > t0 + self.margin

    def worse(self, a: float, b: float) -> bool:
        return a > b if self.direction == "high" else a < b


@dataclass
class Rules:
    hazards: dict[str, HazardRule]
    cooldown: timedelta = timedelta(hours=3)
    min_update: timedelta = timedelta(minutes=5)
    spread_factor: float = 2.0
    precip_mode: dict[str, str] = field(default_factory=dict)

    def by_input(self, name: str) -> list[HazardRule]:
        return [h for h in self.hazards.values() if h.input == name]


def load_rules(path: str | Path) -> Rules:
    import yaml

    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return rules_from_dict(cfg)


def rules_from_dict(cfg: dict[str, Any]) -> Rules:
    hazards = {}
    for key, h in cfg["hazards"].items():
        levels = tuple(Level(float(x["threshold"]), x["severity"], x["label"]) for x in h["levels"])
        hazards[key] = HazardRule(
            hazard=key, label=h["label"], input=h["input"], unit=h.get("unit", ""), direction=h["direction"],
            levels=levels, margin=float(h.get("margin", 0)), hold=timedelta(minutes=float(h.get("hold_minutes", 120))),
            expire=timedelta(minutes=float(h["expire_minutes"])) if h.get("expire_minutes") else None,
            min_hours=float(h.get("min_hours", 0)))
    return Rules(hazards=hazards, cooldown=timedelta(minutes=float(cfg.get("cooldown_minutes", 180))),
                 min_update=timedelta(minutes=float(cfg.get("min_update_minutes", 5))),
                 spread_factor=float(cfg.get("spread_factor", 2)), precip_mode=dict(cfg.get("precip_mode", {})))


@dataclass
class StationState:
    active: bool = False
    level: int = 0
    value: float = 0.0
    peak: float | None = None
    clear_since: datetime | None = None
    last_signal: datetime | None = None


@dataclass
class GroupAlert:
    alert_id: uuid.UUID
    source: str
    hazard: str
    region: str
    status: str
    severity_idx: int                  # chỉ số mức trong rule.levels
    started_at: datetime
    updated_at: datetime
    stations_at_open: int
    stations: set[str] = field(default_factory=set)
    peak_value: float = 0.0
    peak_station: str | None = None
    spread_escalated: bool = False
    last_emit: datetime | None = None


@dataclass
class Notice:
    """Thông báo cần gửi ra kênh ngoài (Telegram...) — chỉ khi mở mới, leo thang, kết thúc."""

    alert: Alert
    reason: str                        # "open" | "escalated" | "resolved"


class AlertEngine:
    def __init__(self, rules: Rules, station_region: dict[str, str], station_name: dict[str, str] | None = None,
                 region_name: dict[str, str] | None = None, stale: timedelta = timedelta(hours=6)) -> None:
        self.rules = rules
        # hazard theo giá trị (nóng, AQI...) không có expire: nếu trạm không còn số liệu quá `stale` (hệ thống tắt,
        # nguồn ngừng gửi, AQI chưa tính được) thì kết thúc, tránh cảnh báo treo "đang mở" hàng chục giờ
        self.stale = stale
        self.region_of = station_region
        self.name_of = station_name or {}
        self.region_name = region_name or {}
        self.stations: dict[tuple[str, str, str], StationState] = {}
        self.groups: dict[tuple[str, str, str], GroupAlert] = {}
        # (nguồn, hazard, vùng) -> (thời điểm kết thúc, mức) của cảnh báo gần nhất: dùng cho cooldown thông báo
        self.closed: dict[tuple[str, str, str], tuple[datetime, int]] = {}

    # ------------------------------------------------------------------ đầu vào
    def update(self, source: str, input_name: str, station_id: str, value: float | None, t: datetime,
               extra: dict[str, float] | None = None) -> tuple[list[Alert], list[Notice]]:
        """Một giá trị mới của `input_name` tại trạm -> các Alert cần phát + thông báo cần gửi."""
        out: list[Alert] = []
        notes: list[Notice] = []
        if value is None or station_id not in self.region_of:
            return out, notes
        for rule in self.rules.by_input(input_name):
            if rule.min_hours and (extra or {}).get("hours", 0) < rule.min_hours:
                continue
            self._update_station(rule, source, station_id, float(value), t)
            a, n = self._refresh_group(rule, source, self.region_of[station_id], t)
            out += a
            notes += n
        return out, notes

    def tick(self, source: str, now: datetime) -> tuple[list[Alert], list[Notice]]:
        """Kết thúc trạm của hazard theo sự kiện đã quá hạn (expire) hoặc trạm mất số liệu quá `stale`,
        rồi cập nhật nhóm."""
        out: list[Alert] = []
        notes: list[Notice] = []
        touched: set[tuple[str, str]] = set()
        for (src, hz, sid), st in self.stations.items():
            rule = self.rules.hazards.get(hz)
            if src != source or rule is None or not st.active or st.last_signal is None:
                continue
            if now - st.last_signal > (rule.expire or self.stale):
                st.active = False
                touched.add((hz, self.region_of[sid]))
        for hz, region in touched:
            a, n = self._refresh_group(self.rules.hazards[hz], source, region, now)
            out += a
            notes += n
        return out, notes

    def restore(self, alert: Alert) -> None:
        """Khôi phục cảnh báo đang mở từ DB khi khởi động lại: các trạm của nó coi như đang hoạt động."""
        rule = self.rules.hazards.get(alert.hazard_type)
        if rule is None or alert.status == "resolved":
            return
        idx = next((i for i, lv in enumerate(rule.levels) if lv.severity == alert.severity), 0)
        g = GroupAlert(alert.alert_id, alert.source, rule.hazard, alert.region, alert.status, idx, alert.started_at,
                       alert.updated_at, len(alert.station_ids), set(alert.station_ids), alert.peak_value,
                       alert.peak_station_id, alert.status == "escalated", alert.updated_at)
        self.groups[(alert.source, rule.hazard, alert.region)] = g
        for sid in alert.station_ids:
            self.stations[(alert.source, rule.hazard, sid)] = StationState(
                active=True, level=idx, value=alert.peak_value, peak=alert.peak_value, last_signal=alert.updated_at)

    def reset_source(self, source: str) -> int:
        """Quên mọi trạng thái của một nguồn (trước khi phát lại từ đầu). Trả số mục đã xoá."""
        n = 0
        for d in (self.stations, self.groups, self.closed):
            for k in [k for k in d if k[0] == source]:
                del d[k]
                n += 1
        return n

    # ------------------------------------------------------------------ nội bộ
    def _update_station(self, rule: HazardRule, source: str, sid: str, v: float, t: datetime) -> None:
        st = self.stations.setdefault((source, rule.hazard, sid), StationState())
        st.value = v
        st.last_signal = t
        lvl = rule.level_of(v)
        if lvl is not None:
            if not st.active:
                st.peak = None
            st.active = True
            st.level = lvl
            st.clear_since = None
            if st.peak is None or rule.worse(v, st.peak):
                st.peak = v
        elif st.active:
            if rule.is_clear(v):
                st.clear_since = st.clear_since or t
                if t - st.clear_since >= rule.hold:
                    st.active = False
            else:
                st.clear_since = None  # còn trong biên hysteresis: giữ cảnh báo, đếm lại

    def _refresh_group(self, rule: HazardRule, source: str, region: str, t: datetime
                       ) -> tuple[list[Alert], list[Notice]]:
        key = (source, rule.hazard, region)
        members = {sid: st for (src, hz, sid), st in self.stations.items()
                   if src == source and hz == rule.hazard and self.region_of.get(sid) == region and st.active}
        g = self.groups.get(key)
        if not members:
            if g is None:
                return [], []
            g.status = "resolved"
            g.updated_at = t
            alert = self._to_alert(rule, g, resolved_at=t)
            del self.groups[key]
            self.closed[key] = (t, g.severity_idx)
            return [alert], [Notice(alert, "resolved")]

        cur = max(st.level for st in members.values())
        peak_sid, peak_st = max(members.items(), key=lambda kv: kv[1].peak if rule.direction == "high" else -kv[1].peak)
        if g is None:
            g = GroupAlert(uuid.uuid5(NAMESPACE, f"{source}|{rule.hazard}|{region}|{t.isoformat()}"), source,
                           rule.hazard, region, "open", cur, t, t, len(members), set(members),
                           peak_st.peak, peak_sid)
            self.groups[key] = g
            g.last_emit = t
            alert = self._to_alert(rule, g)
            last = self.closed.get(key)
            quiet = last is not None and t - last[0] < self.rules.cooldown and cur <= last[1]
            return [alert], ([] if quiet else [Notice(alert, "open")])

        changed = set(members) != g.stations or g.peak_station != peak_sid or g.peak_value != peak_st.peak
        g.stations = set(members)
        g.peak_value, g.peak_station = peak_st.peak, peak_sid
        reason = None
        if cur > g.severity_idx:
            g.severity_idx = cur
            reason = "escalated"
        elif (not g.spread_escalated and len(members) >= 3
              and len(members) >= self.rules.spread_factor * max(g.stations_at_open, 1)):
            g.spread_escalated = True
            reason = "escalated"
        if reason:
            g.status = "escalated"
            g.updated_at = g.last_emit = t
            alert = self._to_alert(rule, g)
            return [alert], [Notice(alert, reason)]
        if changed and (g.last_emit is None or t - g.last_emit >= self.rules.min_update):
            g.updated_at = g.last_emit = t
            return [self._to_alert(rule, g)], []
        return [], []

    def _to_alert(self, rule: HazardRule, g: GroupAlert, resolved_at: datetime | None = None) -> Alert:
        lv = rule.levels[g.severity_idx]
        region = self.region_name.get(g.region, g.region)
        n = len(g.stations)
        where = self.name_of.get(g.peak_station or "", g.peak_station or "")
        val = f"{g.peak_value:.1f}".replace(".", ",")
        if g.status == "resolved":
            summary = f"Kết thúc: {lv.label.lower()} tại {region}. Đỉnh {val} {rule.unit} ({where})."
        else:
            summary = f"{lv.label} tại {region}: {n} điểm, {('cao' if rule.direction == 'high' else 'thấp')} nhất " \
                      f"{val} {rule.unit} ({where})."
        return Alert(alert_id=g.alert_id, source=g.source, hazard_type=rule.hazard, severity=lv.severity,
                     status=g.status, region=g.region, title=lv.label,
                     station_ids=sorted(g.stations), started_at=g.started_at,
                     updated_at=g.updated_at, resolved_at=resolved_at, peak_value=round(g.peak_value, 2),
                     peak_station_id=g.peak_station, summary=summary)
