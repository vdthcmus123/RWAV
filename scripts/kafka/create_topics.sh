#!/bin/bash
# Tạo các topic của RWAV (thiết kế mục 6.1). Idempotent: chạy lại không lỗi.
set -euo pipefail

BOOTSTRAP="${BOOTSTRAP:-kafka:9092}"
KT=/opt/kafka/bin/kafka-topics.sh

DAY=86400000

# name | partitions | config
TOPICS=(
  "raw.weather|6|retention.ms=$((3*DAY))"
  "raw.aqi|6|retention.ms=$((3*DAY))"
  "clean.observations|6|retention.ms=$((7*DAY))"
  "anomalies|3|retention.ms=$((30*DAY))"
  "alerts|3|cleanup.policy=compact,delete --config retention.ms=$((30*DAY))"
  "dlq|1|retention.ms=$((14*DAY))"
  "control|1|retention.ms=$((1*DAY))"
)

for spec in "${TOPICS[@]}"; do
  IFS='|' read -r name parts cfg <<< "$spec"
  echo ">> $name (partitions=$parts)"
  # shellcheck disable=SC2086
  $KT --bootstrap-server "$BOOTSTRAP" --create --if-not-exists \
      --topic "$name" --partitions "$parts" --replication-factor 1 \
      --config $cfg
done

echo "== Danh sách topic =="
$KT --bootstrap-server "$BOOTSTRAP" --list
