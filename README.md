# RWAV

Giám sát thời tiết và chất lượng không khí thời gian thực tại Việt Nam. Bản kế hoạch đầy đủ nằm ở `RWAV.md`.

## Tiến độ

| Giai đoạn | Trạng thái |
|---|---|
| **Tuần 1:** hạ tầng Docker, schema DB, danh sách điểm, `libs/common` | ✅ xong |
| **Tuần 2:** backfill ERA5 1995–2024 + CAMS, tính climatology | 🔄 code xong, đang tải dữ liệu (~4 ngày) |
| **Tuần 3:** EDA (4 notebook, ~45 biểu đồ) + `insight_facts` | ✅ code xong, chạy lại khi dữ liệu đủ |
| **Tuần 4:** `ingestor` realtime, `db-sink`, `simulator` | ✅ code xong |
| **Tuần 5:** `qc-processor` (6 kiểm tra), DLQ, VN_AQI giờ (NowCast) | ✅ code xong |
| **Tuần 6:** FastAPI (REST + WebSocket) + React: bản đồ realtime, panel trạm có dải khí hậu nền | ✅ code xong |
| **Tuần 6b:** giao diện nhiều trang — Dashboard bản đồ 34 tỉnh + biểu đồ, Địa điểm, So sánh, Dự báo 7 ngày, Hệ thống (các trang tuần sau đã có khung) | ✅ code xong |
| **Tuần 7:** `anomaly-processor` (D1 ngưỡng, D2 z-score, D3 percentile, D8 kéo dài) · topic `anomalies` · `anomaly_events` · Anomaly Explorer + đánh dấu trên biểu đồ | ✅ code xong |
| **Tuần 8:** `alert-manager` (6 hazard theo `config/hazard_rules.yaml`, vòng đời mở → leo thang → kết thúc, gom theo vùng, hysteresis, cooldown) · topic `alerts` · Telegram · màn hình Cảnh báo, toast | ✅ code xong |
| **Tuần 9:** D4 EWMA/CUSUM, D6 Half-Space Trees (online), D7 Isolation Forest · ensemble có trọng số (`config/detectors.yaml`) · bơm nhãn (offline + simulator) · bảng so sánh detector, notebook 05 | ✅ code xong |
| **Tuần 10:** bộ 9 tool truy vấn DB cho LLM · kết nối Gemini · `insight-worker` sinh Insight Card cho cảnh báo · hậu kiểm số liệu · thẻ dự phòng không cần AI · thẻ trên trang Cảnh báo | ✅ code xong |
| **Tuần 11:** bản tin sáng 6:00 · AI Analyst chat (SSE, từng chữ) · nút "Vì sao bất thường?" · bộ 43 câu hỏi đánh giá AI | ✅ code xong |
| **Tuần 12:** `replayer` phát lại 4 sự kiện lịch sử (bão Yagi, nắng nóng 2023, rét hại 2016, bụi mịn 2024) qua toàn bộ pipeline · đồng hồ theo nguồn · bơm bất thường theo lệnh · System Health (thông lượng, lag, độ trễ) · Prometheus + Grafana | ✅ code xong |
| **Tuần 13:** load test 100 → 5.000 msg/s (`scripts/load_test.py`) · đo API · chỉ mục + cache · `scripts/db_migrate.py` · ErrorBoundary, báo mất kết nối, chuyển trang · test tích hợp trên hệ thống thật | ✅ code xong |
| Tuần 14: báo cáo, slide, video demo, tập dượt | ⏭ tiếp theo |

## Yêu cầu

- Docker Desktop (đã bật WSL 2), cấp ít nhất **4 GB RAM** cho Docker
- Python **3.11+**

## Chạy hạ tầng (PowerShell)

```powershell
cd C:\Users\ASUS\RWAV
Copy-Item .env.example .env        # đổi cổng trong .env nếu 5432/8080 đã bị dùng

docker compose up -d               # kafka, kafka-init, kafka-ui, timescaledb, redis
docker compose ps                  # kafka-init phải ở trạng thái "Exited (0)"
docker compose logs kafka-init     # xem danh sách topic đã tạo
```

| Dịch vụ | Địa chỉ từ máy host |
|---|---|
| Kafka | `localhost:29092` |
| Kafka UI | http://localhost:8080 |
| TimescaleDB | `localhost:5432` (rwav / rwav, db `rwav`) |
| Redis | `localhost:6379` |

> Các service chạy **trong** Docker kết nối Kafka qua `kafka:9092`, còn client chạy **trên máy host** thì dùng `localhost:29092`.

## Môi trường Python và kiểm tra

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

