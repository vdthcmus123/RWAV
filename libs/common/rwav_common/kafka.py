"""Tiện ích Kafka dùng chung (aiokafka).

Nguyên tắc (mục 6.3):
- Producer bật idempotence, acks=all.
- Consumer tắt auto-commit; service tự commit sau khi xử lý xong.
- Message lỗi parse/validate -> topic dlq qua `send_to_dlq`.
- `trace_id` đi theo header Kafka để lần vết một bản ghi xuyên pipeline.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import TYPE_CHECKING

from rwav_common.schemas import DeadLetter, _Message
from rwav_common.settings import get_settings
from rwav_common.topics import Topic

if TYPE_CHECKING:  # tránh bắt buộc cài aiokafka khi chỉ dùng schema
    from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
    from aiokafka.structs import ConsumerRecord

TRACE_HEADER = "trace_id"


def new_trace_id() -> str:
    return uuid.uuid4().hex


def headers_with_trace(trace_id: str | None) -> list[tuple[str, bytes]]:
    return [(TRACE_HEADER, (trace_id or new_trace_id()).encode())]


def trace_id_of(record: ConsumerRecord) -> str | None:
    for key, value in record.headers or ():
        if key == TRACE_HEADER and value is not None:
            return value.decode()
    return None


async def create_producer(**overrides) -> AIOKafkaProducer:
    from aiokafka import AIOKafkaProducer

    settings = get_settings()
    config = dict(
        bootstrap_servers=settings.kafka_bootstrap,
        client_id=settings.service_name,
        enable_idempotence=True,
        acks="all",
        linger_ms=20,
    )
    config.update(overrides)
    producer = AIOKafkaProducer(**config)
    await producer.start()
    return producer


async def create_consumer(
    topics: Iterable[str | Topic],
    group_id: str,
    **overrides,
) -> AIOKafkaConsumer:
    from aiokafka import AIOKafkaConsumer

    settings = get_settings()
    config = dict(
        bootstrap_servers=settings.kafka_bootstrap,
        client_id=settings.service_name,
        group_id=group_id,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        max_poll_records=500,
    )
    config.update(overrides)
    consumer = AIOKafkaConsumer(*[str(t) for t in topics], **config)
    await consumer.start()
    return consumer


async def send_model(
    producer: AIOKafkaProducer,
    topic: str | Topic,
    message: _Message,
    key: str | None,
    trace_id: str | None = None,
) -> None:
    """Gửi một message Pydantic (key nên là station_id để giữ thứ tự theo trạm)."""
    trace = trace_id or getattr(message, "trace_id", None)
    await producer.send(
        str(topic),
        value=message.to_bytes(),
        key=key.encode() if key else None,
        headers=headers_with_trace(trace),
    )


async def send_to_dlq(
    producer: AIOKafkaProducer,
    record: ConsumerRecord,
    error: Exception | str,
    stage: str,
) -> None:
    raw = record.value if isinstance(record.value, (bytes, bytearray)) else bytes(str(record.value), "utf-8")
    dead = DeadLetter(
        original_topic=record.topic,
        partition=record.partition,
        offset=record.offset,
        error=f"{type(error).__name__}: {error}" if isinstance(error, Exception) else error,
        stage=stage,
        payload=raw.decode("utf-8", errors="replace"),
    )
    await producer.send(
        str(Topic.DLQ),
        value=dead.to_bytes(),
        key=record.key,
        headers=headers_with_trace(trace_id_of(record)),
    )
