"""Tên topic Kafka (khớp với scripts/kafka/create_topics.sh)."""

from enum import StrEnum


class Topic(StrEnum):
    RAW_WEATHER = "raw.weather"
    RAW_AQI = "raw.aqi"
    CLEAN_OBSERVATIONS = "clean.observations"
    ANOMALIES = "anomalies"
    ALERTS = "alerts"
    DLQ = "dlq"
    CONTROL = "control"
