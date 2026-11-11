"""Schema message trao đổi qua Kafka (mục 6.2 của RWAV.md).

Mọi message là JSON, có `schema_version` để có thể nâng cấp schema về sau.
Thời gian luôn là UTC, có múi giờ (datetime naive bị từ chối).
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

# Tên biến quan trắc chuẩn (theo tên của Open-Meteo) -> tên cột trong bảng observations
METRIC_TO_COLUMN: dict[str, str] = {
    "temperature_2m": "temperature_2m",
    "relative_humidity_2m": "relative_humidity",
    "precipitation": "precipitation",
    "wind_speed_10m": "wind_speed_10m",
    "wind_gusts_10m": "wind_gusts_10m",
    "wind_direction_10m": "wind_direction",
    "surface_pressure": "surface_pressure",
    "pm2_5": "pm2_5",
    "pm10": "pm10",
    "aqi": "aqi",
}
METRICS: frozenset[str] = frozenset(METRIC_TO_COLUMN)

WEATHER_METRICS: frozenset[str] = METRICS - {"pm2_5", "pm10", "aqi"}
AQI_METRICS: frozenset[str] = frozenset({"pm2_5", "pm10", "aqi"})

STATION_ID_PATTERN = r"^VN-[A-Z]{2,4}-\d{3}$"


def _to_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise ValueError("datetime phải có múi giờ (timezone-aware)")
    return value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(_to_utc)]
StationId = Annotated[str, Field(pattern=STATION_ID_PATTERN)]


def utcnow() -> datetime:
    return datetime.now(UTC)


class _Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=False)

    schema_version: int = 1

    def to_bytes(self) -> bytes:
        return self.model_dump_json().encode("utf-8")

    @classmethod
    def from_bytes(cls, raw: bytes | str) -> _Message:
        return cls.model_validate_json(raw)


Source = Literal["open_meteo", "aqicn", "openaq", "simulator", "replay", "loadtest"]   # loadtest: tuần 13
QcFlag = Literal["ok", "suspect", "bad"]


class Observation(_Message):
    station_id: StationId
    source: Source
    event_time: UtcDatetime
    ingest_time: UtcDatetime = Field(default_factory=utcnow)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    metrics: dict[str, float | None]
    qc_flag: QcFlag | None = None
    qc_reasons: list[str] = Field(default_factory=list)
    trace_id: str | None = None

    @field_validator("metrics")
    @classmethod
    def _check_metrics(cls, v: dict[str, Any]) -> dict[str, float | None]:
        unknown = set(v) - METRICS
        if unknown:
            raise ValueError(f"metric không hợp lệ: {sorted(unknown)}")
        # NaN/inf từ API -> None, để QC xử lý như giá trị thiếu
        return {
            k: (None if val is None or not math.isfinite(val) else float(val))
            for k, val in v.items()
        }

    def to_db_row(self) -> dict[str, Any]:
        """Dòng cho bảng observations (dạng wide)."""
        row: dict[str, Any] = {col: None for col in METRIC_TO_COLUMN.values()}
        for metric, value in self.metrics.items():
            row[METRIC_TO_COLUMN[metric]] = value
        row.update(
            station_id=self.station_id,
            event_time=self.event_time,
            source=self.source,
            qc_flag=self.qc_flag,
            qc_reasons=self.qc_reasons or None,
            ingest_time=self.ingest_time,
        )
        return row


AnomalyType = Literal["spike", "drift", "level_shift", "persistent", "stuck", "unknown"]


class AnomalyEvent(_Message):
    anomaly_id: UUID = Field(default_factory=uuid4)
    station_id: StationId
    source: Source = "open_meteo"
    event_time: UtcDatetime
    metric: str
    value: float
    expected: float
    deviation: float                       # z-score (hoặc tỉ lệ so với ngưỡng nếu chưa có khí hậu nền)
    score: float = 0.0                     # độ mạnh tổng hợp, dùng để xếp hạng (|z| hoặc tương đương)
    detectors: dict[str, float] = Field(default_factory=dict)
    anomaly_type: AnomalyType = "unknown"
    trace_id: str | None = None

    @field_validator("metric")
    @classmethod
    def _check_metric(cls, v: str) -> str:
        if v not in METRICS:
            raise ValueError(f"metric không hợp lệ: {v}")
        return v


HazardType = Literal["heat", "cold", "heavy_rain", "strong_wind", "air_quality", "storm", "anomaly"]
Severity = Literal["info", "low", "medium", "high", "extreme"]
AlertStatus = Literal["open", "escalated", "resolved"]

SEVERITY_ORDER: dict[str, int] = {"info": 0, "low": 1, "medium": 2, "high": 3, "extreme": 4}


class Alert(_Message):
    alert_id: UUID = Field(default_factory=uuid4)
    source: Source = "open_meteo"
    hazard_type: HazardType
    severity: Severity
    status: AlertStatus
    region: str                            # mã vùng khí hậu (tbb, dbb, ...)
    title: str = ""                        # tên mức hiện tại, VD "Nắng nóng gay gắt"
    station_ids: list[StationId] = Field(min_length=1)
    started_at: UtcDatetime
    updated_at: UtcDatetime
    resolved_at: UtcDatetime | None = None
    peak_value: float
    peak_station_id: str | None = None
    summary: str = ""
    trace_id: str | None = None


class DeadLetter(_Message):
    """Bản ghi gửi vào topic dlq kèm lý do lỗi."""

    original_topic: str
    partition: int | None = None
    offset: int | None = None
    error: str
    stage: str  # service phát hiện lỗi, VD 'qc-processor'
    payload: str  # message gốc (đã decode utf-8, thay ký tự lỗi)
    failed_at: UtcDatetime = Field(default_factory=utcnow)