pytest                             # unit test: schema + stations.csv
python scripts/smoke_test.py       # kiểm tra Kafka round-trip, DB, Redis
```

Khi mọi thứ ổn, `smoke_test` in ra:

```
[OK] Kafka có đủ 7 topic
[OK] Kafka round-trip 20 message trong ... ms
[OK] TimescaleDB 2.17.x
[OK] Trạm đã seed: {'grid': 32, 'province_center': 34}
[OK] Hypertable ['anomaly_events', 'observations'] · Continuous aggregate ['obs_daily', 'obs_hourly']
[OK] Ghi/đọc/xóa thử bảng observations
[OK] Redis PONG
```

## Tuần 2: dữ liệu lịch sử và climatology

### 1. Tải dữ liệu lịch sử

```powershell
pip install -r requirements-dev.txt                 # có thêm pandas, pyarrow, httpx
python scripts/backfill_history.py --dry-run        # ước tính khối lượng
python scripts/backfill_history.py                  # tải tới khi hết hạn mức trong ngày
```

| Bộ dữ liệu | Biến | Giai đoạn | Thư mục lưu |
|---|---|---|---|
| ERA5 (`models=era5`, ~25 km) | 7 biến thời tiết | 1995–2024 | `data/history/era5/<trạm>/<năm>.parquet` |
| CAMS Global (~45 km) | `pm2_5`, `pm10` | 08/2022 – 12/2025 | `data/history/cams/<trạm>/<năm>.parquet` |

Gói miễn phí của Open-Meteo tính **trọng số** cho mỗi lượt gọi theo công thức `số điểm × số ngày/14 × số biến/10`, với hạn mức 10.000 lượt/ngày, 5.000 lượt/giờ và 600 lượt/phút. Toàn bộ dữ liệu cần khoảng **37.000 lượt, tức khoảng 4 ngày**. Script được thiết kế để chạy dần qua nhiều ngày:

- Tự giới hạn ở 8.000 lượt/ngày (chừa 1.800 cho ingestor realtime), 4.500 lượt/giờ và 500 lượt/phút. Lượng đã dùng được ghi vào `data/history/_usage.json`, nên các lần chạy khác nhau trong cùng ngày vẫn cộng chung hạn mức.
- Bỏ qua file đã tải. Bạn cứ **chạy lại mỗi ngày** cho tới khi báo `Còn 0 file`. Dừng giữa chừng bằng Ctrl+C cũng không sao.
- Thứ tự tải: CAMS trước, rồi ERA5 năm 2024 cho mọi điểm (đủ dữ liệu để replay bão Yagi), rồi trung tâm tỉnh từ năm mới về năm cũ, cuối cùng là điểm lưới.
- Nếu cần nhanh hơn, có thể tải trước cho trung tâm tỉnh với giai đoạn ngắn hơn, ví dụ `--kinds province_center --start-year 2005`.

### 2. Tính climatology

```powershell
python scripts/build_climatology.py                 # cần docker compose đang chạy để ghi DB
python scripts/build_climatology.py --no-db         # chỉ ghi file parquet
```

Mỗi dòng của climatology ứng với một tổ hợp (trạm, biến, tháng, giờ Việt Nam), gồm các trường `mean`, `std`, `p01`, `p05`, `p50`, `p95`, `p99` và `n_samples`. Một số điểm cần lưu ý:

- Có thêm biến dẫn xuất `precipitation_24h` (tổng mưa trượt 24 giờ) để khớp với ngưỡng "mưa 24h ≥ 50 mm".
- Hướng gió không có trong climatology, vì đây là biến vòng tròn nên mean/std không có ý nghĩa.
- Trạm có ít hơn 10 năm ERA5 sẽ bị bỏ qua (chỉnh bằng `--min-years`). Xem `data/climatology/coverage.csv` để biết trạm nào đã đủ dữ liệu.
- Climatology của PM chỉ dựa trên khoảng 3,5 năm dữ liệu CAMS, nên độ tin cậy thấp hơn. Cột `n_samples` thể hiện điều này.

Script chạy lại được bất cứ lúc nào: dữ liệu mới sẽ ghi đè lên dòng cũ trong DB (upsert).

> **Lưu ý cho báo cáo:**
> - ERA5 có độ phân giải khoảng 25 km, nên thường nóng hơn thực tế ở vùng núi (Sa Pa, Đà Lạt) và làm mượt mưa cực trị. Khi so dữ liệu live (mô hình dự báo) với climatology ERA5 sẽ có sai lệch hệ thống, cần nêu trong phần hạn chế hoặc hiệu chỉnh bias ở tuần 7.
> - Giấy phép dữ liệu là CC BY 4.0, nên phải ghi nguồn: *Weather data by Open-Meteo.com (ERA5, Copernicus/ECMWF); air quality: CAMS.*

## Tuần 3: EDA và `insight_facts`

```powershell
pip install -r requirements-dev.txt
jupyter lab notebooks/                 # chạy lần lượt 01 → 04 (Run All)
python scripts/load_insight_facts.py   # nạp phát hiện vào bảng insight_facts
```

| Notebook | Nội dung chính | Số hình |
|---|---|---|
| `01_eda_temperature` | bản đồ mùa, chu kỳ năm 8 vùng, vĩ độ & độ cao, tháng × giờ, ridgeline, nắng nóng & gió Lào, rét đậm/rét hại, warming stripes, xu hướng Sen–Mann-Kendall, kỷ lục | 13 |
| `02_eda_precipitation` | mùa mưa/khô, lịch mùa mưa từng điểm, chu kỳ mưa trong ngày, tần suất vs cường độ, mưa lớn theo tuần 10 ngày, GEV & mức lặp lại, biến động năm, hoa gió mùa, gió giật, **case study bão Yagi** | 13 |
| `03_eda_air_quality` | PM2.5 theo mùa, lịch ô nhiễm, **lịch VN_AQI** từng ngày, chu kỳ ngày, vượt QCVN/WHO, tác động của gió/mưa/độ ẩm/nghịch nhiệt, tương quan, đợt ô nhiễm kéo dài | 9 |
| `04_climatology` | biểu đồ quạt khí hậu nền, σ theo tháng × giờ, năm 2024 trên nền khí hậu, kiểm tra phân phối z-score, chọn ngưỡng detector | 5 |

- **Chạy được với dữ liệu chưa đủ:** lần chạy đầu, `build_cache` tổng hợp dữ liệu giờ thành bảng ngày / tháng-giờ / hoa gió trong `data/eda/` (vài phút), các lần sau chỉ xử lý trạm có file mới. Các phần cần chuỗi dài (xu hướng, GEV) tự bỏ qua nếu dưới 10 năm.
- **Hình cho báo cáo:** mỗi hình được lưu PNG 200 dpi vào `docs/figures/<notebook>/`.
- **`insight_facts`:** mỗi phát hiện là một câu tiếng Việt **sinh từ số liệu vừa tính** (không gõ tay con số), kèm `metrics` để hậu kiểm. Các câu được lưu vào `data/insight_facts/<notebook>.json`; chạy lại notebook rồi chạy lại script là cập nhật, không sinh bản trùng.
- **Phong cách hình:** thống nhất trong `notebooks/rwav_eda/theme.py`.
  - Màu theo vai trò của dữ liệu: 3 miền dùng 3 màu cố định, đã kiểm tra phân biệt được với người mù màu.
  - Thang một tông màu cho độ lớn, thang xanh–đỏ cho dị thường, bảng màu VN_AQI chính thức cho AQI.
  - Không dùng trục kép. Tiêu đề phụ thuộc số liệu được tính từ dữ liệu.
- **Bản đồ:** đường biên lấy từ Natural Earth, tải một lần về `data/geo/`. Bản đồ luôn thể hiện **QĐ. Hoàng Sa** và ô phụ **QĐ. Trường Sa**.
- **Dữ liệu giả lập:** `tests/fixtures/synthetic_history.py` sinh dữ liệu giả lập **chỉ để test** pipeline vẽ; không dùng cho phân tích.

## Tuần 4: dữ liệu live chảy vào DB

```
Open-Meteo (current + minutely_15) ──► ingestor ──► raw.weather ─┐
Open-Meteo Air Quality (CAMS)      ──► ingestor ──► raw.aqi ─────┼──► db-sink ──► observations (TimescaleDB)
                                       simulator ──► (cả hai) ───┘        │
                                                                         └──► dlq (bản ghi lỗi + lý do)
```

```powershell
docker compose up -d --build              # build image Python lần đầu (~1–2 phút), chạy ingestor + db-sink
docker compose logs -f ingestor db-sink   # xem log (JSON); Ctrl+C để thoát xem log
python scripts/check_pipeline.py          # kiểm tra dữ liệu đã vào DB

docker compose --profile sim up -d simulator   # (tùy chọn) dữ liệu giả lập mỗi 10 giây
docker compose stop simulator
```

Chạy thử ingestor ngoài Docker, không cần Kafka: `python -m services.ingestor --once --dry-run`.

| Service | Việc làm | Điểm thiết kế |
|---|---|---|
| `ingestor` | Gọi Open-Meteo cho 66 điểm (gom 33 tọa độ/request), chuẩn hoá về `Observation` | Lịch căn theo đồng hồ; chỉ phát khi API có mốc thời gian mới; ngân sách gọi API riêng (`data/ingest_usage.json`) |
| `db-sink` | Kafka → `observations` | Lô 500 bản ghi/1 s; COPY + upsert; commit offset sau khi ghi DB; trạm lạ hoặc JSON lỗi → `dlq` |
| `simulator` | Sinh dữ liệu theo climatology + nhiễu AR(1), mỗi 10 s | `source = "simulator"`, tách biệt dữ liệu thật; tắt mặc định |

**Một số điểm cần biết:**

- **Lượng mưa:** lượng mưa trong mỗi bản ghi là **tổng của bước thời gian** (15 phút với Open-Meteo, 10 giây với simulator), nên `obs_hourly.precip_sum` cộng lại ra đúng lượng mưa giờ.
- **Gộp thời tiết và bụi:** thời tiết và bụi của cùng một trạm, cùng nguồn, cùng mốc giờ được ghi chung một dòng. Upsert dùng `COALESCE`, nên cột không có giá trị mới sẽ giữ giá trị cũ. Ghi lặp lại một bản ghi cho kết quả không đổi.
- **Ngân sách API:** Open-Meteo miễn phí 10.000 lượt/ngày. Trong lúc backfill còn chạy (8.000 lượt/ngày), ingestor lấy dữ liệu **mỗi giờ** (1.800 lượt/ngày). Khi backfill xong, sửa `.env` như sau rồi chạy `docker compose up -d ingestor`:
  ```
  INGEST_WEATHER_INTERVAL_S=900
  INGEST_DAILY_BUDGET=6000
  ```
- **Hai luồng dữ liệu tách biệt:** `open_meteo` là dữ liệu mô hình dự báo, khác ERA5 dùng làm climatology. `simulator` tạo luồng tần suất cao để đo độ trễ end-to-end; db-sink log p50/p95 mỗi 60 giây.

## Tuần 5: kiểm soát chất lượng (QC) và VN_AQI

```
raw.weather ─┐                       ┌─► clean.observations (ok / suspect + lý do) ──► db-sink ──► observations
raw.aqi ─────┴──► qc-processor ──────┤
                                     └─► dlq (sai schema, thời điểm ở tương lai, không còn biến hợp lệ)
