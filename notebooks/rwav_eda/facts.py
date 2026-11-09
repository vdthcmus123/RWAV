"""Sổ ghi phát hiện EDA -> bảng `insight_facts` (AI dùng làm ngữ cảnh diễn giải).

Mỗi fact là một câu tiếng Việt sinh từ số liệu vừa tính (không viết tay con số),
kèm `metrics` để hậu kiểm và `topic`/`scope` để tool `get_insight_facts` truy vấn.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from rwav_eda.data import DATA

FACTS_DIR = DATA / "insight_facts"
TOPICS = {"seasonality", "diurnal", "spatial", "trend", "extreme", "correlation", "hazard", "event",
          "variability", "method", "data_quality"}


def _clean(v):
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    if isinstance(v, (np.floating, float)):
        return None if np.isnan(v) else round(float(v), 4)
    if isinstance(v, np.integer):
        return int(v)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


@dataclass
class Fact:
    topic: str
    scope: str           # 'national' | region_code | station_id
    statement: str
    metrics: dict = field(default_factory=dict)
    source_notebook: str = ""


class FactBook:
    def __init__(self, notebook: str, period: str | None = None) -> None:
        self.notebook = notebook
        self.period = period  # giai đoạn dữ liệu, VD "1995–2024": ghi vào metrics của mọi fact
        self.facts: list[Fact] = []

    def add(self, topic: str, scope: str, statement: str, **metrics) -> Fact:
        if topic not in TOPICS:
            raise ValueError(f"topic không hợp lệ: {topic} (chọn trong {sorted(TOPICS)})")
        if self.period and "period" not in metrics:
            metrics["period"] = self.period
        fact = Fact(topic, scope, statement, _clean(metrics), self.notebook)
        # thay fact trùng câu (khi chạy lại cell)
        self.facts = [f for f in self.facts if f.statement != statement]
        self.facts.append(fact)
        return fact

    def table(self):
        import pandas as pd

        return pd.DataFrame([asdict(f) for f in self.facts])[["topic", "scope", "statement"]]

    def save(self) -> Path:
        FACTS_DIR.mkdir(parents=True, exist_ok=True)
        path = FACTS_DIR / f"{self.notebook}.json"
        payload = {
            "source_notebook": self.notebook,
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "period": self.period,
            "facts": [asdict(f) for f in self.facts],
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Đã lưu {len(self.facts)} fact -> {path}")
        return path
