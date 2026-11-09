# RWAV

Giám sát thời tiết và chất lượng không khí thời gian thực tại Việt Nam. Bản kế hoạch đầy đủ nằm ở `RWAV.md`.

## Tiến độ

| Giai đoạn | Trạng thái |
|---|---|
| **Tuần 1:** hạ tầng Docker, schema DB, danh sách điểm, `libs/common` | ✅ xong (cần chạy `smoke_test` trên máy) |
| Tuần 2: backfill ERA5 1995–2024 + climatology | ⏭ tiếp theo |
| Tuần 3: EDA + `insight_facts` | |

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
├── db/migrations/
│   ├── 010_schema.sql           # bảng, hypertable, nén dữ liệu
│   ├── 020_seed_stations.sql    # nạp stations.csv
│   └── 030_aggregates.sql       # obs_hourly, obs_daily (continuous aggregate, real-time)
├── libs/common/rwav_common/
│   ├── schemas.py               # Observation, AnomalyEvent, Alert, DeadLetter
│   ├── kafka.py                 # producer/consumer, send_model, send_to_dlq, trace_id
│   ├── settings.py · logging.py · stations.py · topics.py
├── scripts/
│   ├── kafka/create_topics.sh
│   └── smoke_test.py
└── tests/unit/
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