```

```powershell
docker compose up -d --build            # build lại image; khởi động qc-processor; db-sink chuyển sang clean.observations
docker compose logs -f qc-processor     # mỗi 60 s: số bản ghi ok / suspect / bad / trùng + lý do
python scripts/inject_faults.py         # bơm 5 bản ghi lỗi có chủ đích
python scripts/check_pipeline.py --hours 1
```

| Kiểm tra | Quy tắc | Kết quả |
|---|---|---|
| schema | Pydantic validate | → `dlq` |
| thời điểm | `event_time` ở tương lai hơn 10 phút | → `dlq` |
| range | ngoài miền vật lý, ví dụ nhiệt độ ngoài [-10, 50]°C, áp suất ngoài [700, 1080] hPa | xoá giá trị đó, gắn `suspect` |
| spike | thay đổi so với bản ghi trước vượt `min(trần, nền + tốc độ·Δt)`, ví dụ nhiệt độ 3 + 4°C/giờ, trần 12°C | `suspect` |
| stuck | cùng một giá trị kéo dài ≥ 6 giờ (≥ 4 bản ghi) | `suspect` |
| spatial | so với trung vị của ≥ 3 trạm trong bán kính 150 km. Nhiệt độ: hiệu chỉnh độ cao 6,5°C/km, lệch quá max(6°C, 4·MAD). PM2.5: chỉ xét phía **cao**, gấp > 4 lần và chênh > 50 µg/m³ | `suspect` |
| duplicate | trùng (trạm, nguồn, thời điểm, loại bản ghi) | bỏ qua |

- **QC không sửa số liệu.** Ngoại lệ duy nhất là xoá giá trị phi vật lý. Bất thường thật như bão hay nắng nóng chỉ bị gắn cờ, rồi được giữ nguyên cho anomaly-processor ở Tuần 7.
- **Tỉ lệ báo nhầm** trên dữ liệu simulator sạch là **0,025%**, đo trên 142.560 bản ghi, mô phỏng 3 × 6 giờ mùa đông.
- **VN_AQI giờ** (QĐ 1459/QĐ-TCMT) tính trong qc-processor bằng NowCast trên 12 giá trị trung bình giờ, rồi ghi vào cột `aqi`.
  - Cần ít nhất 2 trong 3 giờ gần nhất có dữ liệu.
  - Khi khởi động, qc-processor nạp 12 giờ PM gần nhất từ DB để có AQI ngay.
  - Với w* ≤ 0,5, mã dùng w = 0,5. Cần đối chiếu với văn bản gốc khi viết báo cáo.
- **Chạy và khởi động:** qc-processor chạy **một instance**, vì kiểm tra không gian cần thấy mọi trạm. Lần đầu nó đọc từ offset mới nhất (`QC_OFFSET_RESET=latest`) để không xử lý lại dữ liệu cũ.
- **Nguồn trạm đo (AQICN/OpenAQ) để sau.**
  - AQICN trả **chỉ số AQI chuẩn Mỹ** chứ không phải nồng độ, nên cần quy đổi ngược trước khi ghi vào `pm2_5`.
  - OpenAQ trả nồng độ trực tiếp nhưng cần API key.
  - Khi có token hoặc key, thêm các trạm này vào `stations.csv` với `kind = aqi_station`.

## Tuần 6: API và giao diện bản đồ realtime

```
clean.observations ──► api (cầu Kafka → Redis pub/sub) ──► WebSocket /ws/live ──► React (bản đồ cập nhật live)
TimescaleDB ─────────► api REST (/api/...) ───────────────────────────────────► snapshot, chuỗi thời gian
```

**1. Chạy API** (cùng các service khác):
```powershell
docker compose up -d --build
start http://localhost:8000/docs          # tài liệu API tương tác (Swagger)
```

**2. Chạy giao diện**. Cần cài **Node.js 22 LTS** trước (https://nodejs.org):
```powershell
cd web
npm install                               # lần đầu, khoảng 1–2 phút
npm run dev                               # mở http://localhost:5173
```
Nếu cổng 8000 đã bị chương trình khác chiếm, thêm `API_PORT=8001` vào `.env` và tạo `web/.env.local` chứa `RWAV_API=http://localhost:8001`.

Bật thêm simulator nếu muốn thấy bản đồ cập nhật mỗi 10 giây: `docker compose --profile sim up -d simulator`, rồi chọn **Giả lập** ở góc phải.

| Endpoint | Mô tả |
|---|---|
| `GET /api/health` | Trạng thái DB, Redis và số client WebSocket |
| `GET /api/stations` | 66 điểm (cache 5 phút) |
| `GET /api/observations/latest?source=open_meteo` | Giá trị mới nhất mỗi trạm. Thời tiết và bụi được lấy riêng rồi ghép lại, kèm `precip_1h` (cache 30 s) |
| `GET /api/stations/{id}/timeseries?metric=&source=&hours=72&bucket=hour` | Chuỗi `raw` / `hour` / `day`, kèm khí hậu nền **mean, std, p05, p95 theo đúng tháng và giờ Việt Nam** của từng điểm |
| `GET /api/national/hourly?source=&hours=48` | Diễn biến toàn quốc theo giờ: trung bình / thấp nhất / cao nhất qua mọi điểm (từ `obs_hourly`, cache 2 phút) |
| `GET /api/stations/{id}/forecast` | Dự báo 7 ngày (Open-Meteo) + VN_AQI giờ 5 ngày từ PM CAMS (NowCast). Không lưu DB, cache 30 phút |
| `GET /api/system/summary` | Số bản ghi theo nguồn trong 1 giờ qua |
| `WS /ws/live?source=open_meteo\|simulator\|all` | Message `{"type": "observation" \| "system", "ts", "data"}` (mục 11.2). Heartbeat mỗi 15 s |

**Giao diện (`web/`)**: React 19, Vite, TypeScript, Tailwind v4, MapLibre GL, TanStack Query, Zustand, ECharts. Router hash tự viết (`#/station/VN-HN-001`), không thêm thư viện.

| Trang | Đường dẫn | Nội dung |
|---|---|---|
| **Tổng quan** | `#/` | Bản đồ **chỉ lãnh thổ Việt Nam, 34 tỉnh/thành** (ranh giới sau 1/7/2025, có QĐ Hoàng Sa, Trường Sa), tô màu theo tỉnh (trung bình các điểm; AQI lấy điểm xấu nhất) hoặc theo điểm đo; nhiệt độ từ xanh lam (≤ 10 °C) tới đỏ (≥ 40 °C). Rê chuột để xem số liệu, bấm tỉnh để phóng tới tỉnh, bấm điểm để mở trang Địa điểm, Esc để về toàn quốc. Bên phải: 5 KPI, diễn biến 48 giờ toàn quốc (trục co theo dữ liệu, có chế độ kèm min–max), VN_AQI, xếp hạng 34 tỉnh — vừa một màn hình |
| **Phân tích** | `#/analysis` | Phân bố theo vùng (mỗi chấm một điểm), tóm tắt theo 3 miền, hoa gió, nhiệt độ – độ ẩm, mưa 1 giờ |
| **Địa điểm** | `#/station/{id}` | **Mức an toàn thời tiết** (đa giác 8 yếu tố, mỗi yếu tố chấm theo **cấp của một tiêu chuẩn đã công bố**, cấp tốt nhất = 10, xấu nhất = 1, chia đều: Nóng — Heat Index NWS; Lạnh — QĐ 18/2021 (TB 24 giờ); Độ ẩm — thang điểm sương NWS; Mưa — cường độ AMS; Gió — Beaufort/QĐ 18/2021; Không khí — VN_AQI; PM2.5 — WHO AQG 2021 (TB 24 giờ); Tia UV — UV Index WHO. Nhãn tổng không tốt hơn mức của yếu tố nguy hiểm nhất. Chi tiết và nguồn: `web/src/lib/safety.ts`); giá trị hiện tại 8 biến; câu tóm tắt "cao/thấp hơn trung bình cùng giờ bao nhiêu" tính từ dữ liệu; biểu đồ nhiệt độ, độ ẩm, áp suất, PM2.5 có **dải khí hậu nền p05–p95**, tooltip hiện độ lệch và z-score; mưa, gió, VN_AQI theo mức. Chọn 24 giờ – 30 ngày |
| **So sánh** | `#/compare?ids=…&var=…&h=…` | Tối đa 4 điểm (màu cố định theo ô), chồng đa giác mức an toàn + bảng điểm từng yếu tố và diện tích, chuỗi thời gian, chu kỳ ngày, bảng thống kê và độ lệch khí hậu. URL chia sẻ được |
| **Dự báo** | `#/forecast?id=…` | 7 thẻ ngày (thời tiết, max/min, mưa, xác suất mưa, gió giật, UV, AQI cao nhất), biểu đồ giờ nhiệt độ/cảm nhận, mưa, xác suất mưa, VN_AQI dự báo |
| **Hệ thống** | `#/system` | Trạng thái API/DB/Redis, sơ đồ pipeline, số bản ghi theo nguồn trong 1 giờ, luồng cập nhật realtime |
| Bất thường, Cảnh báo, AI Analyst, Replay | `#/anomalies` … | Khung trang + phạm vi sẽ làm (tuần 7, 8, 10–11, 12). Trang Cảnh báo đã có bảng ngưỡng hazard và "kiểm tra nhanh" theo số liệu hiện tại |

- **Ranh giới tỉnh:** `web/public/geo/vn34.json` (~400 KB) tạo bằng `scripts/build_vn_geo.py` từ dữ liệu của Nguyễn Duy Liêm (2025). Không cần bản đồ nền bên ngoài nên chạy được cả khi offline.
- **Thang màu và định dạng:** dùng chung với notebook EDA; AQI theo bảng màu VN_AQI chính thức; 3 màu miền và 4 màu so sánh lấy từ bảng màu đã kiểm định cho nền tối. Số theo kiểu Việt Nam (`1.234,5`), giờ theo múi Asia/Ho_Chi_Minh.
- **Lệnh kiểm tra:** `npm test` chạy unit test (màu, trạng thái realtime, tổng hợp Dashboard, thời tiết). `npm run build` kiểm tra kiểu TypeScript rồi build bản production.

