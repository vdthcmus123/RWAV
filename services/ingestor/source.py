"""Nguồn Open-Meteo realtime: gọi API theo lô tọa độ và chuẩn hoá về `Observation`."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime

from rwav_common.openmeteo import (
    AIR_QUALITY_URL,
    CURRENT_AQ,
    CURRENT_WEATHER,
    FORECAST_URL,
    air_quality_current_params,
    forecast_current_params,
    parse_current,
    parse_past_hours,
    raise_for_response,
)
from rwav_common.ratelimit import WeightedRateLimiter
from rwav_common.schemas import Observation, utcnow
from rwav_common.stations import Station

Fetch = Callable[[str, dict], Awaitable[tuple[int, object]]]

KIND_WEATHER = "weather"
KIND_AQ = "aq"


def realtime_weight(n_locations: int, n_variables: int) -> float:
    """Ước lượng thận trọng trọng số 1 request realtime (bỏ qua hệ số số ngày, vì chưa rõ Open-Meteo
    tính 'current' như thế nào): mỗi điểm × số biến / 10."""
    return max(1.0, n_locations * n_variables / 10)


def chunks(seq: Sequence, size: int):
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


class OpenMeteoRealtime:
    def __init__(self, fetch: Fetch, limiter: WeightedRateLimiter | None = None, batch_size: int = 33) -> None:
        self.fetch = fetch
        self.limiter = limiter
        self.batch_size = batch_size
        # mốc thời gian gần nhất đã phát cho (trạm, loại) -> không phát lại khi API chưa cập nhật
        self.last_emitted: dict[tuple[str, str], int] = {}
        # Lần lấy AQ đầu tiên sau khi khởi động: lấy thêm vài giờ trước để QC tính được VN_AQI (NowCast cần
        # ≥ 2 trong 3 giờ gần nhất) ngay, kể cả khi hệ thống vừa tắt nhiều giờ.
        self.aq_warm = False
        self.aq_past_hours = 3

    async def _call(self, url: str, params: dict, n_loc: int, n_var: int):
        if self.limiter:
            self.limiter.acquire(realtime_weight(n_loc, n_var))
        status, body = await self.fetch(url, params)
        raise_for_response(status, body)
        return body

    async def poll(self, kind: str, stations: Sequence[Station]) -> list[Observation]:
        """Lấy giá trị hiện tại cho mọi trạm; chỉ trả về bản ghi có mốc thời gian MỚI."""
        out: list[Observation] = []
        ingest_time = utcnow()
        for batch in chunks(list(stations), self.batch_size):
            lats, lons = [s.lat for s in batch], [s.lon for s in batch]
            if kind == KIND_WEATHER:
                body = await self._call(FORECAST_URL, forecast_current_params(lats, lons), len(batch),
                                        len(CURRENT_WEATHER) + 1)
                readings = parse_current(body, CURRENT_WEATHER, with_minutely_precip=True)
            else:
                past = 0 if self.aq_warm else self.aq_past_hours
                body = await self._call(AIR_QUALITY_URL, air_quality_current_params(lats, lons, past), len(batch),
                                        len(CURRENT_AQ) * (1 + past))
                readings = parse_current(body, CURRENT_AQ)
                if past:
                    history = parse_past_hours(body, CURRENT_AQ, before=min(r.time for r in readings))
                    for st, rows in zip(batch, history, strict=False):
                        out += [Observation(station_id=st.station_id, source="open_meteo",
                                            event_time=datetime.fromtimestamp(t, UTC), ingest_time=ingest_time,
                                            lat=st.lat, lon=st.lon, metrics=vals) for t, vals in rows]
            if len(readings) != len(batch):
                raise ValueError(f"API trả {len(readings)} điểm, gửi {len(batch)}")
            for st, r in zip(batch, readings, strict=True):
                key = (st.station_id, kind)
                if self.last_emitted.get(key) == r.time:
                    continue
                if all(v is None for v in r.values.values()):
                    continue
                out.append(Observation(
                    station_id=st.station_id,
                    source="open_meteo",
                    event_time=datetime.fromtimestamp(r.time, UTC),
                    ingest_time=ingest_time,
                    lat=st.lat,
                    lon=st.lon,
                    metrics=r.values,
                ))
                self.last_emitted[key] = r.time
        if kind == KIND_AQ:
            self.aq_warm = True
        return out
