"""Đọc config/detectors.yaml -> Config của AnomalyEngine (biến môi trường ANOMALY_* vẫn ghi đè được)."""

from __future__ import annotations

import os
from dataclasses import fields, replace
from datetime import timedelta
from pathlib import Path
from typing import Any

from services.anomaly_processor.detectors import Config
from services.anomaly_processor.ml import D4Config, EnsembleConfig, HSTConfig

REPO = Path(__file__).resolve().parents[2]
DEFAULT_PATH = REPO / "config" / "detectors.yaml"


def _pick(cls, d: dict[str, Any] | None):
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in (d or {}).items() if k in names}


def config_from_dict(d: dict[str, Any]) -> tuple[Config, Path | None]:
    st = d.get("statistical") or {}
    ens = _pick(EnsembleConfig, d.get("ensemble"))
    if "weights" in ens:
        ens["weights"] = {str(k): float(v) for k, v in ens["weights"].items()}
    cfg = Config(
        z_threshold=float(st.get("z_threshold", 3.0)),
        z_strong=float(st.get("z_strong", 4.0)),
        persist_z=float(st.get("persist_z", 2.0)),
        persist_hours=int(st.get("persist_hours", 6)),
        min_samples=int(st.get("min_samples", 20)),
        cooldown=timedelta(minutes=float(st.get("cooldown_minutes", 60))),
        mode=str(d.get("mode", "rules")),
        d4=D4Config(**_pick(D4Config, d.get("d4"))),
        hst=HSTConfig(**_pick(HSTConfig, d.get("d6"))),
        ensemble=EnsembleConfig(**ens),
    )
    model = (d.get("d7") or {}).get("model_path")
    path = None
    if model:
        path = Path(model)
        if not path.is_absolute():
            path = REPO / path
    return cfg, path


def load_config(path: str | Path | None = None) -> tuple[Config, Path | None]:
    import yaml

    p = Path(path or os.environ.get("ANOMALY_DETECTORS_PATH") or DEFAULT_PATH)
    data = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    cfg, model = config_from_dict(data or {})
    e = os.environ.get
    over: dict[str, Any] = {}
    for env, key, typ in (("ANOMALY_Z", "z_threshold", float), ("ANOMALY_Z_STRONG", "z_strong", float),
                          ("ANOMALY_PERSIST_Z", "persist_z", float), ("ANOMALY_PERSIST_HOURS", "persist_hours", int),
                          ("ANOMALY_MIN_SAMPLES", "min_samples", int), ("ANOMALY_MODE", "mode", str)):
        if e(env):
            over[key] = typ(e(env))
    if e("ANOMALY_COOLDOWN_MIN"):
        over["cooldown"] = timedelta(minutes=float(e("ANOMALY_COOLDOWN_MIN")))
    if e("ANOMALY_IFOREST_PATH"):
        model = Path(e("ANOMALY_IFOREST_PATH"))
    return replace(cfg, **over), model