## Tuần 7: phát hiện bất thường

```
clean.observations ──► anomaly-processor ──► anomalies ──► db-sink ──► anomaly_events
                          ▲ climatology (DB, làm mới mỗi giờ)   └──► api ──► WebSocket {"type": "anomaly"}
```

| Detector | Điều kiện | Áp dụng cho |
|---|---|---|
| D1 ngưỡng cố định | nhiệt độ ≥ 39 °C hoặc ≤ 4 °C · gió giật ≥ 62 km/h (cấp 8) · PM2.5 giờ ≥ 150 µg/m³ | không cần khí hậu nền |
| D2 z-score | z = (x − mean[tháng, giờ VN]) / max(std, sàn), \|z\| > 3 | nhiệt độ, độ ẩm, áp suất; gió giật và PM2.5 chỉ xét phía cao |
| D3 percentile | x > p99 hoặc x < p01 của ô khí hậu nền | như D2 |
| D8 kéo dài | z trung bình theo giờ cùng chiều, \|z\| > 2, liên tục ≥ 6 giờ | như D2 |

Phát sự kiện khi **D1 ∨ D8 ∨ (D2 ∧ D3 ở ≥ 2 bản ghi liên tiếp) ∨ \|z\| ≥ 4** (biến gần chuẩn). Loại: `spike`, `level_shift` (≥ 3 bản ghi liên tiếp), `persistent` (D8). Chống lặp: cùng điểm/biến/loại/chiều chỉ phát lại sau 60 phút hoặc khi mạnh hơn ≥ 1 đơn vị z. Biến bị QC gắn cờ (range/spike/stuck/spatial) bị bỏ qua. `anomaly_id` là UUID xác định từ (nguồn, trạm, biến, thời điểm, loại) nên gửi lặp không tạo bản ghi trùng. Từ tuần 9, ngưỡng và chế độ quyết định nằm ở `config/detectors.yaml` (xem phần Tuần 9); quyết định ở trên là `mode: rules`.

**Chạy** (cần bảng `climatology` trong DB, nếu chưa có chỉ D1 hoạt động):
```powershell
python scripts/build_climatology.py --min-years 1      # tạm thời khi ERA5 chưa tải đủ; chạy lại không cờ khi đủ 1995–2024
docker compose up -d --build                           # thêm service anomaly-processor; db-sink ghi thêm anomalies
python scripts/inject_anomalies.py                     # bơm 4 kịch bản có nhãn (source = replay)
docker compose logs anomaly-processor --tail 20
python scripts/check_pipeline.py --hours 12            # có thêm mục climatology và bất thường
```
Trên web chọn nguồn **Phát lại** để xem các kịch bản vừa bơm ở trang **Bất thường** và trang **Địa điểm** (Hà Nội, Đà Nẵng, TP.HCM, Hải Phòng). Dọn: `DELETE FROM observations WHERE source='replay'; DELETE FROM anomaly_events WHERE source='replay';`

| Endpoint | Mô tả |
|---|---|
| `GET /api/anomalies?source=&hours=24&station_id=&metric=&anomaly_type=&limit=` | Danh sách sự kiện, mới nhất trước |
| `GET /api/anomalies/heatmap?source=&hours=72` | Ma trận điểm × giờ (số sự kiện, \|độ lệch\| lớn nhất) |
| `GET /api/anomalies/summary?source=&hours=24` | Đếm theo biến và loại (dùng cho huy hiệu ở thanh bên) |

**Giao diện:** trang **Bất thường** (lọc thời gian/biến/loại/vùng, 5 KPI, bản đồ nhiệt điểm × giờ với thang phân kỳ xanh–đỏ theo chiều lệch, số sự kiện theo biến và loại, bảng chi tiết kèm detector đã kích hoạt; sự kiện mới đến qua WebSocket được gộp ngay). Trang **Địa điểm** đánh dấu ▲/▼ trên các biểu đồ tại thời điểm bất thường. Thanh bên hiện số sự kiện 24 giờ qua. Nút nguồn có thêm **Phát lại**.

## Tuần 8: cảnh báo

```
clean.observations ─┐                                      ┌─► db-sink ─► alerts + alert_history
anomalies ──────────┼─► alert-manager ─► alerts (compact) ─┼─► api ─► WebSocket {"type": "alert"} ─► toast, trang Cảnh báo
TimescaleDB (24 h) ─┘        └─► Telegram (tuỳ chọn)        └─► (tuần 10) insight-worker
```

**Luật** nằm ở `config/hazard_rules.yaml` (alert-manager và API cùng đọc; sửa rồi `docker compose restart alert-manager api`):

| Hazard | Đầu vào | Mức | Kết thúc khi |
|---|---|---|---|
| Nắng nóng | nhiệt độ hiện tại | ≥ 35 thấp · ≥ 37 trung bình · ≥ 39 cao | < 34 °C liên tục 2 giờ |
| Rét | nhiệt độ TB 24 giờ (DB, ≥ 18 giờ số liệu) | ≤ 15 rét đậm · ≤ 13 rét hại | > 16 °C liên tục 2 giờ |
| Mưa lớn | tổng mưa 24 giờ (DB) | ≥ 50 · ≥ 100 mm | < 40 mm liên tục 2 giờ |
| Gió mạnh | gió giật | ≥ 62 (cấp 8) · ≥ 89 km/h (cấp 10) | < 52 km/h liên tục 2 giờ |
| Không khí | VN_AQI giờ | ≥ 151 · ≥ 201 · ≥ 301 | < 141 liên tục 2 giờ |
| Bất thường kéo dài | sự kiện `persistent` ≥ 24 giờ | \|z\| ≥ 2 thông tin · ≥ 3 thấp | không có sự kiện mới sau 7 giờ |

**Vòng đời và chống spam (mục 9.2–9.3):** gom theo (nguồn, hazard, vùng khí hậu) → một cảnh báo nhiều điểm; **leo thang** khi mức tăng hoặc số điểm tăng gấp đôi (≥ 3 điểm); mức không giảm khi đang mở; **kết thúc** khi mọi điểm ra khỏi ngưỡng − biên liên tục thời gian giữ (hysteresis); cập nhật danh sách điểm tối đa 5 phút một lần; thông báo chỉ khi mở / leo thang / kết thúc và không gửi lại cùng mức trong 3 giờ. Thời gian theo `event_time` của số liệu nên phát lại dữ liệu quá khứ vẫn đúng. Khởi động lại thì nạp cảnh báo chưa kết thúc từ DB, không mở trùng. db-sink chỉ ghi đè khi bản mới không cũ hơn và ghi `alert_history` mỗi lần đổi trạng thái/mức.

**Telegram (tuỳ chọn):** thêm vào `.env` rồi `docker compose up -d alert-manager`:
```
TELEGRAM_BOT_TOKEN=123456:ABC...      # tạo bot với @BotFather
TELEGRAM_CHAT_ID=987654321            # nhắn bot 1 tin, mở https://api.telegram.org/bot<TOKEN>/getUpdates để lấy chat.id
TELEGRAM_SOURCES=open_meteo           # thêm ,replay nếu muốn nhận cả kịch bản thử
TELEGRAM_MIN_SEVERITY=low
```

**Chạy thử:**
```powershell
docker compose up -d --build                     # thêm alert-manager; db-sink ghi thêm alerts
python scripts/inject_hazards.py                 # ~15 giây: nắng nóng (mở -> leo thang x3 -> kết thúc), gió mạnh, bụi
docker compose logs alert-manager --tail 30
python scripts/check_pipeline.py --hours 12
```
Trên web chọn nguồn **Phát lại** → trang **Cảnh báo**: kỳ vọng 1 cảnh báo nắng nóng *Đã kết thúc* (timeline: mở mức thấp → leo thang trung bình → leo thang do lan rộng → leo thang cao → kết thúc), gió giật cấp 8 ở Trung Trung Bộ và không khí rất xấu ở Đồng bằng Bắc Bộ *Đang mở*; toast hiện khi có cảnh báo mới. Dọn: `DELETE FROM alerts WHERE source='replay';`

| Endpoint | Mô tả |
|---|---|
| `GET /api/alerts?source=&status=active\|resolved\|all&hours=168&region=` | Cảnh báo đang diễn ra trước, rồi đã kết thúc trong N giờ |
| `GET /api/alerts/{id}` | Chi tiết + lịch sử đổi trạng thái/mức |
| `GET /api/alerts/rules` | Ngưỡng đang áp dụng (từ YAML) |

**Giao diện:** trang **Cảnh báo** (5 KPI, danh sách theo trạng thái, chi tiết: tóm tắt, thời lượng, đỉnh, điểm bị ảnh hưởng kèm giá trị hiện tại, bản đồ định vị, timeline vòng đời, chỗ cho Insight Card tuần 10, bảng ngưỡng); **toast** góc phải khi mở / leo thang / kết thúc; KPI đầu tiên ở **Tổng quan** là số cảnh báo đang mở; huy hiệu số cảnh báo trên thanh bên.

