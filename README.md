# RWAV — Giám sát thời tiết & chất lượng không khí Việt Nam theo thời gian thực

**RWAV** (Real-time Weather & Air quality for Vietnam) là hệ thống thu thập, kiểm tra, phân tích và cảnh báo thời tiết – chất lượng không khí cho **66 điểm đo trên 34 tỉnh/thành** (địa giới hành chính từ 1/7/2025). Dữ liệu chảy liên tục qua một pipeline xử lý luồng (Kafka), được so với **khí hậu nền 30 năm** để phát hiện bất thường, sinh **cảnh báo theo ngưỡng chính thức**, và được **AI (Gemini)** diễn giải bằng tiếng Việt — mọi con số AI viết ra đều được đối chiếu lại với cơ sở dữ liệu.

![Tổng quan](docs/screenshots/01-dashboard.png)

## Mục lục

- [Điểm nổi bật](#điểm-nổi-bật)
- [Kiến trúc và luồng dữ liệu](#kiến-trúc-và-luồng-dữ-liệu)
- [Giao diện và tính năng](#giao-diện-và-tính-năng)
- [Dữ liệu](#dữ-liệu)
- [Phát hiện bất thường và kết quả đánh giá](#phát-hiện-bất-thường-và-kết-quả-đánh-giá)
- [Công nghệ](#công-nghệ)
- [Cài đặt và khởi động](#cài-đặt-và-khởi-động)
- [Sử dụng hằng ngày](#sử-dụng-hằng-ngày)
- [Cấu hình](#cấu-hình)
- [Kiểm thử và đánh giá](#kiểm-thử-và-đánh-giá)
- [API](#api)
- [Cấu trúc thư mục](#cấu-trúc-thư-mục)
- [Hạn chế](#hạn-chế)
- [Nguồn dữ liệu và ghi công](#nguồn-dữ-liệu-và-ghi-công)

## Điểm nổi bật

- **Thời gian thực, liền mạch:** số liệu Open-Meteo (thời tiết) và CAMS (bụi mịn) cập nhật mỗi giờ, đẩy thẳng lên web qua WebSocket. Khi máy tắt, hệ thống tự **lấp lại các giờ bị thiếu** (tối đa 92 ngày) ngay khi khởi động.
- **Kiểm soát chất lượng 3 tầng:** QC (ngưỡng vật lý, đột biến, kẹt số, so trạm lân cận) → phát hiện bất thường → cảnh báo. Bản ghi hỏng đi vào hàng đợi lỗi (DLQ) kèm lý do.
- **VN_AQI theo giờ** tính đúng phương pháp NowCast của QĐ 1459/QĐ-TCMT.
- **8 bộ phát hiện bất thường** (ngưỡng, z-score, percentile, EWMA/CUSUM, Half-Space Trees, Isolation Forest, kéo dài) kết hợp thành **ensemble**: bắt được **78 %** bất thường, **80 %** lần báo là đúng, mỗi điểm bị báo nhầm khoảng **1 lần / 13 ngày**.
- **Cảnh báo có vòng đời** (Mở → Leo thang → Kết thúc) theo ngưỡng của QĐ 18/2021/QĐ-TTg, QCVN, Beaufort, VN_AQI; gom theo 8 vùng khí hậu, chống spam bằng hysteresis và cooldown.
- **AI có kiểm chứng:** Insight Card cho từng cảnh báo, bản tin sáng, chat hỏi đáp (AI Analyst) — AI chỉ lấy số liệu qua 10 công cụ truy vấn có kiểm soát, và mọi con số được hậu kiểm.
- **Phát lại thiên tai lịch sử** (bão Yagi 2024, nắng nóng 2023, rét hại 2016, bụi mịn 2024) qua toàn bộ pipeline thật.
- **Giám sát hệ thống:** thông lượng Kafka, consumer lag, độ trễ end-to-end, tỉ lệ DLQ; có sẵn Prometheus + Grafana.

## Kiến trúc và luồng dữ liệu

```mermaid
flowchart LR
    OM["Open-Meteo<br/>thời tiết + CAMS"] --> ING[ingestor]
    HIS[("ERA5 + CAMS<br/>lịch sử")] --> REP[replayer]
    ING -->|"raw.weather / raw.aqi"| K{{Kafka}}
    REP -->|"raw.* (nguồn replay)"| K
    K --> QC[qc-processor<br/>QC + VN_AQI]
    QC -->|"dlq"| K
    QC -->|"clean.observations"| K
    K --> AN[anomaly-processor<br/>D1–D8 + ensemble]
    AN -->|"anomalies"| K
    K --> AL[alert-manager<br/>luật hazard + vòng đời]
    AL -->|"alerts"| K
    K --> IW[insight-worker<br/>Gemini]
    K --> DB[db-sink]
    DB --> TS[("TimescaleDB")]
    IW --> TS
    K --> API[api<br/>FastAPI]
    TS --> API
    API -->|"Redis pub/sub"| WS((WebSocket))
    API -->|"REST"| WEB[Web React]
    WS --> WEB
    ING -.->|"lấp giờ thiếu"| TS
```

**Một bản ghi đi qua hệ thống như sau:**

1. **ingestor** gọi Open-Meteo mỗi giờ cho 66 điểm (gom 33 tọa độ/request, có ngân sách gọi API riêng), chuẩn hoá thành `Observation` và đẩy vào `raw.weather` / `raw.aqi`.
2. **qc-processor** kiểm tra schema, thời điểm, miền vật lý, đột biến, kẹt số, so với các trạm trong bán kính 150 km. Bản ghi hợp lệ được gắn cờ `ok`/`suspect`, tính **VN_AQI NowCast** rồi gửi sang `clean.observations`; bản ghi hỏng vào `dlq`.
3. **anomaly-processor** so mỗi giá trị với khí hậu nền **đúng điểm – đúng tháng – đúng giờ**, chạy 8 detector và bỏ phiếu có trọng số. Sự kiện bất thường (đột biến, dịch mức, trôi, kéo dài) vào topic `anomalies`.
4. **alert-manager** áp 6 nhóm ngưỡng nguy hiểm, gom theo vùng, quản lý vòng đời và gửi `alerts` (tuỳ chọn gửi Telegram).
5. **insight-worker** nhận cảnh báo mới/leo thang, gọi các công cụ truy vấn DB rồi nhờ Gemini viết **Insight Card**; mỗi sáng 6:00 viết **bản tin**. Nếu AI lỗi, hết lượt hoặc sai số, hệ thống tự dựng thẻ theo mẫu từ số liệu.
6. **db-sink** ghi mọi thứ vào **TimescaleDB** (hypertable, nén, continuous aggregate theo giờ/ngày).
7. **api** (FastAPI) phục vụ REST, chuyển dữ liệu mới từ Kafka qua Redis pub/sub tới **WebSocket**; web cập nhật ngay không cần tải lại.

Mọi service giao tiếp qua Kafka nên có thể khởi động lại độc lập; offset chỉ được commit sau khi ghi DB thành công. Hệ thống đã được load test tới **5.000 bản ghi/giây không mất bản ghi nào** (tải thật chỉ khoảng 13 bản ghi/giây).

## Giao diện và tính năng

Giao diện chạy tại **http://localhost:5080**, giao diện tối, tiếng Việt, số và giờ theo chuẩn Việt Nam, tự cập nhật theo thời gian thực.

### 1. Tổng quan

![Tổng quan – AQI](docs/screenshots/02-dashboard-aqi.png)

- Bản đồ **34 tỉnh/thành** (có QĐ. Hoàng Sa, QĐ. Trường Sa), chạy offline, không cần bản đồ nền bên ngoài.
- 8 lớp dữ liệu: nhiệt độ, AQI, mưa, gió giật, độ ẩm, PM2.5, áp suất, gió. Tô màu **theo tỉnh** (trung bình các điểm; AQI lấy điểm xấu nhất) hoặc **theo điểm đo**. Rê chuột xem số liệu, bấm tỉnh để phóng tới, bấm điểm để mở trang Địa điểm.
- 5 thẻ chỉ số: cảnh báo đang mở, nơi nóng/lạnh nhất, AQI cao nhất, mưa 1 giờ qua, gió giật mạnh nhất.
- **Bản tin AI** buổi sáng, **diễn biến toàn quốc 48 giờ** (màu đường chuyển xanh → đỏ theo nhiệt độ, có chế độ kèm min–max), phân bố VN_AQI và **xếp hạng 34 tỉnh**.

### 2. Phân tích hiện trạng

![Phân tích](docs/screenshots/03-analysis.png)

Phân bố theo 8 vùng (mỗi chấm là một điểm đo), bảng tóm tắt theo 3 miền, hoa gió, tương quan nhiệt độ – độ ẩm và xếp hạng mưa.

### 3. Chi tiết địa điểm

<img src="docs/screenshots/04-station.png" alt="Chi tiết địa điểm" width="720">

- **Mức an toàn thời tiết**: đa giác 8 yếu tố, mỗi yếu tố chấm điểm theo cấp của một tiêu chuẩn đã công bố (Heat Index NWS, QĐ 18/2021, thang điểm sương, cường độ mưa AMS, Beaufort, VN_AQI, WHO AQG 2021, UV Index WHO). Nhãn tổng không tốt hơn yếu tố nguy hiểm nhất.
- Giá trị hiện tại 8 biến và câu tóm tắt "cao/thấp hơn trung bình cùng giờ bao nhiêu".
- Biểu đồ nhiệt độ, độ ẩm, áp suất, PM2.5 vẽ cạnh **dải khí hậu nền p05–p95** của đúng tháng và giờ; tooltip cho độ lệch và z-score; đánh dấu ▲/▼ tại các thời điểm bất thường. Chọn 24 giờ đến 30 ngày.

### 4. So sánh địa điểm

![So sánh](docs/screenshots/05-compare.png)

Tối đa 4 điểm trên cùng biểu đồ, kèm vị trí, đa giác mức an toàn, chu kỳ ngày và bảng thống kê. Đường dẫn chia sẻ được (`#/compare?ids=…`).

### 5. Dự báo 7 ngày

![Dự báo](docs/screenshots/06-forecast.png)

7 thẻ ngày (thời tiết, cao/thấp, mưa, xác suất mưa, gió giật, UV, AQI), biểu đồ nhiệt độ – cảm nhận theo giờ, mưa, xác suất mưa và **VN_AQI dự báo** tính từ PM2.5/PM10 của CAMS.

### 6. Bất thường

![Đánh giá detector](docs/screenshots/07-anomaly-eval.png)

- Tab **Sự kiện**: lọc theo thời gian, biến, loại, vùng; bản đồ nhiệt điểm × giờ; bảng chi tiết kèm detector đã kích hoạt; nút **"Vì sao?"** để AI giải thích từng bất thường.
- Tab **Độ chính xác**: kết quả đánh giá các phương pháp, viết bằng ngôn ngữ dễ hiểu cho người không chuyên.

### 7. Cảnh báo

![Cảnh báo](docs/screenshots/08-alerts.png)

Danh sách cảnh báo đang diễn ra / đã kết thúc, chi tiết (vùng, thời gian, đỉnh, điểm bị ảnh hưởng, bản đồ định vị, timeline vòng đời), bảng ngưỡng đang áp dụng và **Insight Card** do AI viết: chuyện gì đang xảy ra, so với mọi năm, vì sao, ảnh hưởng, nên làm gì — kèm độ tin cậy, dấu "Số liệu đã đối chiếu" và bằng chứng. Có toast thông báo khi cảnh báo mở, leo thang hoặc kết thúc.

| Nhóm nguy hiểm | Đầu vào | Mức |
|---|---|---|
| Nắng nóng | nhiệt độ hiện tại | ≥ 35 · ≥ 37 · ≥ 39 °C |
| Rét | nhiệt độ trung bình 24 giờ | ≤ 15 rét đậm · ≤ 13 °C rét hại |
| Mưa lớn | tổng mưa 24 giờ | ≥ 50 · ≥ 100 mm |
| Gió mạnh | gió giật | ≥ 62 km/h (cấp 8) · ≥ 89 km/h (cấp 10) |
| Không khí | VN_AQI giờ | ≥ 151 · ≥ 201 · ≥ 301 |
| Bất thường kéo dài | sự kiện kéo dài ≥ 24 giờ | \|z\| ≥ 2 · ≥ 3 |

### 8. AI Analyst

![AI Analyst](docs/screenshots/09-ai-analyst.png)

Hỏi đáp tiếng Việt trên dữ liệu đang chạy. Câu trả lời hiện dần từng đoạn (SSE); phía trên là các công cụ AI đã gọi (bấm để xem số liệu gốc), phía dưới là **"N con số đã đối chiếu"**. AI không tự viết SQL mà chỉ dùng 10 công cụ có kiểm soát: số liệu hiện tại, chuỗi thời gian, so với khí hậu nền, bất thường, cảnh báo, nơi cao/thấp nhất, sự kiện tương tự, phát hiện từ EDA, dự báo…

### 9. Replay — phát lại thiên tai lịch sử

![Replay](docs/screenshots/10-replay.png)

Chọn một sự kiện (bão Yagi 6–9/9/2024, nắng nóng kỷ lục Bắc Trung Bộ 5/2023, rét hại miền Bắc 1/2016, bụi mịn Hà Nội 12/2024), chọn tốc độ ×60 đến ×3.600 rồi **Phát**. Dữ liệu ERA5/CAMS của sự kiện đi qua **đúng pipeline thật** (QC → bất thường → cảnh báo → AI) và giữ nguyên ngày giờ gốc nên được so với khí hậu nền của đúng mùa. Dữ liệu phát lại chỉ hiển thị trong trang này; các trang khác luôn là dữ liệu thời gian thực.

### 10. Sức khoẻ hệ thống

![Hệ thống](docs/screenshots/11-system.png)

Trạng thái API/DB/Redis, thông lượng vào, độ trễ ingest → API (p50/p95), tổng consumer lag, tỉ lệ DLQ, số client WebSocket, sơ đồ pipeline (xanh: đang chạy), thông lượng theo topic 30 phút gần nhất và bảng consumer group.

## Dữ liệu

| Bộ dữ liệu | Dùng cho | Biến | Giai đoạn | Độ phân giải |
|---|---|---|---|---|
| **Open-Meteo Forecast** (ghép nhiều mô hình) | dữ liệu realtime | nhiệt độ, độ ẩm, mưa, gió, gió giật, hướng gió, áp suất | hiện tại, cập nhật mỗi giờ | tuỳ mô hình |
| **Open-Meteo Air Quality – CAMS** | dữ liệu realtime, dự báo AQI | PM2.5, PM10 → VN_AQI | hiện tại + 5 ngày tới | ~ 45 km |
| **ERA5** (Copernicus/ECMWF) | khí hậu nền, đánh giá detector, replay | 7 biến thời tiết | 1995–2024 (30 năm) | ~ 25 km |
| **CAMS Global** (lịch sử) | khí hậu nền bụi mịn, replay | PM2.5, PM10 | 08/2022 – 12/2025 | ~ 45 km |

- **66 điểm đo:** 34 trung tâm tỉnh/thành và 32 điểm lưới ở các vùng hay có thiên tai (núi cao, ven biển, đảo). Danh sách trong `config/stations.csv`.
- **Khí hậu nền** tính cho từng (điểm, biến, tháng, giờ Việt Nam): mean, std, p01, p05, p50, p95, p99 — tổng cộng **~17,4 triệu giờ ERA5 và ~2 triệu giờ CAMS**.
- **Lưu trữ:** TimescaleDB với hypertable `observations`, `anomaly_events`; continuous aggregate `obs_hourly`, `obs_daily`; các bảng `alerts`, `alert_history`, `insights`, `climatology`, `detector_evaluations`.

## Phát hiện bất thường và kết quả đánh giá

| Detector | Cách làm |
|---|---|
| D1 Ngưỡng cố định | nhiệt độ ≥ 39 °C hoặc ≤ 4 °C, gió giật ≥ 62 km/h, PM2.5 ≥ 150 µg/m³ |
| D2 z-score | độ lệch so với mean/std của đúng điểm – tháng – giờ, \|z\| > 3 |
| D3 Percentile | vượt p99 hoặc dưới p01 của khí hậu nền |
| D4 EWMA/CUSUM | theo dõi xu hướng, bắt dịch mức và trôi dần |
| D6 Half-Space Trees | học máy trực tuyến, tự cập nhật theo luồng |
| D7 Isolation Forest | học máy huấn luyện trước trên 1 năm số liệu thật |
| D8 Kéo dài | lệch cùng chiều \|z\| > 2 liên tục ≥ 6 giờ |
| **Ensemble** | bỏ phiếu có trọng số, ngưỡng chọn tự động trên năm validation |

**Đánh giá offline** (`scripts/evaluate_detectors.py`): chạy trên số liệu ERA5/CAMS **thật** năm 2024 của cả 66 điểm, cài thêm **4.844 bất thường có nhãn** (đột biến, dịch mức, trôi, kẹt số, kéo dài); ngưỡng chọn trên năm 2023, khí hậu nền chỉ dùng các năm trước năm kiểm tra.

| Phương pháp (test 2024) | Precision | Recall | F1 | Báo nhầm / điểm / ngày |
|---|---|---|---|---|
| D1 Ngưỡng cố định | 0,78 | 0,14 | 0,24 | 0,01 |
| D2 z-score | 0,58 | 0,74 | 0,65 | 0,16 |
| D3 Percentile | 0,33 | 0,81 | 0,47 | 0,50 |
| D4 EWMA/CUSUM | 0,64 | 0,57 | 0,60 | 0,08 |
| D6 Half-Space Trees | 0,79 | 0,74 | 0,77 | 0,06 |
| D7 Isolation Forest | 0,78 | 0,76 | 0,77 | 0,07 |
| D8 Kéo dài | 0,42 | 0,61 | 0,50 | 0,24 |
| Luật cố định (bản đầu) | 0,65 | 0,66 | 0,66 | 0,11 |
| **Ensemble (đang dùng)** | **0,80** | **0,78** | **0,79** | **0,07** |

*Chỉ số tính theo sự kiện.* Ensemble bắt gần như 100 % đột biến, dịch mức và trôi, 85 % bất thường kéo dài. Lỗi "kẹt số" (cảm biến đứng yên) chỉ bắt được ~13 % vì giá trị vẫn nằm trong khoảng bình thường — lỗi này do tầng QC xử lý.

## Công nghệ

| Lớp | Công nghệ |
|---|---|
| Xử lý luồng | Apache Kafka 3.8 (KRaft), aiokafka |
| Cơ sở dữ liệu | TimescaleDB 2.17 (PostgreSQL 16), Redis 7.4 |
| Backend | Python 3.11, FastAPI, asyncpg, Pydantic, httpx, numpy, pandas, pyarrow, scikit-learn |
| AI | Google Gemini (Flash-Lite), function calling, SSE streaming |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS v4, MapLibre GL, ECharts, TanStack Query, Zustand |
| Vận hành | Docker Compose, nginx, Prometheus, Grafana |
| Kiểm thử | pytest, vitest, load test tự viết |

## Cài đặt và khởi động

### Yêu cầu

- **Docker Desktop** (Windows bật WSL 2), cấp cho Docker ít nhất **4 GB RAM** (khuyến nghị 6 GB).
- **Python 3.11+** — để tải dữ liệu lịch sử, dựng khí hậu nền và chạy đánh giá.
- **Node.js 22 LTS** — chỉ cần khi muốn sửa giao diện (`npm run dev`).
- (Tuỳ chọn) **Gemini API key** miễn phí tại https://aistudio.google.com/apikey — không có key thì AI dùng thẻ theo mẫu.

### Lần đầu tiên

```powershell
git clone <địa-chỉ-repo> RWAV
cd RWAV
Copy-Item .env.example .env          # sửa cổng nếu bị trùng, điền GEMINI_API_KEY nếu có

# 1. Khởi động toàn bộ hệ thống (lần đầu build image mất vài phút)
docker compose up -d --build
docker compose ps                    # mọi service "Up"; kafka, timescaledb, redis, api "healthy"

# 2. Môi trường Python cho các script
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python scripts/smoke_test.py         # kiểm tra Kafka, DB, Redis

# 3. Dữ liệu lịch sử (ERA5 + CAMS, ~280 MB). Gói miễn phí của Open-Meteo giới hạn lượt gọi mỗi ngày
#    nên cần chạy lại mỗi ngày cho tới khi báo "Còn 0 file" (khoảng 4 ngày); dừng giữa chừng không sao.
python scripts/backfill_history.py

# 4. Khí hậu nền + đánh giá detector + mô hình Isolation Forest (~20 phút với 66 điểm)
python scripts/build_climatology.py
python scripts/evaluate_detectors.py
python scripts/load_insight_facts.py # nạp các phát hiện EDA cho AI (sau khi chạy notebook 01–04)
docker compose restart anomaly-processor
```

Mở **http://localhost:5080**. Web vẫn chạy được ngay sau bước 1; bước 3–4 cần để phát hiện bất thường, đánh giá và Replay hoạt động đầy đủ.

### Địa chỉ

| Dịch vụ | Địa chỉ |
|---|---|
| **Web** | http://localhost:5080 (`WEB_PORT`) |
| API + tài liệu Swagger | http://localhost:8000/docs (`API_PORT`) |
| Kafka UI | http://localhost:8080 |
| TimescaleDB | `localhost:5432` (rwav / rwav, db `rwav`) |
| Prometheus / Grafana | http://localhost:9090 · http://localhost:3000 (bật bằng `docker compose --profile monitoring up -d`) |

## Sử dụng hằng ngày

```powershell
cd RWAV
docker compose up -d                 # sau khi bật Docker Desktop
# đợi 1–2 phút để ingestor lấp các giờ thiếu trong lúc máy tắt, rồi mở http://localhost:5080
docker compose logs --tail 20 ingestor   # dòng "Lấp khoảng trống ... đã ghi ... dòng"
docker compose stop                  # dừng, dữ liệu vẫn giữ
```

| Việc | Lệnh |
|---|---|
| Build lại sau khi sửa code | `docker compose up -d --build` |
| Xem log một service | `docker compose logs -f <service>` |
| Lấp dữ liệu thủ công | `python scripts/fill_gaps.py --hours 168` |
| Sửa giao diện (hot reload) | `cd web; npm install; npm run dev` → http://localhost:5173 |
| Vào psql | `docker compose exec timescaledb psql -U rwav -d rwav` |
| Áp migration cho DB cũ | `python scripts/db_migrate.py` |
| Xoá sạch dữ liệu, khởi tạo lại | `docker compose down -v; docker compose up -d` |

**Cơ chế tự lấp dữ liệu:** mỗi lần ingestor khởi động, nó tính khoảng từ số liệu mới nhất trong DB tới hiện tại (tối thiểu `INGEST_GAPFILL_HOURS` = 72 giờ, tối đa 92 ngày) và lấy lại số liệu theo giờ; sau đó cứ 6 giờ vá các lỗ nhỏ trong 72 giờ gần nhất. Số liệu lấp được ghi thẳng vào DB, không đi qua phát hiện bất thường để tránh bật lại cảnh báo cũ.

## Cấu hình

| Tệp / biến | Nội dung |
|---|---|
| `.env` | cổng, mật khẩu DB, chu kỳ lấy dữ liệu (`INGEST_*`), Gemini (`GEMINI_API_KEY`, `GEMINI_MODEL`, giới hạn lượt), Telegram, giờ bản tin |
| `config/stations.csv` | 66 điểm đo: mã, tên, tỉnh, vùng, tọa độ, độ cao, loại |
| `config/hazard_rules.yaml` | ngưỡng cảnh báo, hysteresis, cooldown (sửa xong `docker compose restart alert-manager api`) |
| `config/detectors.yaml` | ngưỡng detector, trọng số ensemble, chế độ `ensemble` / `rules` |
| `config/replay_events.yaml` | các sự kiện lịch sử cho Replay |

**Telegram (tuỳ chọn):** điền `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` trong `.env` rồi `docker compose up -d alert-manager` để nhận cảnh báo qua Telegram.

## Kiểm thử và đánh giá

```powershell
python -m pytest -q --basetemp .pytest_tmp                     # unit test
$env:RWAV_INTEGRATION = "1"; python -m pytest -q tests/integration --basetemp .pytest_tmp; $env:RWAV_INTEGRATION = ""
cd web; npm test; cd ..                                         # test giao diện (vitest)

python scripts/evaluate_detectors.py     # đánh giá detector  -> data/eval/detector_eval.json
python scripts/evaluate_ai.py            # 43 câu hỏi đánh giá AI Analyst -> data/eval/ai_eval.json
python scripts/load_test.py              # load test 100 -> 1.000 -> 5.000 msg/s + đo API
```

**Hiệu năng** (Docker Desktop trên Windows, 1 broker, mỗi service 1 tiến trình): không mất bản ghi ở mọi mức tải tới 5.000 msg/s; ở 1.000 msg/s độ trễ ingest → clean p50 ≈ 86 ms; API p50 30–46 ms, 160–210 yêu cầu/giây. Tải thật (66 điểm mỗi giờ) thấp hơn khả năng xử lý hàng trăm lần.

## API

Tài liệu đầy đủ tại http://localhost:8000/docs. Các endpoint chính:

| Endpoint | Mô tả |
|---|---|
| `GET /api/stations` | danh sách 66 điểm |
| `GET /api/observations/latest?source=open_meteo` | giá trị mới nhất mỗi điểm |
| `GET /api/stations/{id}/timeseries?metric=&hours=&bucket=hour` | chuỗi thời gian kèm khí hậu nền |
| `GET /api/national/hourly?hours=48` | diễn biến toàn quốc theo giờ |
| `GET /api/stations/{id}/forecast` | dự báo 7 ngày + VN_AQI dự báo |
| `GET /api/anomalies`, `/api/anomalies/summary`, `/api/anomalies/heatmap` | bất thường |
| `GET /api/alerts`, `/api/alerts/{id}`, `/api/alerts/rules` | cảnh báo, chi tiết, ngưỡng |
| `GET /api/insights/bulletin/latest` | bản tin AI mới nhất |
| `POST /api/ai/chat`, `POST /api/ai/explain` | AI Analyst, giải thích bất thường (SSE) |
| `GET /api/replay`, `POST /api/replay/start`, `POST /api/replay/control` | phát lại sự kiện |
| `GET /api/system/pipeline`, `GET /metrics` | sức khoẻ hệ thống, Prometheus |
| `WS /ws/live` | luồng realtime: observation, anomaly, alert, insight |

## Cấu trúc thư mục

```
RWAV/
├── docker-compose.yml           # toàn bộ hệ thống: hạ tầng, các service xử lý, web (+ monitoring)
├── .env.example
├── config/                      # stations.csv, hazard_rules.yaml, detectors.yaml, replay_events.yaml
├── db/migrations/               # schema, hypertable, continuous aggregate, chỉ mục
├── libs/common/rwav_common/     # schema dữ liệu, Kafka, VN_AQI, Open-Meteo, khí hậu nền, cấu hình
├── services/
│   ├── ingestor/                # Open-Meteo -> raw.*, tự lấp giờ thiếu
│   ├── qc_processor/            # kiểm tra chất lượng + VN_AQI -> clean.observations | dlq
│   ├── anomaly_processor/       # D1–D8 + ensemble -> anomalies
│   ├── alert_manager/           # luật nguy hiểm + vòng đời -> alerts, Telegram
│   ├── insight_worker/          # Insight Card, bản tin sáng (Gemini)
│   ├── ai/                      # công cụ truy vấn cho LLM, chat SSE, hậu kiểm số liệu, chấm điểm AI
│   ├── db_sink/                 # Kafka -> TimescaleDB
│   ├── replayer/                # phát lại sự kiện lịch sử
│   ├── api/                     # FastAPI: REST, WebSocket, System Health, /metrics
│   └── simulator/               # dữ liệu giả lập (chỉ dùng cho kiểm thử)
├── web/                         # React + TypeScript (Dockerfile + nginx cho bản chạy thật)
├── notebooks/                   # EDA: nhiệt độ, mưa, chất lượng không khí, khí hậu nền, đánh giá detector
├── monitoring/                  # Prometheus, Grafana dashboard
├── scripts/                     # backfill, khí hậu nền, đánh giá, load test, lấp dữ liệu, migration
├── tests/                       # unit, integration, bộ câu hỏi đánh giá AI
└── docs/screenshots/            # ảnh giao diện
```

Thư mục `data/` (dữ liệu lịch sử, khí hậu nền, mô hình, kết quả đánh giá) không nằm trong repo; tạo lại bằng các script ở bước 3–4 phần cài đặt.

## Hạn chế

- **Không phải trạm đo thật:** dữ liệu realtime là số liệu phân tích từ mô hình dự báo (Open-Meteo) và CAMS, cập nhật theo giờ — "gần thời gian thực". Có thể sai lệch với trạm khí tượng, nhất là vùng núi.
- **Khí hậu nền ERA5 ~25 km** làm mượt địa hình: thường nóng hơn thực tế ở vùng núi cao (Sa Pa, Đà Lạt) và làm mượt mưa cực trị.
- **Bụi mịn chỉ có ~3,5 năm lịch sử** (CAMS từ 08/2022) nên khí hậu nền PM kém chắc hơn thời tiết.
- **Dữ liệu được lấp khi máy tắt** không đi qua phát hiện bất thường, nên trang Bất thường trống trong khoảng thời gian đó.
- **Lỗi "kẹt số"** gần như không detector khí tượng nào bắt được — dựa vào tầng QC.
- **AI** phụ thuộc hạn mức miễn phí của Gemini; khi hết lượt hệ thống tự dùng thẻ theo mẫu.

## Nguồn dữ liệu và ghi công

- Weather data by **[Open-Meteo.com](https://open-meteo.com/)** (CC BY 4.0) — ERA5 reanalysis (Copernicus Climate Change Service / ECMWF); air quality: **CAMS** (Copernicus Atmosphere Monitoring Service).
- Ranh giới 34 tỉnh/thành sau sáp nhập: dữ liệu của Nguyễn Duy Liêm (2025); đường biên quốc gia: Natural Earth.
- Tiêu chuẩn: QĐ 1459/QĐ-TCMT (VN_AQI), QĐ 18/2021/QĐ-TTg (cấp độ rủi ro thiên tai), WHO AQG 2021, NWS Heat Index, thang Beaufort.
