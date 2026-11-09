"""Logging có cấu trúc (JSON, một dòng mỗi bản ghi) cho mọi service."""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime

from rwav_common.settings import get_settings

_RESERVED = set(vars(logging.makeLogRecord({})))


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        # các trường bổ sung: log.info("...", extra={"station_id": ..., "trace_id": ...})
        for key, value in vars(record).items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(service: str | None = None, level: str | None = None) -> logging.Logger:
    settings = get_settings()
    service = service or settings.service_name
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel((level or settings.log_level).upper())
    logging.getLogger("aiokafka").setLevel(logging.WARNING)
    return logging.getLogger(service)