## Tuần 9: detector ML, ensemble và đánh giá

```
clean.observations ─► anomaly-processor ─────────────────────────────► anomalies
                        D1 D2 D3 D8 (thống kê, tuần 7)
                        đặc trưng: z, Δz 1/3/24 giờ, lệch so với 5 trạm lân cận, giờ/ngày trong năm
                        D4 EWMA + CUSUM (online)   D6 Half-Space Trees (online)
                        D7 Isolation Forest ◄── data/models/iforest.npz ◄── scripts/evaluate_detectors.py
                        └─ ensemble: tổng phiếu có trọng số (config/detectors.yaml)
```

| Detector | Cách làm | Ghi chú |
|---|---|---|
| D4 EWMA/CUSUM | trên r = z − nền chậm (7 ngày): EWMA nhanh (τ 3 giờ) và CUSUM hai phía (k 0,75, h 10 z·giờ); điểm = max(\|EWMA\|/1,6, CUSUM/10) | hệ số theo thời gian thực nên dữ liệu 10 giây hay 1 giờ cho cùng hành vi; bắt dịch mức và trôi dần |
| D6 Half-Space Trees | 25 cây cao 8, cửa sổ 1.000 bản ghi, học liên tục; một mô hình cho mỗi (nguồn, biến) dùng chung giữa các trạm | cùng thuật toán với `river.HalfSpaceTrees`, cài bằng numpy (image không thêm thư viện, tái lập bằng seed) |
| D7 Isolation Forest | 200 cây, huấn luyện offline trên 1 năm số liệu thật (9 đặc trưng); anomaly-processor chấm từng bản ghi bằng numpy (~9.000 lượt/s), không cần scikit-learn | file `data/models/iforest.npz`; tự nạp lại khi file đổi. Chưa có file thì `mode: ensemble` tạm chạy như `rules` |

**Ensemble** (`mode: ensemble`): bất thường khi tổng phiếu ≥ 2, với trọng số D1 1 · D2 0,5 · D3 0 · D4 0,5 · D6 1,5 · D7 1 · D8 0,5 (phiếu khi D4 ≥ 1,5, D6 ≥ 0,4, D7 ≥ 0,99), hoặc một detector rất mạnh (D1, D6 ≥ 0,6, D7 ≥ 0,999). Trọng số và ngưỡng do `evaluate_detectors.py` chọn trên năm validation (leo đồi theo từng tham số, mục tiêu F1 theo sự kiện); D3 nhận trọng số 0 vì trùng thông tin với D2 mà báo động giả nhiều nhất. Sự kiện `persistent` (D8) vẫn phát theo nhánh riêng; loại mới `drift` khi D4 báo mà \|z\| còn dưới 3. `detectors` của mỗi sự kiện có thêm `d4_score`, `d6_score`, `d7_score`.

**Đánh giá offline** (`python scripts/evaluate_detectors.py`, ~6–10 phút): 15 trạm có ERA5 1995–2024, 5 biến, số liệu **thật** theo giờ + nhãn bơm (đột biến ±4–8σ, dịch mức +3–5σ 12–48 giờ, trôi 4–6σ trong 1–3 ngày, kẹt 6–24 giờ, kéo dài +2–3σ 2–5 ngày; 1 nhãn mỗi ~20 ngày mỗi chuỗi). Khí hậu nền chỉ tính từ các năm trước năm test. Chọn ngưỡng trên 2023 (1.084 nhãn), báo cáo trên 2024 (1.114 nhãn):

| Detector (test 2024) | P sự kiện | R sự kiện | F1 sự kiện | F1 theo giờ | FP/trạm/ngày |
|---|---|---|---|---|---|
| D1 Ngưỡng cố định | 87,7 | 15,7 | 26,7 | 6,8 | 0,01 |
| D2 z-score | 55,3 | 74,2 | 63,4 | 48,4 | 0,18 |
| D3 Percentile | 35,3 | 79,3 | 48,8 | 50,7 | 0,46 |
| D4 EWMA/CUSUM | 59,7 | 54,0 | 56,7 | 45,4 | 0,10 |
| D6 Half-Space Trees | 72,8 | 75,1 | 74,0 | 13,9 | 0,10 |
| D7 Isolation Forest | 72,7 | 76,5 | 74,6 | 23,3 | 0,10 |
| D8 Kéo dài | 39,4 | 58,4 | 47,1 | 50,5 | 0,25 |
| Luật tuần 7 | 61,7 | 64,2 | 62,9 | 45,6 | 0,12 |
| **Ensemble** | **77,9** | **75,5** | **76,7** | 27,2 | 0,08 |

Ensemble hơn luật tuần 7 khoảng 14 điểm F1 theo sự kiện và giảm báo động giả 1/3. F1 theo giờ thấp vì ensemble báo ở **đầu** sự kiện (đủ để cảnh báo); độ dài sự kiện kéo dài do D8 (`persistent`) và D2 đảm nhận. Nhãn "kẹt" gần như không detector khí tượng nào thấy — đó là việc của QC (stuck ≥ 6 giờ). Precision là cận dưới: đợt rét, nắng nóng, ô nhiễm thật trong số liệu không có nhãn nên bị tính là báo động giả. Script cũng xuất mô hình D7 (huấn luyện trên số liệu thật 2023, không bơm nhãn) ra `data/models/iforest.npz`, ghi `data/eval/` và bảng `detector_evaluations`.

**Đánh giá end-to-end trên simulator:** simulator có thêm bơm nhãn (`SIM_INJECT_PER_HOUR`, loại như trên nhưng ngắn hơn vì chạy theo thời gian thực) và từ tuần này sinh chuỗi trơn có tương quan theo vùng (trước đây nhiễu AR(1) ở bước 10 giây cắt ngưỡng liên tục, sinh bất thường giả). `evaluate_online.py` so nhãn với sự kiện anomaly-processor phát ra **và** cờ QC (đột biến lớn, lệch hẳn trạm lân cận và kẹt giá trị thường bị QC chặn trước, đúng thiết kế ba tầng).

**Chạy:**
```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt                 # thêm scikit-learn
python scripts/evaluate_detectors.py                # hoặc --load-json để nạp kết quả có sẵn trong data/eval
docker compose up -d --build                         # anomaly-processor đọc config/ và data/models (mount)
docker compose logs anomaly-processor --tail 5       # "D7 Isolation Forest: đã nạp …", "mode ensemble"
# kiểm chứng end-to-end (2–3 giờ): đặt SIM_INJECT_PER_HOUR=6 trong .env rồi
docker compose --profile sim up -d simulator
python scripts/evaluate_online.py --hours 3
```
Trang **Bất thường → Đánh giá detector** hiện bảng so sánh (test/validation), F1 theo sự kiện, tỉ lệ phát hiện theo loại nhãn và kết quả online. Notebook `05_anomaly_evaluation.ipynb` vẽ các hình cho báo cáo vào `docs/figures/05_anomaly_evaluation/`. Muốn quay về quyết định tuần 7: `ANOMALY_MODE=rules` trong `.env` hoặc `mode: rules` trong `config/detectors.yaml`, rồi `docker compose restart anomaly-processor`.

| Endpoint | Mô tả |
|---|---|
| `GET /api/eval/detectors` | Lượt đánh giá offline mới nhất (validation + test), lượt online mới nhất, cấu hình đang dùng |

## Tuần 10: Insight Card (AI diễn giải cảnh báo)

```
alerts (mở / leo thang) ─► insight-worker ─► gom 60 s ─► tool truy vấn DB ─► Gemini viết thẻ ─► hậu kiểm số liệu
control (nút "Tạo lại") ─┘                                                                      │ sai số / hết lượt / không có key
                                                         bảng insights ◄─ thẻ ◄─────────────────┴─► thẻ theo mẫu
                                                         Redis rwav:live {"type": "insight"} ─► trang Cảnh báo
```

**Nguyên tắc (mục 10.1):** số liệu đến từ DB, LLM chỉ diễn giải; LLM không viết SQL mà gọi 9 tool có kiểm soát
(`services/ai/tools.py`: `get_current_conditions`, `get_timeseries`, `compare_to_baseline`, `get_anomalies`,
`get_active_alerts`, `get_alert_detail`, `top_extremes`, `find_similar_events`, `get_insight_facts`); mọi lần gọi tool
được lưu làm **bằng chứng**; prompt có phiên bản (`insight-card/v1`, `services/ai/prompts.py`).

