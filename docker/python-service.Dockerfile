# Image dùng chung cho các service Python của RWAV (ingestor, qc-processor, db-sink, simulator, replayer, api...)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app \
    RWAV_STATIONS_CSV=/app/config/stations.csv \
    RWAV_DATA_DIR=/app/data \
    TZ=UTC

WORKDIR /app

# Cài thư viện trước (tận dụng cache khi chỉ sửa code service)
COPY libs/common/pyproject.toml libs/common/pyproject.toml
COPY libs/common/rwav_common libs/common/rwav_common
RUN pip install "./libs/common[db]" "httpx>=0.27" "numpy>=1.26" \
    "fastapi>=0.115,<1" "uvicorn[standard]>=0.30" "redis>=5.0.1" "pyyaml>=6" "pyarrow>=15"

COPY config config
COPY services services

# Chạy bằng user thường
RUN useradd --create-home --uid 1000 rwav && mkdir -p /app/data && chown -R rwav /app/data
USER rwav
