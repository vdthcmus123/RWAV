"""Cấu hình đọc từ biến môi trường (xem .env.example).

Mặc định trỏ tới hạ tầng chạy bằng docker compose và client chạy trên máy host.
Service chạy trong container sẽ đặt KAFKA_BOOTSTRAP=kafka:9092, POSTGRES_HOST=timescaledb...
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    service_name: str = field(default_factory=lambda: _env("SERVICE_NAME", "rwav"))
    log_level: str = field(default_factory=lambda: _env("LOG_LEVEL", "INFO"))

    kafka_bootstrap: str = field(default_factory=lambda: _env("KAFKA_BOOTSTRAP", "localhost:29092"))

    postgres_host: str = field(default_factory=lambda: _env("POSTGRES_HOST", "localhost"))
    postgres_port: int = field(default_factory=lambda: int(_env("POSTGRES_PORT", "5432")))
    postgres_db: str = field(default_factory=lambda: _env("POSTGRES_DB", "rwav"))
    postgres_user: str = field(default_factory=lambda: _env("POSTGRES_USER", "rwav"))
    postgres_password: str = field(default_factory=lambda: _env("POSTGRES_PASSWORD", "rwav"))

    redis_url: str = field(default_factory=lambda: _env("REDIS_URL", "redis://localhost:6379/0"))

    @property
    def database_url(self) -> str:
        return (
            f"postgresql://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