**Sinh một thẻ:** insight-worker tự gọi trước 5 tool (chi tiết cảnh báo, so với khí hậu nền, chuỗi 72 giờ, phát hiện EDA,
cảnh báo tương tự) rồi gửi cho Gemini; Gemini có thể gọi thêm tool (tối đa 2 vòng) và trả JSON gồm *chuyện gì đang xảy
ra · so với mọi năm · vì sao · ảnh hưởng · nên làm gì · độ tin cậy*. **Hậu kiểm:** mọi con số trong thẻ phải có trong
kết quả tool (cho phép làm tròn); sai thì yêu cầu viết lại 1 lần, vẫn sai thì dùng **thẻ theo mẫu** dựng thẳng từ số liệu
(luôn đúng số). Không có `GEMINI_API_KEY`, Gemini báo hết lượt, hoặc vượt giới hạn tự đặt (15 thẻ/giờ, 300 lượt gọi/ngày)
cũng dùng thẻ theo mẫu — hệ thống không bao giờ thiếu thẻ vì AI. Mỗi cảnh báo có một thẻ cho mỗi mức (leo thang → thẻ mới).

**Bật Gemini (miễn phí):** tạo key tại https://aistudio.google.com/apikey rồi thêm vào `.env`:
```
GEMINI_API_KEY=AIza...
GEMINI_MODEL=gemini-3.5-flash-lite
```
Flash-Lite có hạn mức miễn phí theo ngày cao hơn; `gemini-3.8-flash` viết tốt hơn nhưng ít lượt miễn phí hơn (xem hạn mức
hiện hành của project trong AI Studio). Rồi `docker compose up -d insight-worker`.

**Chạy thử:**
```powershell
python scripts/load_insight_facts.py                 # nạp phát hiện EDA (nếu chưa) để thẻ có phần "vì sao"
docker compose up -d --build                         # thêm insight-worker
python scripts/try_insight.py                        # sinh thử 1 thẻ cho cảnh báo mới nhất, in thẻ + hậu kiểm + bằng chứng
python scripts/inject_hazards.py                     # tạo cảnh báo nguồn "Phát lại" -> ~1 phút sau có thẻ
docker compose logs insight-worker --tail 20
```
Trên web: **Cảnh báo** → chọn cảnh báo → khối **Insight Card** (độ tin cậy, "✓ Số liệu đã đối chiếu", bằng chứng gập lại,
nút **Tạo lại**). Thẻ mới đến qua WebSocket nên trang tự cập nhật. Nguồn giả lập mặc định không tự sinh thẻ (đỡ tốn lượt;
bấm "Tạo thẻ" hoặc thêm `simulator` vào `INSIGHT_SOURCES`).

| Endpoint | Mô tả |
|---|---|
| `GET /api/alerts/{id}` | thêm trường `insight` (thẻ mới nhất + bằng chứng) |
| `POST /api/alerts/{id}/insight` | yêu cầu sinh lại thẻ (gửi lệnh vào topic `control`) |
| `GET /api/insights?source=&alert_id=&limit=` | các thẻ mới nhất |

## Tuần 11: bản tin, AI Analyst, "Vì sao bất thường?", đánh giá AI

```
web ─POST /api/ai/chat──► api ─► Gemini streamGenerateContent (SSE) ⇄ 10 tool truy vấn DB ─► hậu kiểm số
    ◄──── text/event-stream: tool_call · tool_result · text (từng đoạn) · verify · done ────┘
insight-worker ─ 6:00 giờ VN ─► 6 tool (nóng/lạnh/mưa/PM2.5/cảnh báo/bất thường) + dự báo 3 thành phố
               ─► Gemini viết JSON ─► hậu kiểm ─► bảng insights (kind = daily_bulletin) ─► trang Tổng quan
```

- **AI Analyst** (menu *AI Analyst*): hỏi tiếng Việt, câu trả lời hiện dần; phía trên là các "chip" tool đã gọi —
  bấm để xem số liệu gốc (biểu đồ chuỗi, xếp hạng). Dưới câu trả lời: "✓ N con số đã đối chiếu" hoặc cảnh báo số
  không khớp. Nhớ 8 lượt hội thoại gần nhất. Thêm tool `get_forecast` (dự báo Open-Meteo 1–3 ngày).
  Giới hạn `AI_CHAT_MAX_PER_HOUR` câu/giờ cho cả hệ thống để không vượt hạn mức miễn phí.
- **Vì sao bất thường?**: trang *Bất thường* → nút **Vì sao?** ở mỗi dòng, hoặc bấm tam giác ▲ trên biểu đồ ở trang
  Địa điểm → ngăn bên phải, AI giải thích (so với khí hậu nền, diễn biến trước/sau, điểm lân cận, nguyên nhân có thể).
- **Bản tin sáng**: insight-worker tự tạo lúc `BULLETIN_HOUR` (mặc định 6 giờ VN) cho các nguồn `BULLETIN_SOURCES`;
  trang Tổng quan hiện một dòng tiêu điểm, bấm để mở đủ mục (nhiệt độ, mưa, không khí, cảnh báo, ngày tới, lời khuyên).
  Chưa có bản tin → nút **Tạo bản tin**. Không có key/hết lượt → bản tin theo mẫu dựng thẳng từ số liệu.

**Đánh giá AI** (`tests/ai_eval/questions.yaml`, 43 câu, 10 nhóm: hiện tại, cực trị, so khí hậu nền, chuỗi thời gian,
bất thường, cảnh báo, dự báo, hiểu biết, so sánh, ngoài phạm vi). Mỗi câu có tool mong đợi và đáp án tham chiếu tính
bằng cách gọi tool trực tiếp ngay lúc chấm; chấm 3 tiêu chí: **gọi đúng tool**, **câu trả lời chứa đáp án**,
**hậu kiểm số đạt** (câu ngoài phạm vi: không gọi tool và từ chối). Kèm thời gian phản hồi và token.

```powershell
docker compose up -d --build                 # api (chat) + insight-worker (bản tin) bản mới
python scripts/evaluate_ai.py --oracle       # kiểm tra bộ chấm và dữ liệu, không tốn lượt Gemini
python scripts/evaluate_ai.py                # 43 câu với Gemini thật (~5–8 phút, nghỉ 5 s/câu) -> data/eval/ai_eval.json
python scripts/evaluate_ai.py --only x01,b01 -v   # xem chi tiết vài câu
```

| Endpoint | Mô tả |
|---|---|
| `GET /api/ai/status` | đã bật AI chưa, model, giới hạn/giờ |
| `POST /api/ai/chat` | `{"question", "history": [{role, content}], "source"}` → `text/event-stream` |
| `POST /api/ai/explain` | `{"anomaly_id", "source"}` → SSE, sự kiện đầu là `question` (câu hỏi đã dựng) |
| `GET /api/insights/bulletin/latest?source=` | bản tin mới nhất |
| `POST /api/insights/bulletin?source=` | yêu cầu tạo bản tin ngay (lệnh `bulletin.generate` vào topic `control`) |

## Tuần 12: phát lại sự kiện lịch sử, System Health, Prometheus/Grafana

```
trang Phát lại ─POST /api/replay/start─► control ─► replayer ─ đọc data/history (ERA5 + CAMS) theo giờ
                                                     │  source = "replay", GIỮ NGUYÊN ngày giờ lịch sử
                                                     ├─► raw.weather / raw.aqi ─► qc ─► anomaly ─► alert ─► insight (như thật)
                                                     └─► source_clock: "bây giờ" của nguồn replay = giờ vừa phát
```

**Vì sao giữ nguyên ngày giờ?** Dữ liệu bão Yagi mang ngày 7/9/2024 nên detector so với khí hậu nền **tháng 9** (đúng
mùa), cảnh báo và Insight Card ghi đúng ngày. Để các truy vấn "24 giờ qua" vẫn đúng, mọi truy vấn theo thời gian dùng
`rwav_now(source)` (bảng `source_clock`, `db/migrations/080_replay.sql`): nguồn replay lấy giờ replayer vừa phát, nguồn
khác là `now()`. Dừng phát thì đồng hồ đứng yên — dữ liệu, cảnh báo, AI vẫn xem/hỏi lại được. Phát sự kiện mới: replayer
xoá dữ liệu replay cũ và gửi `control {"type": "source.reset"}` để qc/anomaly/alert quên trạng thái cũ.

| Sự kiện | Thời gian | Điểm dữ liệu cần |
|---|---|---|
| Bão Yagi (bão số 3) | 6–9/9/2024 | ERA5 2024 (đã đủ 66 điểm) |
| Nắng nóng kỷ lục Bắc Trung Bộ | 4–8/5/2023 | ERA5 2023 |
| Rét hại lịch sử miền Bắc | 22–26/1/2016 | ERA5 2016 |
| Ô nhiễm bụi mịn Hà Nội | 22–26/12/2024 | ERA5 + CAMS 2024 |

