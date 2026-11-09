# RWAV

> **Real-time weather & air quality intelligence for Vietnam**
> Hệ thống giám sát thời tiết – chất lượng không khí thời gian thực tại Việt Nam, tích hợp phát hiện bất thường, AI diễn giải insight và phát cảnh báo.

---

## Mục lục

1. [Tổng quan](#1-tổng-quan)
2. [Mục tiêu và phạm vi](#2-mục-tiêu-và-phạm-vi)
3. [Kiến trúc tổng thể](#3-kiến-trúc-tổng-thể)
4. [Nguồn dữ liệu](#4-nguồn-dữ-liệu)
5. [Luồng hoạt động chi tiết](#5-luồng-hoạt-động-chi-tiết)
6. [Thiết kế Kafka](#6-thiết-kế-kafka)
7. [Thiết kế cơ sở dữ liệu (TimescaleDB)](#7-thiết-kế-cơ-sở-dữ-liệu-timescaledb)
8. [Phát hiện bất thường (Anomaly Detection)](#8-phát-hiện-bất-thường-anomaly-detection)
9. [Hệ thống cảnh báo](#9-hệ-thống-cảnh-báo)
10. [Lớp AI: Insight & Interpretation](#10-lớp-ai-insight--interpretation)
11. [Backend API (FastAPI)](#11-backend-api-fastapi)
12. [Frontend (React)](#12-frontend-react)
13. [Giám sát hệ thống (Observability)](#13-giám-sát-hệ-thống-observability)
14. [Đánh giá thực nghiệm](#14-đánh-giá-thực-nghiệm)
15. [Triển khai và cấu trúc repo](#15-triển-khai-và-cấu-trúc-repo)
16. [Lộ trình thực hiện](#16-lộ-trình-thực-hiện)
17. [Kịch bản demo](#17-kịch-bản-demo)
18. [Rủi ro và phương án dự phòng](#18-rủi-ro-và-phương-án-dự-phòng)
19. [Gợi ý cấu trúc báo cáo](#19-gợi-ý-cấu-trúc-báo-cáo)

---

## 1. Tổng quan

RWAV thu thập liên tục dữ liệu khí tượng (nhiệt độ, độ ẩm, mưa, gió, áp suất) và chất lượng không khí (PM2.5, PM10, AQI) tại các điểm trên lãnh thổ Việt Nam. Dữ liệu đi qua một pipeline streaming (Kafka) để:

- **Làm sạch & kiểm soát chất lượng** (loại bỏ dữ liệu lỗi cảm biến/API).
- **Phát hiện bất thường** so với khí hậu nền (climatology) theo vị trí – mùa – giờ.
- **Đánh giá mức nguy hiểm** theo ngưỡng chính thức (nắng nóng, mưa lớn, AQI xấu…).
- **Sinh insight bằng AI** (LLM) giải thích hiện tượng dựa trên số liệu thật từ DB và kết quả EDA.
- **Phát cảnh báo** realtime tới dashboard và các kênh (Telegram, email, web push).

### Điểm nhấn của đồ án

| Khía cạnh | Điểm nhấn |
|---|---|
| Kỹ thuật dữ liệu | Pipeline streaming hoàn chỉnh: ingest → QC → anomaly → alert, có DLQ, idempotent, đo latency end-to-end |
| Khoa học dữ liệu | So sánh định lượng nhiều phương pháp anomaly detection trên dữ liệu có nhãn |
| AI | LLM dùng tool-calling có kiểm soát, insight luôn kèm bằng chứng số liệu |
| Sản phẩm | Giao diện bản đồ realtime, replay sự kiện lịch sử (bão Yagi 2024) |

---

## 2. Mục tiêu và phạm vi

### 2.1. Mục tiêu

1. Xây dựng pipeline thời gian thực xử lý dữ liệu thời tiết & AQI với độ trễ end-to-end < 5 giây (đối với dữ liệu streaming/simulator).
2. Xây dựng baseline khí hậu (climatology) cho từng điểm quan trắc từ dữ liệu lịch sử.
3. Triển khai và đánh giá ≥ 3 phương pháp phát hiện bất thường.
4. Xây dựng lớp AI sinh insight/diễn giải và trợ lý hỏi đáp tiếng Việt trên dữ liệu live.
5. Xây dựng hệ thống cảnh báo có vòng đời sự kiện, chống spam.
6. Xây dựng giao diện web trực quan, realtime.

### 2.2. Phạm vi

- **Địa lý:** Việt Nam — 34 điểm trung tâm tỉnh/thành (theo đơn vị hành chính từ 7/2025) + 30–60 điểm lưới bổ sung tại vùng hay xảy ra thiên tai (Bắc Trung Bộ, Trung Trung Bộ, Tây Bắc, Tây Nguyên, ĐBSCL).
- **Biến quan trắc:** `temperature_2m`, `relative_humidity_2m`, `precipitation`, `wind_speed_10m`, `wind_gusts_10m`, `wind_direction_10m`, `surface_pressure`, `pm2_5`, `pm10`, `aqi`.
- **Ngoài phạm vi:** dự báo thời tiết số trị (NWP), mô hình thủy văn/lũ chi tiết, ứng dụng di động native.

---

## 3. Kiến trúc tổng thể

```mermaid
flowchart TB
    subgraph SRC[Nguồn dữ liệu]
        OM[Open-Meteo API]
        AQ[AQICN / OpenAQ]
        SIM[Simulator]
        REP[Replayer - sự kiện lịch sử]
    end

    subgraph ING[Ingestion]
        I[ingestor]
    end

    subgraph K[Kafka - KRaft]
        RW[(raw.weather)]
        RA[(raw.aqi)]
        CL[(clean.observations)]
        AN[(anomalies)]
        AL[(alerts)]
        DLQ[(dlq)]
    end

    subgraph PROC[Stream processing]
        QC[qc-processor]
        AD[anomaly-processor]
        AM[alert-manager]
        SK[db-sink]
    end

    subgraph STORE[Lưu trữ]
        TS[(TimescaleDB)]
        RD[(Redis - cache/pubsub)]
    end

    subgraph AI[Lớp AI]
        IW[insight-worker]
        LLM[LLM API]
    end

    subgraph APP[Ứng dụng]
        API[FastAPI - REST + WebSocket]
        WEB[React dashboard]
        NOTI[Telegram / Email / Web push]
    end

    OM --> I
    AQ --> I
    I --> RW
    I --> RA
    SIM --> RW
    SIM --> RA
    REP --> RW
    REP --> RA
    RW --> QC
    RA --> QC
    QC --> CL
    QC --> DLQ
    CL --> AD
    CL --> SK
    AD --> AN
    AN --> AM
    AN --> SK
    AM --> AL
    AL --> SK
    AL --> IW
    SK --> TS
    IW --> LLM
    IW --> TS
    TS --> API
    AL --> API
    API --> RD
    API --> WEB
    AM --> NOTI
```

### 3.1. Danh sách thành phần

| Thành phần | Công nghệ | Vai trò |
|---|---|---|
| Message broker | Apache Kafka (KRaft mode) | Xương sống streaming, tách rời các service |
| Stream processing | Python + Quix Streams (hoặc `aiokafka` thuần) | QC, anomaly, alert |
| Database | TimescaleDB (PostgreSQL 16) | Lưu chuỗi thời gian, aggregate, sự kiện |
| Cache / pub-sub | Redis | Cache API, fan-out WebSocket |
| Backend | FastAPI, SQLAlchemy 2 (async), Pydantic v2 | REST, WebSocket, AI chat |
| ML | `river` (online), `scikit-learn`, `statsmodels` | Anomaly detection, dự báo AQI |
| AI | LLM API (tool calling) | Diễn giải, bản tin, hỏi đáp |
| Frontend | React, Vite, TypeScript, Tailwind, shadcn/ui, TanStack Query, Zustand, MapLibre GL, ECharts | Giao diện |
| Observability | Prometheus + Grafana (hoặc trang System health tự xây) | Metrics pipeline |
| Triển khai | Docker Compose | Chạy toàn bộ hệ thống bằng một lệnh |

---

## 4. Nguồn dữ liệu

| Nguồn | Dữ liệu | Tần suất | Ghi chú |
|---|---|---|---|
| Open-Meteo Forecast API | Thời tiết hiện tại & theo giờ | 15 phút – 1 giờ | Miễn phí, không cần key (dùng phi thương mại) |
| Open-Meteo Historical (ERA5) | Dữ liệu lịch sử theo giờ | Batch một lần | Dùng tính climatology & replay |
| Open-Meteo Air Quality API | PM2.5, PM10, AQI (mô hình CAMS) | 1 giờ | Bổ sung khi không có trạm |
| AQICN (WAQI) | AQI trạm đo thực tế | ~1 giờ | Cần token miễn phí |
| OpenAQ | PM2.5/PM10 trạm đo | Theo trạm | Cần API key |
| IBTrACS | Quỹ đạo bão lịch sử | Batch | Dùng cho replay bão & bản đồ |
| Simulator (tự xây) | Dữ liệu trạm giả lập | 5–10 giây | Bơm anomaly có nhãn để đánh giá |

> **Lưu ý:** API công khai chỉ cập nhật theo giờ/15 phút, nên **Simulator** và **Replayer** là hai nguồn giúp chứng minh khả năng streaming thực sự và phục vụ đánh giá định lượng.

---

## 5. Luồng hoạt động chi tiết

### 5.0. Luồng chuẩn bị (offline, chạy một lần)

```
Tải dữ liệu lịch sử ERA5 (1995–2024) cho mọi điểm
        │
        ▼
Tính climatology theo (station, month, hour):
  mean, std, p05, p50, p95, p99
        │
        ▼
Lưu bảng `climatology` + chạy notebook EDA
        │
        ▼
Trích xuất phát hiện EDA → bảng `insight_facts`
```

### 5.1. Ingestion

1. `ingestor` chạy scheduler (APScheduler), mỗi chu kỳ gọi API cho danh sách điểm (gom batch nhiều tọa độ trong một request để tránh rate-limit).
2. Chuẩn hóa về schema chung `Observation` (xem mục 6.2), gắn `event_time` (thời điểm quan trắc) và `ingest_time` (thời điểm nhận).
3. Gửi vào `raw.weather` / `raw.aqi` với **key = `station_id`** để đảm bảo thứ tự theo trạm trong cùng partition.
4. Retry với exponential backoff; lỗi kéo dài → ghi metric `ingest_errors_total` và log.

### 5.2. Simulator & Replayer

- **Simulator:** sinh dữ liệu theo climatology + chu kỳ ngày đêm + nhiễu; theo kịch bản có thể chèn anomaly (spike, drift, stuck, heatwave) và ghi nhãn ground-truth vào bảng `injected_anomalies`.
- **Replayer:** đọc dữ liệu lịch sử của một sự kiện (VD: bão Yagi 5–9/9/2024), phát lại vào Kafka với hệ số tốc độ (×60, ×360…). `event_time` được giữ nguyên hoặc dịch về hiện tại tùy chế độ.

### 5.3. Quality Control (`qc-processor`)

Mỗi bản ghi lần lượt qua các bước kiểm tra:

| Kiểm tra | Mô tả | Ví dụ |
|---|---|---|
| Schema | Đủ trường, đúng kiểu | Thiếu `event_time` → DLQ |
| Range | Giá trị vật lý hợp lệ | Nhiệt độ ngoài [-10, 50]°C ở VN → lỗi |
| Spike | Thay đổi quá nhanh so với bản ghi trước | Tăng 8°C trong 10 phút |
| Stuck | Giá trị không đổi bất thường | Độ ẩm y hệt nhau trong 6 giờ |
| Spatial | Lệch mạnh so với trạm lân cận (k-NN) | Trạm A 38°C, 5 trạm xung quanh 27°C |
| Duplicate | Trùng `station_id + event_time` | Bỏ qua |

Kết quả: gán `qc_flag` (`ok`, `suspect`, `bad`). Bản ghi `bad` → `dlq`; `ok`/`suspect` → `clean.observations`.

> **Tại sao QC phải đứng trước anomaly?** Nếu không, lỗi cảm biến sẽ bị nhận nhầm là "hiện tượng thời tiết bất thường" và sinh cảnh báo giả.

### 5.4. Anomaly Detection (`anomaly-processor`)

1. Đọc `clean.observations`, tra climatology tương ứng (cache trong bộ nhớ).
2. Chạy song song các detector (mục 8), mỗi detector trả về `score` và `is_anomaly`.
3. Kết hợp (ensemble/voting) → nếu bất thường, phát `AnomalyEvent` vào topic `anomalies`.
4. Duy trì state theo trạm (cửa sổ trượt, EWMA, mô hình online) trong bộ nhớ, checkpoint định kỳ.

### 5.5. Alert Manager (`alert-manager`)

1. Nhận `AnomalyEvent` + kiểm tra **ngưỡng hazard** trên dữ liệu clean (mục 9).
2. Gom nhóm theo `(region, hazard_type)` → tạo mới hoặc cập nhật sự kiện cảnh báo đang mở.
3. Áp dụng dedupe, cooldown, leo thang mức độ.
4. Phát vào topic `alerts` và gửi tới kênh thông báo.

### 5.6. Lưu trữ (`db-sink`)

- Consumer gom batch (VD: 500 bản ghi hoặc 1 giây) → `INSERT ... ON CONFLICT DO NOTHING/UPDATE` vào TimescaleDB.
- Commit offset **sau khi** ghi DB thành công (at-least-once + idempotent = hiệu quả exactly-once).

### 5.7. AI Insight (`insight-worker`)

1. Nhận alert mới hoặc alert leo thang từ topic `alerts`.
2. Thu thập ngữ cảnh: số liệu hiện tại, độ lệch so với baseline, lịch sử 72h, sự kiện tương tự trong quá khứ, `insight_facts` liên quan.
3. Gọi LLM với prompt có cấu trúc → sinh **Insight Card** (JSON) → lưu bảng `insights` → đẩy lên WebSocket.
4. Theo lịch (6:00 hằng ngày) sinh **bản tin tổng hợp**.

### 5.8. Phục vụ (`api` + `web`)

- FastAPI đọc TimescaleDB (qua continuous aggregates cho truy vấn nhanh), consume topic `alerts`/`anomalies` và broadcast qua WebSocket (Redis pub-sub để scale nhiều worker).
- React nhận dữ liệu realtime, cập nhật bản đồ, biểu đồ, feed cảnh báo.

### 5.9. Sơ đồ tuần tự: một đợt nắng nóng

```mermaid
sequenceDiagram
    participant S as Nguồn (API/Sim)
    participant K as Kafka
    participant Q as QC
    participant A as Anomaly
    participant M as Alert Manager
    participant I as Insight Worker
    participant DB as TimescaleDB
    participant W as Web

    S->>K: raw.weather (Hà Nội, 39.2°C, 14:00)
    K->>Q: consume
    Q->>K: clean.observations (qc_flag=ok)
    K->>A: consume
    A->>A: z = (39.2 - 33.1)/1.8 = 3.4
    A->>K: anomalies (score cao)
    K->>M: consume
    M->>M: ≥39°C → "nắng nóng đặc biệt gay gắt"
    M->>K: alerts (OPEN, severity=high)
    K->>DB: db-sink ghi observation/anomaly/alert
    K->>W: WebSocket push alert
    K->>I: consume alert
    I->>DB: lấy ngữ cảnh + insight_facts
    I->>I: gọi LLM → Insight Card
    I->>DB: lưu insight
    I->>W: WebSocket push insight
```

---

## 6. Thiết kế Kafka

### 6.1. Topics

| Topic | Key | Partitions | Retention | Nội dung |
|---|---|---|---|---|
| `raw.weather` | `station_id` | 6 | 3 ngày | Dữ liệu thời tiết thô |
| `raw.aqi` | `station_id` | 6 | 3 ngày | Dữ liệu AQI thô |
| `clean.observations` | `station_id` | 6 | 7 ngày | Dữ liệu đã QC (gộp thời tiết + AQI) |
| `anomalies` | `station_id` | 3 | 30 ngày | Sự kiện bất thường |
| `alerts` | `alert_id` | 3 | 30 ngày (compact) | Trạng thái cảnh báo mới nhất |
| `dlq` | — | 1 | 14 ngày | Bản ghi lỗi + lý do |
| `control` | — | 1 | 1 ngày | Lệnh điều khiển replay/simulator |

### 6.2. Message schema (Pydantic, JSON)

```python
class Observation(BaseModel):
    schema_version: int = 1
    station_id: str            # "VN-HN-001"
    source: Literal["open_meteo", "aqicn", "openaq", "simulator", "replay"]
    event_time: datetime       # UTC
    ingest_time: datetime      # UTC
    lat: float
    lon: float
    metrics: dict[str, float | None]   # {"temperature_2m": 39.2, "pm2_5": 85.0, ...}
    qc_flag: Literal["ok", "suspect", "bad"] | None = None
    qc_reasons: list[str] = []

class AnomalyEvent(BaseModel):
    schema_version: int = 1
    anomaly_id: UUID
    station_id: str
    event_time: datetime
    metric: str
    value: float
    expected: float            # baseline mean
    deviation: float           # z-score hoặc %
    detectors: dict[str, float]  # {"zscore": 3.4, "hst": 0.91, ...}
    anomaly_type: Literal["spike", "drift", "level_shift", "persistent", "unknown"]

class Alert(BaseModel):
    schema_version: int = 1
    alert_id: UUID
    hazard_type: Literal["heat", "cold", "heavy_rain", "strong_wind", "air_quality", "storm"]
    severity: Literal["info", "low", "medium", "high", "extreme"]
    status: Literal["open", "escalated", "resolved"]
    region: str
    station_ids: list[str]
    started_at: datetime
    updated_at: datetime
    peak_value: float
    summary: str
```

### 6.3. Nguyên tắc

- Consumer group riêng cho từng service.
- Bật `enable.idempotence=true` ở producer.
- Commit offset thủ công sau khi xử lý xong.
- Mọi message lỗi parse/validate → `dlq` kèm `error`, `original_topic`, `offset`.

---

## 7. Thiết kế cơ sở dữ liệu (TimescaleDB)

```sql
-- Danh mục trạm/điểm
CREATE TABLE stations (
    station_id   TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    province     TEXT NOT NULL,
    region       TEXT NOT NULL,           -- Bắc Bộ, Bắc Trung Bộ, ...
    lat          DOUBLE PRECISION NOT NULL,
    lon          DOUBLE PRECISION NOT NULL,
    elevation_m  REAL,
    kind         TEXT NOT NULL            -- 'province_center' | 'grid' | 'aqi_station'
);

-- Dữ liệu quan trắc (dạng wide)
CREATE TABLE observations (
    station_id        TEXT NOT NULL REFERENCES stations,
    event_time        TIMESTAMPTZ NOT NULL,
    source            TEXT NOT NULL,
    temperature_2m    REAL,
    relative_humidity REAL,
    precipitation     REAL,
    wind_speed_10m    REAL,
    wind_gusts_10m    REAL,
    wind_direction    REAL,
    surface_pressure  REAL,
    pm2_5             REAL,
    pm10              REAL,
    aqi               REAL,
    qc_flag           TEXT,
    ingest_time       TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (station_id, event_time, source)
);
SELECT create_hypertable('observations', 'event_time', chunk_time_interval => INTERVAL '1 day');

ALTER TABLE observations SET (timescaledb.compress, timescaledb.compress_segmentby = 'station_id');
SELECT add_compression_policy('observations', INTERVAL '7 days');

-- Aggregate theo giờ
CREATE MATERIALIZED VIEW obs_hourly
WITH (timescaledb.continuous) AS
SELECT station_id,
       time_bucket('1 hour', event_time) AS bucket,
       avg(temperature_2m)  AS temp_avg,
       max(temperature_2m)  AS temp_max,
       min(temperature_2m)  AS temp_min,
       sum(precipitation)   AS precip_sum,
       max(wind_gusts_10m)  AS gust_max,
       avg(pm2_5)           AS pm25_avg,
       max(aqi)             AS aqi_max
FROM observations
WHERE qc_flag IS DISTINCT FROM 'bad'
GROUP BY station_id, bucket;
SELECT add_continuous_aggregate_policy('obs_hourly',
    start_offset => INTERVAL '3 days', end_offset => INTERVAL '5 minutes',
    schedule_interval => INTERVAL '5 minutes');
-- Tương tự: obs_daily

-- Khí hậu nền
CREATE TABLE climatology (
    station_id TEXT NOT NULL,
    metric     TEXT NOT NULL,
    month      SMALLINT NOT NULL,
    hour       SMALLINT NOT NULL,
    mean       REAL, std REAL,
    p05 REAL, p50 REAL, p95 REAL, p99 REAL,
    n_samples  INT,
    PRIMARY KEY (station_id, metric, month, hour)
);

-- Sự kiện bất thường
CREATE TABLE anomaly_events (
    anomaly_id   UUID PRIMARY KEY,
    station_id   TEXT NOT NULL,
    event_time   TIMESTAMPTZ NOT NULL,
    metric       TEXT NOT NULL,
    value        REAL, expected REAL, deviation REAL,
    anomaly_type TEXT,
    detectors    JSONB,
    created_at   TIMESTAMPTZ DEFAULT now()
);
SELECT create_hypertable('anomaly_events', 'event_time');

-- Cảnh báo
CREATE TABLE alerts (
    alert_id     UUID PRIMARY KEY,
    hazard_type  TEXT NOT NULL,
    severity     TEXT NOT NULL,
    status       TEXT NOT NULL,
    region       TEXT NOT NULL,
    station_ids  TEXT[] NOT NULL,
    started_at   TIMESTAMPTZ NOT NULL,
    updated_at   TIMESTAMPTZ NOT NULL,
    resolved_at  TIMESTAMPTZ,
    peak_value   REAL,
    summary      TEXT
);
CREATE TABLE alert_history (            -- mỗi lần đổi trạng thái/mức độ
    alert_id UUID REFERENCES alerts, changed_at TIMESTAMPTZ,
    old_status TEXT, new_status TEXT, old_severity TEXT, new_severity TEXT
);

-- Insight do AI sinh ra
CREATE TABLE insights (
    insight_id  UUID PRIMARY KEY,
    kind        TEXT NOT NULL,            -- 'alert_card' | 'daily_bulletin' | 'chat'
    alert_id    UUID REFERENCES alerts,
    content     JSONB NOT NULL,           -- Insight Card có cấu trúc
    evidence    JSONB NOT NULL,           -- số liệu/truy vấn làm bằng chứng
    model       TEXT, prompt_version TEXT,
    created_at  TIMESTAMPTZ DEFAULT now()
);

-- Phát hiện từ EDA
CREATE TABLE insight_facts (
    fact_id    SERIAL PRIMARY KEY,
    topic      TEXT NOT NULL,             -- 'seasonality' | 'trend' | 'correlation' | ...
    scope      TEXT NOT NULL,             -- station/region/national
    statement  TEXT NOT NULL,             -- "PM2.5 Hà Nội cao nhất vào tháng 12–1"
    metrics    JSONB,                     -- số liệu hỗ trợ
    source_notebook TEXT
);

-- Nhãn anomaly bơm vào (phục vụ đánh giá)
CREATE TABLE injected_anomalies (
    id SERIAL PRIMARY KEY, station_id TEXT, metric TEXT,
    anomaly_type TEXT, start_time TIMESTAMPTZ, end_time TIMESTAMPTZ, magnitude REAL
);
```

---

## 8. Phát hiện bất thường (Anomaly Detection)

### 8.1. Ba tầng bất thường

| Tầng | Câu hỏi | Xử lý ở |
|---|---|---|
| **1. Lỗi dữ liệu** | Dữ liệu có đáng tin không? | `qc-processor` |
| **2. Bất thường khí tượng** | Có khác thường so với *chính nơi đó, mùa đó, giờ đó* không? | `anomaly-processor` |
| **3. Nguy hiểm (hazard)** | Có gây tác động, cần cảnh báo không? | `alert-manager` |

> Ví dụ: 35°C ở Hà Nội tháng 6 → **không** bất thường (tầng 2) nhưng **có** thể là nắng nóng (tầng 3). 30°C ở Hà Nội tháng 1 → **rất** bất thường (tầng 2) nhưng **không** nguy hiểm (tầng 3).

### 8.2. Các detector

| # | Phương pháp | Loại | Ý tưởng | Ưu / nhược |
|---|---|---|---|---|
| D1 | Ngưỡng cố định | Rule | So với ngưỡng tuyệt đối | Đơn giản, dễ giải thích / không theo mùa |
| D2 | Climatology z-score | Thống kê | `z = (x − mean[m,h]) / std[m,h]`, \|z\| > 3 | Theo mùa & giờ, giải thích tốt / giả định phân phối chuẩn |
| D3 | Percentile | Thống kê | x > p99 hoặc < p01 của climatology | Không giả định phân phối |
| D4 | EWMA / CUSUM | Thống kê online | Phát hiện drift, level shift | Bắt thay đổi từ từ / cần tinh chỉnh |
| D5 | STL residual | Thống kê | Tách xu hướng + mùa, xét phần dư | Mạnh với chu kỳ ngày / cần cửa sổ dài |
| D6 | Half-Space Trees (`river`) | ML online | Mô hình học liên tục trên stream | Đa biến, thích nghi / khó giải thích |
| D7 | Isolation Forest | ML batch | Huấn luyện định kỳ trên đặc trưng đa biến | Đa biến / không realtime thuần |
| D8 | Persistent anomaly | Rule trên D2 | z > 2 liên tục ≥ N giờ/ngày | Bắt đợt nóng/lạnh kéo dài |

**Đặc trưng cho mô hình ML:** giá trị hiện tại, z-score so với climatology, chênh lệch so với 1h/3h/24h trước, độ lệch so với trung vị trạm lân cận, sin/cos của giờ và ngày trong năm.

**Ensemble:** bất thường khi ≥ 2 detector đồng ý, hoặc 1 detector có score vượt ngưỡng cao. Trọng số được chọn qua thực nghiệm (mục 14).

### 8.3. Phân loại bất thường

- `spike`: lệch mạnh trong 1–2 bản ghi rồi trở lại.
- `level_shift`: thay đổi mức đột ngột và duy trì.
- `drift`: trôi dần.
- `persistent`: lệch vừa phải nhưng kéo dài (đợt nóng/lạnh, ô nhiễm kéo dài).

---

## 9. Hệ thống cảnh báo

### 9.1. Ngưỡng hazard (cấu hình được, file `hazard_rules.yaml`)

| Hazard | Điều kiện | Mức độ |
|---|---|---|
| Nắng nóng | Tmax 35–<37°C | low |
| Nắng nóng gay gắt | Tmax 37–<39°C | medium |
| Nắng nóng đặc biệt gay gắt | Tmax ≥ 39°C | high |
| Rét đậm | Tavg ngày ≤ 15°C | medium |
| Rét hại | Tavg ngày ≤ 13°C | high |
| Mưa lớn | Lượng mưa 24h ≥ 50 mm | medium |
| Mưa rất lớn | Lượng mưa 24h ≥ 100 mm | high |
| Gió mạnh | Gió giật ≥ 62 km/h (cấp 8) | medium–high |
| Chất lượng không khí | AQI 151–200 (Xấu) / 201–300 (Rất xấu) / > 300 (Nguy hại) | medium / high / extreme |
| Bất thường mạnh | Persistent anomaly \|z\| > 3 kéo dài ≥ 24h | info–low |

> Ngưỡng nắng nóng và rét tham khảo Quyết định 18/2021/QĐ-TTg về dự báo, cảnh báo thiên tai. Thang AQI tham khảo VN_AQI (Quyết định 1459/QĐ-TCMT). Cần kiểm tra lại văn bản hiện hành khi viết báo cáo.

### 9.2. Vòng đời cảnh báo

```mermaid
stateDiagram-v2
    [*] --> Open: điều kiện thỏa
    Open --> Escalated: mức độ tăng / lan rộng
    Escalated --> Escalated: tiếp tục tăng
    Open --> Resolved: không thỏa trong T_resolve
    Escalated --> Resolved: không thỏa trong T_resolve
    Resolved --> [*]
```

### 9.3. Chống spam

- **Gom nhóm:** cùng `hazard_type` + cùng `region` trong cửa sổ thời gian → một cảnh báo, nhiều trạm.
- **Cooldown:** không gửi lại thông báo cùng mức trong 3 giờ.
- **Hysteresis:** đóng cảnh báo khi giá trị xuống dưới ngưỡng − biên (VD: 34°C với nắng nóng) liên tục ≥ 2 giờ.
- **Chỉ thông báo khi:** mở mới, leo thang, hoặc kết thúc.

### 9.4. Kênh gửi

- WebSocket → dashboard (luôn bật).
- Telegram bot (người dùng đăng ký theo tỉnh/loại hazard).
- Email (tùy chọn).
- Web Push (tùy chọn).

---

## 10. Lớp AI: Insight & Interpretation

### 10.1. Nguyên tắc thiết kế

1. **Số liệu đến từ DB, LLM chỉ diễn giải.** Mọi con số trong câu trả lời phải xuất phát từ kết quả tool.
2. **Tool-calling có kiểm soát** thay vì để LLM tự viết SQL tùy ý (an toàn, dễ kiểm thử, dễ giải thích).
3. **Insight luôn kèm bằng chứng** (`evidence`) để người dùng và hội đồng kiểm chứng.
4. **Prompt có phiên bản** (`prompt_version`) để so sánh và tái lập kết quả.

### 10.2. Bộ tool cho LLM

| Tool | Mô tả |
|---|---|
| `get_current_conditions(station_or_province)` | Số liệu mới nhất |
| `get_timeseries(station, metric, start, end, bucket)` | Chuỗi thời gian (từ continuous aggregate) |
| `compare_to_baseline(station, metric, period)` | Độ lệch so với climatology |
| `get_anomalies(region, metric, start, end)` | Danh sách bất thường |
| `get_active_alerts(region)` | Cảnh báo đang mở |
| `get_alert_detail(alert_id)` | Chi tiết cảnh báo và lịch sử |
| `top_extremes(metric, date, n)` | Nơi cao/thấp nhất |
| `find_similar_events(hazard_type, station)` | Sự kiện tương tự trong lịch sử |
| `get_insight_facts(topic, scope)` | Phát hiện từ EDA |

### 10.3. Insight Card (đầu ra có cấu trúc)

```json
{
  "title": "Nắng nóng đặc biệt gay gắt tại Hà Nội",
  "what": "Nhiệt độ đạt 39,2°C lúc 14:00, cao hơn trung bình cùng giờ tháng 6 khoảng 6,1°C (z = 3,4).",
  "context": "Đây là mức cao thuộc nhóm 1% lớn nhất trong 30 năm cho thời điểm này. Độ ẩm thấp và gió yếu.",
  "why": "Phù hợp với đặc điểm của các đợt nắng nóng do gió Tây khô nóng kết hợp áp thấp nóng phía Tây (dựa trên insight_facts #12).",
  "impact": "Nguy cơ sốc nhiệt cho người làm việc ngoài trời; tăng phụ tải điện.",
  "recommendation": "Hạn chế ra ngoài 11:00–16:00, bổ sung nước.",
  "confidence": "high",
  "evidence": [
    {"tool": "compare_to_baseline", "args": {"station": "VN-HN-001", "metric": "temperature_2m"}, "result_ref": "..."}
  ]
}
```

### 10.4. Các tính năng AI

1. **Insight Card cho mỗi cảnh báo** (tự động).
2. **Bản tin hằng ngày** (6:00) + bản tin đột xuất khi có sự kiện lớn: tóm tắt toàn quốc, nơi bất thường nhất, cảnh báo đang mở, xu hướng 24h tới.
3. **AI Analyst chat** (tiếng Việt): hỏi đáp tự do, câu trả lời kèm biểu đồ/bảng render từ kết quả tool.
4. **Giải thích anomaly theo yêu cầu:** nút "Vì sao bất thường?" trên từng điểm của biểu đồ.

### 10.5. Kiểm soát chất lượng AI

- **Kiểm tra số liệu:** hậu kiểm tự động, mọi con số trong output phải khớp với kết quả tool (sai lệch → sinh lại).
- **Bộ câu hỏi đánh giá:** khoảng 30–50 câu hỏi mẫu có đáp án, chấm độ chính xác và mức độ tool được gọi đúng.
- **Giới hạn chi phí:** cache kết quả, giới hạn số lần gọi LLM/giờ, dùng model nhỏ cho tác vụ đơn giản.

---

## 11. Backend API (FastAPI)

### 11.1. Endpoint chính

| Method | Endpoint | Mô tả |
|---|---|---|
| GET | `/api/stations` | Danh sách trạm/điểm |
| GET | `/api/observations/latest?metric=` | Số liệu mới nhất mọi điểm (cho bản đồ) |
| GET | `/api/stations/{id}/timeseries?metric=&from=&to=&bucket=` | Chuỗi thời gian + baseline |
| GET | `/api/anomalies?region=&metric=&from=&to=` | Danh sách bất thường |
| GET | `/api/alerts?status=&region=` | Danh sách cảnh báo |
| GET | `/api/alerts/{id}` | Chi tiết cảnh báo + lịch sử + insight |
| GET | `/api/insights/bulletin/latest` | Bản tin mới nhất |
| POST | `/api/ai/chat` | Chat với AI Analyst (stream SSE) |
| POST | `/api/replay` | Khởi động replay sự kiện |
| POST | `/api/simulator/scenario` | Chạy kịch bản simulator |
| GET | `/api/system/metrics` | Metrics pipeline |
| WS | `/ws/live` | Kênh realtime: `observation`, `anomaly`, `alert`, `insight`, `system` |

### 11.2. Message WebSocket

```json
{ "type": "alert", "ts": "2026-06-12T07:00:05Z", "data": { "...": "Alert" } }
```

### 11.3. Ghi chú

- Async toàn bộ (`asyncpg`, `aiokafka`).
- Cache Redis cho `/observations/latest` (TTL 30 giây).
- Validation bằng Pydantic, tài liệu tự động qua OpenAPI (`/docs`).
- Auth đơn giản (JWT) cho các endpoint điều khiển (replay/simulator).

---

## 12. Frontend (React)

### 12.1. Stack

React 18 + Vite + TypeScript · Tailwind CSS + shadcn/ui · TanStack Query (dữ liệu REST) · Zustand (state realtime) · MapLibre GL (bản đồ) · ECharts (biểu đồ) · Framer Motion (chuyển động nhẹ).

### 12.2. Các màn hình

| # | Màn hình | Nội dung chính |
|---|---|---|
| 1 | **Tổng quan** | Bản đồ Việt Nam tô màu theo biến chọn (nhiệt độ / mưa / AQI / mức bất thường) · hàng KPI (số cảnh báo mở, nơi nóng nhất, AQI tệ nhất) · feed cảnh báo realtime · bản tin AI |
| 2 | **Chi tiết địa điểm** | Chuỗi thời gian với **dải baseline** (mean ± std, p05–p95) · đánh dấu anomaly · thẻ số liệu hiện tại · nút "Vì sao bất thường?" |
| 3 | **Anomaly Explorer** | Bộ lọc vùng/biến/detector/loại · heatmap trạm × thời gian · bảng chi tiết |
| 4 | **Cảnh báo** | Danh sách theo trạng thái · timeline vòng đời · Insight Card · bản đồ vùng ảnh hưởng |
| 5 | **AI Analyst** | Chat tiếng Việt · câu hỏi gợi ý · câu trả lời kèm biểu đồ/bảng · hiển thị tool đã gọi (minh bạch) |
| 6 | **Replay & Simulator** | Chọn sự kiện (bão Yagi, đợt nóng 2023…) · tốc độ phát · chọn kịch bản anomaly · điều khiển play/pause |
| 7 | **System Health** | Throughput theo topic · consumer lag · latency p50/p95 · tỉ lệ QC loại · trạng thái service |

### 12.3. Nguyên tắc thiết kế giao diện

- **Thang màu nhất quán** cho từng đại lượng: nhiệt độ (tuần tự lạnh→nóng), mưa (tuần tự xanh), AQI (theo màu chuẩn VN_AQI), bất thường (phân kỳ quanh 0).
- **Dark mode và light mode**; bản đồ dark làm mặc định cho cảm giác "trung tâm điều hành".
- **Realtime mượt:** animate giá trị thay đổi, toast cho cảnh báo mới, nhấp nháy nhẹ marker trên bản đồ.
- **Trạng thái đầy đủ:** skeleton loading, empty state, error state, chỉ báo kết nối WebSocket.
- **Responsive** tối thiểu cho tablet.
- **Tiếng Việt** là ngôn ngữ chính, định dạng số và ngày giờ theo `vi-VN`, múi giờ Asia/Ho_Chi_Minh.

---

## 13. Giám sát hệ thống (Observability)

| Metric | Ý nghĩa |
|---|---|
| `messages_in_total{topic}` | Throughput theo topic |
| `consumer_lag{group,topic}` | Độ trễ tiêu thụ |
| `e2e_latency_seconds` | `alert_emit_time − event_time` (histogram) |
| `qc_rejected_total{reason}` | Bản ghi bị loại theo lý do |
| `anomalies_total{detector}` | Số bất thường theo detector |
| `alerts_open` | Số cảnh báo đang mở |
| `llm_calls_total`, `llm_latency_seconds`, `llm_tokens_total` | Chi phí và hiệu năng AI |
| `ingest_errors_total{source}` | Lỗi nguồn dữ liệu |

Xuất qua `prometheus_client` ở mỗi service. Hiển thị bằng Grafana và/hoặc trang **System Health** tự xây trong React.

Logging có cấu trúc (JSON) với `trace_id` truyền qua header Kafka để theo dõi một bản ghi xuyên suốt pipeline.

---

## 14. Đánh giá thực nghiệm

### 14.1. Anomaly Detection

**Dữ liệu:** dữ liệu lịch sử thực + anomaly được bơm có nhãn qua simulator.

| Loại anomaly bơm | Cách tạo |
|---|---|
| Spike | Cộng ±(4–8)·std tại 1 thời điểm |
| Level shift | Cộng hằng số từ thời điểm t |
| Drift | Cộng tuyến tính tăng dần |
| Stuck | Giữ nguyên một giá trị N giờ |
| Persistent (đợt nóng) | Cộng 2–3·std liên tục 2–5 ngày |

**Chỉ số:** precision, recall, F1 (theo điểm và theo sự kiện) · độ trễ phát hiện · tỉ lệ báo động giả/trạm/ngày · thông lượng xử lý (bản ghi/giây).

**Bảng kết quả dự kiến:**

| Detector | Precision | Recall | F1 | Trễ phát hiện | FP/ngày |
|---|---|---|---|---|---|
| D1 Ngưỡng cố định | | | | | |
| D2 Climatology z-score | | | | | |
| D4 EWMA/CUSUM | | | | | |
| D6 Half-Space Trees | | | | | |
| D7 Isolation Forest | | | | | |
| Ensemble | | | | | |

**Kiểm chứng thực tế:** chạy replay các sự kiện thật (bão Yagi 9/2024, đợt nắng nóng miền Bắc, đợt ô nhiễm Hà Nội mùa đông) và kiểm tra hệ thống có phát hiện và cảnh báo đúng thời điểm không.

### 14.2. Hiệu năng pipeline

- Load test bằng simulator: 100 → 1.000 → 5.000 bản ghi/giây.
- Đo latency end-to-end p50/p95/p99, consumer lag, CPU/RAM.

### 14.3. Lớp AI

- Bộ 30–50 câu hỏi mẫu, chấm: đúng số liệu (%), gọi đúng tool (%), chất lượng diễn giải (thang 1–5, chấm thủ công hoặc nhờ người dùng thử).
- Tỉ lệ insight bị hậu kiểm phát hiện sai số liệu.

---

## 15. Triển khai và cấu trúc repo

### 15.1. Cấu trúc repo (monorepo)

```
RWAV/
├── docker-compose.yml
├── .env.example
├── Makefile                      # make up, make seed, make replay EVENT=yagi
├── README.md
├── docs/
│   ├── architecture.md
│   └── report/                   # báo cáo đồ án
├── config/
│   ├── stations.csv
│   ├── hazard_rules.yaml
│   └── detectors.yaml
├── db/
│   ├── migrations/               # Alembic hoặc SQL thuần
│   └── seed/
├── libs/
│   └── common/                   # schema Pydantic, kafka client, logging, metrics
├── services/
│   ├── ingestor/
│   ├── simulator/
│   ├── replayer/
│   ├── qc_processor/
│   ├── anomaly_processor/
│   ├── alert_manager/
│   ├── db_sink/
│   ├── insight_worker/
│   └── api/                      # FastAPI
├── web/                          # React app
├── notebooks/
│   ├── 01_eda_temperature.ipynb
│   ├── 02_eda_precipitation.ipynb
│   ├── 03_eda_air_quality.ipynb
│   ├── 04_climatology.ipynb
│   └── 05_anomaly_evaluation.ipynb
├── scripts/
│   ├── backfill_history.py
│   ├── build_climatology.py
│   └── load_test.py
└── tests/
    ├── unit/
    ├── integration/              # testcontainers: Kafka + TimescaleDB
    └── e2e/
```

### 15.2. Docker Compose (các service)

`kafka` (KRaft) · `kafka-ui` · `timescaledb` · `redis` · `ingestor` · `simulator` · `replayer` · `qc-processor` · `anomaly-processor` · `alert-manager` · `db-sink` · `insight-worker` · `api` · `web` · `prometheus` · `grafana`.

Chạy toàn bộ: `make up` → seed climatology: `make seed` → mở `http://localhost:5173`.

### 15.3. Chất lượng mã

- `ruff` + `mypy` (Python), `eslint` + `prettier` (TS).
- Unit test cho QC rules, detector, alert state machine (những phần logic quan trọng nhất).
- Integration test với testcontainers.
- CI bằng GitHub Actions: lint, test, build image.

---

## 16. Lộ trình thực hiện

Tổng thời gian dự kiến: **14 tuần**. Mỗi giai đoạn kết thúc bằng một **mốc có thể demo được**.

### Giai đoạn 1: Nền tảng dữ liệu (Tuần 1–3)

| Tuần | Công việc | Sản phẩm |
|---|---|---|
| 1 | Khảo sát nguồn dữ liệu, chốt danh sách điểm (`stations.csv`) · dựng Docker Compose (Kafka, TimescaleDB, Redis, Kafka UI) · thư viện `libs/common` (schema, Kafka client) | Hạ tầng chạy được bằng `make up` |
| 2 | Script backfill dữ liệu lịch sử ERA5 (1995–2024) · tạo schema DB, hypertable, continuous aggregates · tính `climatology` | Bảng climatology hoàn chỉnh |
| 3 | Notebook EDA (nhiệt độ, mưa, AQI): mùa vụ, xu hướng, tương quan, phân bố cực trị · trích xuất `insight_facts` | 3 notebook EDA + bảng `insight_facts` |

**Mốc 1:** dữ liệu lịch sử và climatology sẵn sàng, có kết quả EDA để đưa vào báo cáo.

### Giai đoạn 2: Pipeline streaming (Tuần 4–6)

| Tuần | Công việc | Sản phẩm |
|---|---|---|
| 4 | `ingestor` (Open-Meteo, AQICN) · `db-sink` · `simulator` cơ bản | Dữ liệu live chảy vào DB |
| 5 | `qc-processor` với đủ 6 loại kiểm tra · DLQ · unit test QC | Dữ liệu clean + DLQ |
| 6 | FastAPI: endpoint stations, latest, timeseries · WebSocket `/ws/live` · khung React + bản đồ MapLibre hiển thị số liệu live | Bản đồ realtime đầu tiên |

**Mốc 2:** pipeline end-to-end ingest → QC → DB → bản đồ realtime.

### Giai đoạn 3: Anomaly & cảnh báo (Tuần 7–9)

| Tuần | Công việc | Sản phẩm |
|---|---|---|
| 7 | `anomaly-processor`: D1, D2, D3, D8 · topic `anomalies` · biểu đồ chuỗi thời gian có dải baseline | Phát hiện bất thường thống kê |
| 8 | `alert-manager`: hazard rules, state machine, dedupe/cooldown/hysteresis · Telegram bot · màn hình Cảnh báo | Cảnh báo realtime |
| 9 | Detector ML: D4, D6 (online), D7 (batch) · ensemble · simulator bơm anomaly có nhãn · notebook đánh giá | Bảng so sánh detector |

**Mốc 3:** hệ thống phát hiện và cảnh báo hoàn chỉnh, có kết quả đánh giá định lượng.

### Giai đoạn 4: Lớp AI (Tuần 10–11)

| Tuần | Công việc | Sản phẩm |
|---|---|---|
| 10 | Bộ tool cho LLM · `insight-worker` sinh Insight Card cho alert · hậu kiểm số liệu · lưu `insights` | Insight Card tự động |
| 11 | Bản tin hằng ngày · AI Analyst chat (SSE streaming) · nút "Vì sao bất thường?" · bộ câu hỏi đánh giá AI | AI Analyst hoàn chỉnh |

**Mốc 4:** AI diễn giải cảnh báo và trả lời câu hỏi dựa trên dữ liệu live.

### Giai đoạn 5: Hoàn thiện (Tuần 12–14)

| Tuần | Công việc | Sản phẩm |
|---|---|---|
| 12 | `replayer` + màn hình Replay (bão Yagi, đợt nóng) · màn hình Anomaly Explorer · System Health + Prometheus/Grafana | Đủ 7 màn hình |
| 13 | Load test, tối ưu truy vấn · đánh bóng UI (dark mode, animation, empty/error state) · integration/e2e test · sửa lỗi | Bản ổn định |
| 14 | Viết báo cáo, slide · quay video demo dự phòng · tập dượt kịch bản demo | Báo cáo + demo |

**Mốc 5:** sản phẩm hoàn chỉnh, báo cáo, video demo.

### Tóm tắt dạng Gantt

```mermaid
gantt
    title Lộ trình RWAV (14 tuần)
    dateFormat  YYYY-MM-DD
    axisFormat  T%W
    section Nền tảng
    Hạ tầng & nguồn dữ liệu        :a1, 2026-11-16, 7d
    Backfill & climatology          :a2, after a1, 7d
    EDA & insight_facts             :a3, after a2, 7d
    section Streaming
    Ingestor, sink, simulator       :b1, after a3, 7d
    QC processor                    :b2, after b1, 7d
    API, WebSocket, bản đồ          :b3, after b2, 7d
    section Anomaly & Alert
    Detector thống kê               :c1, after b3, 7d
    Alert manager & Telegram        :c2, after c1, 7d
    Detector ML & đánh giá          :c3, after c2, 7d
    section AI
    Tool & Insight Card             :d1, after c3, 7d
    Bản tin & AI chat               :d2, after d1, 7d
    section Hoàn thiện
    Replay, Explorer, Health        :e1, after d2, 7d
    Test, tối ưu, UI polish         :e2, after e1, 7d
    Báo cáo & demo                  :e3, after e2, 7d
```

> Ngày bắt đầu trong biểu đồ chỉ mang tính minh họa, hãy chỉnh theo lịch thực tế của bạn.

### Ưu tiên khi thiếu thời gian (MoSCoW)

| Mức | Hạng mục |
|---|---|
| **Must** | Ingest → QC → DB · climatology · D1/D2/D8 · alert manager · bản đồ + chi tiết địa điểm + cảnh báo · Insight Card |
| **Should** | Simulator có nhãn + đánh giá · D6 · AI chat · replay · System Health |
| **Could** | D5, D7 · bản tin hằng ngày · Telegram · Grafana · dự báo AQI ngắn hạn |
| **Won't (đồ án này)** | Mở rộng toàn cầu · app di động · triển khai cloud production |

---

## 17. Kịch bản demo

Thời lượng khoảng 10–12 phút:

1. **(1 phút) Tổng quan:** mở dashboard, bản đồ Việt Nam đang cập nhật live, giới thiệu KPI và bản tin AI sáng nay.
2. **(2 phút) Pipeline:** mở System Health để thấy throughput, latency, lag. Mở Kafka UI để thấy message chảy qua các topic.
3. **(3 phút) Replay bão Yagi:** chọn sự kiện, tốc độ ×360. Quan sát gió giật và mưa tăng dần ở Quảng Ninh, Hải Phòng; anomaly xuất hiện; cảnh báo mở rồi leo thang; Insight Card hiện ra; tin nhắn Telegram đến điện thoại.
4. **(2 phút) Chi tiết địa điểm:** biểu đồ có dải baseline, nhấn "Vì sao bất thường?".
5. **(2 phút) AI Analyst:** hỏi *"Trong đợt bão vừa rồi, tỉnh nào có lượng mưa lớn nhất và cao hơn bình thường bao nhiêu?"*. AI gọi tool, trả lời kèm biểu đồ.
6. **(1 phút) Đánh giá:** trình bày bảng so sánh detector.
7. **(1 phút) Kết luận và hướng phát triển.**

> Luôn chuẩn bị **video quay sẵn** phòng khi mạng hoặc API gặp sự cố trong buổi bảo vệ.

---

## 18. Rủi ro và phương án dự phòng

| Rủi ro | Ảnh hưởng | Phương án |
|---|---|---|
| API bị rate-limit hoặc ngừng | Mất dữ liệu live | Gom batch tọa độ, cache, fallback sang simulator/replay |
| Dữ liệu live "nhàm" (ít bất thường) | Demo kém hấp dẫn | Replay sự kiện lịch sử + simulator bơm anomaly |
| Chi phí hoặc độ trễ của LLM | Vượt ngân sách, UI chậm | Cache, giới hạn tần suất, model nhỏ, sinh insight bất đồng bộ |
| LLM nói sai số liệu | Mất uy tín | Tool-calling + hậu kiểm số liệu + hiển thị bằng chứng |
| Kafka/Docker nặng trên máy cá nhân | Khó phát triển | Giới hạn RAM cho container, profile `dev` chạy ít service |
| Quá nhiều tính năng | Trễ tiến độ | Bám MoSCoW, hoàn thành Must trước tuần 10 |
| Ngưỡng hazard chưa chuẩn | Cảnh báo sai | Cấu hình hóa (`hazard_rules.yaml`), trích dẫn văn bản pháp quy |

---

## 19. Gợi ý cấu trúc báo cáo

1. **Mở đầu:** bối cảnh (thiên tai, ô nhiễm không khí tại Việt Nam), mục tiêu, phạm vi, đóng góp.
2. **Cơ sở lý thuyết:** hệ thống streaming (Kafka, event-driven), cơ sở dữ liệu chuỗi thời gian, climatology và anomaly khí hậu, các phương pháp phát hiện bất thường, LLM và tool calling.
3. **Phân tích dữ liệu (EDA):** đặc điểm khí hậu theo vùng, mùa vụ, cực trị, AQI.
4. **Phân tích và thiết kế hệ thống:** yêu cầu, kiến trúc, thiết kế Kafka, DB, API, UI, AI.
5. **Triển khai:** chi tiết từng service, các quyết định kỹ thuật.
6. **Thực nghiệm và đánh giá:** anomaly detection, hiệu năng pipeline, chất lượng AI, case study bão Yagi.
7. **Kết luận và hướng phát triển:** mở rộng toàn cầu, dự báo ngắn hạn bằng deep learning, tích hợp dữ liệu vệ tinh (Himawari), app di động.

---

*Tài liệu này là bản kế hoạch định hướng; các ngưỡng, số lượng điểm và lịch trình nên được điều chỉnh theo yêu cầu của giảng viên hướng dẫn và tình hình thực tế.*