Sự kiện thêm/sửa trong `config/replay_events.yaml` (giờ VN). Điểm chưa tải năm đó được bỏ qua — thẻ sự kiện hiện "x/66
điểm". Mỗi sự kiện phát thêm 24 giờ "khởi động" rất nhanh trước cửa sổ chính để detector có đà. Tốc độ ×60 … ×3600
(×360: 1 giờ dữ liệu = 10 giây, sự kiện 72 giờ ≈ 12 phút), đổi được khi đang phát; tạm dừng/tiếp tục/dừng.

```powershell
docker compose up -d --build              # thêm service replayer; api, qc, anomaly, alert nhận lệnh reset
```
Web → **Replay & Giả lập** → chọn **Bão Yagi** → **Phát**. Góc trên hiện "Bão Yagi · 07/09/2024 …" khi xem nguồn
**Phát lại**; nút *Xem trên bản đồ / Cảnh báo / Bất thường / Hỏi AI* chuyển các trang sang nguồn đó. Không dùng API:
`docker compose exec replayer python -m services.replayer --event yagi --speed 720` (dừng replayer chính trước).

**Bơm bất thường theo lệnh** (simulator phải chạy: `docker compose --profile sim up -d simulator`): khối *Simulator* chọn
điểm, biến, loại (đột biến, dịch mức, trôi, kẹt số, kéo dài) → `POST /api/simulator/inject` → nhãn vào `injected_anomalies`.

**System Health** (menu *Hệ thống*), không cần sửa từng service — API (tiến trình `API_BRIDGE=1`) lấy mẫu Kafka mỗi 10 giây:
thông lượng theo topic (độ tăng end offset), consumer lag và số thành viên từng consumer group (= service đang chạy),
độ trễ ingest → API p50/p95 (đo trên `clean.observations`), tỉ lệ DLQ, cảnh báo mở, bất thường 1 giờ, lượt gọi/token AI.

**Prometheus + Grafana** (tuỳ chọn, ~300 MB RAM):
```powershell
docker compose --profile monitoring up -d   # Prometheus :9090 (scrape api:8000/metrics) · Grafana :3000 (admin/admin)
```
Dashboard "RWAV — Pipeline" có sẵn (thông lượng, lag, độ trễ, cảnh báo, DLQ, AI). Metric: `rwav_messages_in_total`,
`rwav_topic_rate`, `rwav_consumer_lag`, `rwav_consumer_members`, `rwav_e2e_latency_seconds`, `rwav_dlq_ratio`,
`rwav_alerts_open`, `rwav_anomalies_1h`, `rwav_insights_24h`, `rwav_llm_calls_total`, `rwav_llm_tokens_total`.

| Endpoint | Mô tả |
|---|---|
| `GET /api/replay` | sự kiện (kèm số điểm có dữ liệu), trạng thái replayer, đồng hồ replay |
| `POST /api/replay/start` | `{"event": "yagi", "speed": 360}` |
| `POST /api/replay/control` | `{"action": "pause" \| "resume" \| "stop" \| "speed", "speed"?}` |
| `POST /api/simulator/inject` | `{"station_id", "metric", "anomaly_type", "magnitude"?, "minutes"?}` |
| `GET /api/system/pipeline` | số liệu cho trang Hệ thống |
| `GET /metrics` (= `/api/system/metrics`) | Prometheus |

## Tuần 13: load test, tối ưu, độ ổn định

**1. Cập nhật DB** (DB tạo từ các tuần trước chưa có migration mới — chạy một lần, chạy lại không sao):
```powershell
python scripts/db_migrate.py          # áp 080_replay.sql, 090_performance.sql (chỉ mục mới); --list để xem
```

**2. Load test** (mục 14.2): bơm bản ghi nguồn `loadtest` (tách khỏi dữ liệu thật, tự xoá khi xong) vào
`raw.weather` theo từng mức, đo trọn đường đi raw → qc-processor → clean → db-sink:
```powershell
python scripts/load_test.py                                  # 100 -> 1.000 -> 5.000 msg/s, mỗi mức 60 giây (~5 phút)
python scripts/load_test.py --rates 200,2000 --duration 30   # tuỳ chọn
python scripts/load_test.py --api-only                       # chỉ đo API
```
Mỗi mức in: tốc độ gửi thực tế · số bản ghi tới `clean.observations` · độ trễ ingest → clean p50/p95/p99 · số bản
ghi trong DB và thời gian db-sink đuổi kịp sau khi ngừng bơm · consumer lag lớn nhất của từng service · CPU/RAM các
container (`docker stats`). Sau đó đo 13 endpoint API mà web dùng (lần đầu, p50, p95, req/s với 10 yêu cầu song
song). Kết quả `data/eval/load_test.json` dùng cho bảng hiệu năng trong báo cáo.

**Kết quả lần đo đầu (12/11/2026, Docker Desktop trên Windows, 1 broker, mỗi service 1 tiến trình):**

| Mức bơm | Tới clean | Trễ ingest → clean p50 / p95 / p99 | DB ghi kịp sau khi ngừng | Lag lớn nhất |
|---|---|---|---|---|
| 100 msg/s | 6.000/6.000 | 8 ms / 0,5 s / 2,8 s | ngay | 499 (db-sink) |
| 1.000 msg/s | 60.000/60.000 | 86 ms / 5,2 s / 6,6 s | 0,1 s | 42.946 (anomaly-processor) |
| 5.000 msg/s | 300.000/300.000 | 89 s / 169 s / 171 s | 169 s | 289.348 (anomaly-processor) |

Không mất bản ghi ở mức nào. Điểm nghẽn: qc-processor (~1.400 msg/s, do chờ Kafka xác nhận sau mỗi lô 500 bản ghi)
và anomaly-processor (~1.500 msg/s, đo được ~650 µs/bản ghi). Đã tối ưu: lô 2.000 bản ghi (`QC_BATCH`,
`ANOMALY_BATCH`), gom message lớn hơn khi gửi, thay `np.median` trên mảng nhỏ (anomaly còn ~300 µs/bản ghi) — chạy
lại load test để có số sau tối ưu. Tải thật của hệ thống: 66 điểm × (thời tiết + không khí) mỗi 10 giây ≈ 13 msg/s
với simulator, nên còn dư hơn 100 lần. API: p50 30–46 ms, 160–210 yêu cầu/giây với 10 yêu cầu song song.

**3. Tối ưu đã làm:** chỉ mục `observations (source, station_id, event_time DESC)` cho "số liệu mới nhất theo nguồn"
(DISTINCT ON), `insights (kind, source, created_at)`, `anomaly_events (source, station_id, event_time)`; cache Redis
cho tóm tắt bất thường (thanh bên gọi ở mọi trang), tóm tắt nguồn, số liệu DB của trang Hệ thống; diễn biến toàn
quốc nguồn Phát lại cache 15 giây thay vì 2 phút. So sánh: chạy `--api-only` trước và sau `db_migrate.py`.

**4. Giao diện ổn định hơn:** lỗi hiển thị ở một trang không còn làm đen cả ứng dụng (ErrorBoundary: thông báo,
"Thử lại", "Tải lại trang"); dải vàng khi mất WebSocket quá 8 giây hoặc API không trả lời; chuyển trang mờ dần
(tắt khi Windows bật "giảm hiệu ứng").

**5. Test:**
```powershell
python -m pytest -q --basetemp .pytest_tmp                       # unit test (test tích hợp tự bỏ qua)
$env:RWAV_INTEGRATION = "1"; python -m pytest -q tests/integration --basetemp .pytest_tmp; $env:RWAV_INTEGRATION = ""
cd web; npm test; cd ..                                           # vitest (đồng hồ phát lại, AI chat...)
```
Test tích hợp chạy trên hệ thống thật: gọi mọi endpoint GET mà web dùng với cả 3 nguồn; gửi bản ghi thô và kiểm tra
nó đi qua QC → DB → API, chuỗi nắng nóng mở được cảnh báo; `/metrics` có đủ chuỗi chính.

## Cập nhật giao diện (sau tuần 13)

- Mọi trang luôn dùng **dữ liệu thời gian thực** (Open-Meteo); bỏ nút chọn nguồn ở thanh trên.
- Dữ liệu phát lại **chỉ hiển thị trong trang Replay**: biểu đồ các điểm chính, "cao nhất/lạnh nhất lúc này",
  danh sách cảnh báo (bấm để mở Insight Card), hỏi AI về sự kiện. Dừng phát không còn ảnh hưởng trang khác.
- Biểu đồ đứt quãng ở những giờ không có dữ liệu (máy tắt) thay vì nối thẳng. Ingestor khi khởi động tự **lấp
  khoảng trống** 72 giờ gần nhất từ Open-Meteo (ghi thẳng vào DB, không bật lại cảnh báo cũ):
  `INGEST_GAPFILL_HOURS`; chạy tay: `python scripts/fill_gaps.py --hours 168`.
- Bỏ phần Giả lập khỏi giao diện. Service `simulator` vẫn còn trong mã (profile `sim`, không tự chạy) vì số liệu
  đánh giá detector trực tuyến (tuần 9) được tạo bằng nó; tắt nếu đang chạy: `docker compose --profile sim rm -sf simulator`.

## Chạy tự động, dữ liệu luôn liền mạch

1. **Web chạy trong Docker:** service `web` (nginx + bản build) — mở **http://localhost:5080** bất cứ lúc nào, không cần
   `npm run dev` (vẫn dùng được `npm run dev` ở 5173 khi sửa giao diện). Đổi cổng: `WEB_PORT` trong `.env`.
2. **Docker tự bật cùng Windows:** Docker Desktop → Settings → General → bật *Start Docker Desktop when you sign in to
   your computer*. Các service có `restart: unless-stopped` nên tự chạy lại khi Docker bật (trừ khi bạn đã `docker
   compose down`/`stop` chúng).
3. **Tự lấp dữ liệu lúc máy tắt:** mỗi lần ingestor khởi động, nó tính khoảng từ số liệu mới nhất trong DB tới hiện tại
   (tối thiểu `INGEST_GAPFILL_HOURS` = 72 giờ, tối đa 92 ngày — giới hạn của Open-Meteo) và lấy lại số liệu theo giờ;
   sau đó cứ 6 giờ (`INGEST_GAPFILL_EVERY_S`) vá lại các lỗ nhỏ (mất mạng, API lỗi) trong 72 giờ gần nhất.

## Lệnh thường dùng

| Mục đích | Lệnh |
|---|---|
| Vào psql | `docker compose exec timescaledb psql -U rwav -d rwav` |
| Tạo lại topic | `docker compose run --rm kafka-init` |
| Xóa sạch dữ liệu và khởi tạo lại | `docker compose down -v; docker compose up -d` |
| Nạp lại `stations.csv` sau khi sửa | `docker compose exec timescaledb psql -U rwav -d rwav -f /docker-entrypoint-initdb.d/020_seed_stations.sql` |

Nếu có `make` (Git Bash hoặc WSL), bạn có thể dùng `make up`, `make smoke`, `make test`, `make psql`, `make reset`.

> Các file trong `db/migrations/` **chỉ tự chạy khi volume DB còn trống**. Khi sửa schema trong giai đoạn đầu, cách đơn giản nhất là `docker compose down -v` để khởi tạo lại.

## Cấu trúc hiện tại

```
RWAV/
├── docker-compose.yml           # kafka (KRaft) · kafka-init · kafka-ui · timescaledb · redis
├── .env.example
├── config/stations.csv          # 34 trung tâm tỉnh/thành (ĐVHC từ 7/2025) + 32 điểm lưới vùng thiên tai
├── config/hazard_rules.yaml · config/detectors.yaml   # ngưỡng cảnh báo (tuần 8) · detector + ensemble (tuần 9)
├── db/migrations/
│   ├── 010_schema.sql           # bảng, hypertable, nén dữ liệu
│   ├── 020_seed_stations.sql    # nạp stations.csv
│   └── 030_aggregates.sql       # obs_hourly, obs_daily (continuous aggregate, real-time)
├── libs/common/rwav_common/
│   ├── schemas.py               # Observation, AnomalyEvent, Alert, DeadLetter
│   ├── vn_aqi.py                # VN_AQI (QĐ 1459): sub-index, NowCast, mức & màu
│   ├── kafka.py                 # producer/consumer, send_model, send_to_dlq, trace_id
│   ├── openmeteo.py             # tham số API, tính trọng số, parse response
│   ├── ratelimit.py             # giới hạn tốc độ theo trọng số, có sổ ghi
│   ├── climatology.py           # thống kê theo (tháng, giờ VN)
│   ├── settings.py · logging.py · stations.py · topics.py
├── services/
│   ├── ingestor/                # Open-Meteo realtime -> raw.weather, raw.aqi
│   ├── qc_processor/            # 6 kiểm tra QC + VN_AQI NowCast -> clean.observations | dlq
│   ├── db_sink/                 # clean.observations -> observations (COPY + upsert)
│   ├── alert_manager/           # luật hazard + vòng đời cảnh báo -> topic alerts, Telegram (tuần 8)
│   ├── anomaly_processor/       # D1–D4, D6–D8 + ensemble -> topic anomalies (tuần 7, 9); evaluation.py: bơm nhãn, chỉ số
│   ├── ai/                      # tuần 10–11: tool cho LLM, Gemini (thường + SSE), hậu kiểm, Insight Card, chat, bản tin, chấm điểm
│   ├── insight_worker/          # tuần 10: alerts -> Insight Card -> bảng insights + WebSocket
│   ├── replayer/                # tuần 12: phát lại sự kiện lịch sử (ERA5 + CAMS) theo lệnh control
│   ├── api/                     # FastAPI: REST + WebSocket (cầu Kafka -> Redis), monitor.py: System Health + /metrics
│   └── simulator/               # dữ liệu giả lập theo climatology; scenarios.py bơm bất thường có nhãn (tuần 9)
├── web/                         # React + MapLibre (npm run dev -> http://localhost:5173)
├── monitoring/                  # tuần 12: prometheus.yml, Grafana provisioning + dashboard
├── docker/python-service.Dockerfile
├── scripts/
│   ├── kafka/create_topics.sh
│   ├── smoke_test.py
│   ├── backfill_history.py      # tải ERA5 + CAMS, resume được
│   ├── build_climatology.py
│   ├── load_insight_facts.py
│   ├── check_pipeline.py
│   ├── inject_faults.py         # bơm bản ghi lỗi để kiểm chứng QC
│   ├── evaluate_detectors.py    # tuần 9: so sánh detector trên ERA5/CAMS thật + nhãn bơm, xuất mô hình D7
│   ├── evaluate_online.py       # tuần 9: so nhãn simulator với sự kiện pipeline phát ra
│   ├── load_test.py             # tuần 13: load test pipeline + đo API
│   ├── db_migrate.py            # tuần 13: áp migration còn thiếu vào DB cũ
│   ├── try_insight.py           # tuần 10: sinh thử Insight Card
│   └── evaluate_ai.py           # tuần 11: chấm AI Analyst trên bộ câu hỏi
├── tests/unit/
├── tests/integration/           # tuần 13: chạy trên hệ thống thật (RWAV_INTEGRATION=1)
└── tests/ai_eval/questions.yaml # tuần 11: 43 câu hỏi đánh giá AI
```

## Quy ước đã chốt

- **Mã trạm:** `VN-<mã tỉnh>-<số>`. Trung tâm tỉnh dùng `001`, điểm lưới dùng `1xx` (ví dụ `VN-LC-101` là Sa Pa).
- **Tên biến** trong message theo Open-Meteo (`relative_humidity_2m`, `wind_direction_10m`, ...). `Observation.to_db_row()` tự chuyển sang tên cột trong DB.
- **Đơn vị:** °C, %, mm, km/h, độ, hPa, µg/m³.
- **Thời gian:** luôn lưu UTC. Datetime không có múi giờ sẽ bị từ chối. `obs_daily` chia ngày theo giờ Việt Nam.
- **Vùng:** 8 vùng dự báo (Tây Bắc Bộ, Đông Bắc Bộ, Đồng bằng Bắc Bộ, Bắc Trung Bộ, Trung Trung Bộ, Nam Trung Bộ, Tây Nguyên, Nam Bộ). Cảnh báo được gom theo vùng này.

### Thay đổi so với `RWAV.md`

- `anomaly_events` dùng khóa chính `(anomaly_id, event_time)`, vì hypertable bắt buộc khóa chứa cột thời gian.
- `climatology` có thêm cột `p01` (detector D3 cần cả p01 và p99).
- `observations` có thêm cột `qc_reasons`, còn `injected_anomalies` có thêm cột `scenario`.
- Thêm `hazard_type = "anomaly"` (cho cảnh báo kiểu "bất thường mạnh") và `anomaly_type = "stuck"`.

### Cần đối chiếu

Tọa độ trong `stations.csv` là tọa độ xấp xỉ của trung tâm hành chính. Sau khi sáp nhập, một số tỉnh đặt trung tâm ở thành phố cũ của tỉnh nhập vào, ví dụ Lào Cai đặt ở Yên Bái và Gia Lai đặt ở Quy Nhơn. Nên kiểm tra lại với Nghị quyết 202/2025/QH15 trước khi viết báo cáo.
