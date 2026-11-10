"""Tuần 9: D4, D6, D7 (chấm online), ensemble, bơm nhãn, chỉ số đánh giá, simulator có nhãn, cấu hình."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from rwav_common.schemas import Observation
from services.anomaly_processor.detectors import AnomalyEngine, Climatology, ClimStats, Config
from services.anomaly_processor.evaluation import (
    InjectConfig,
    ensemble_vector,
    inject,
    score_series,
    summarize,
)
from services.anomaly_processor.ml import (
    FEATURES,
    D4Config,
    D4State,
    EnsembleConfig,
    FeatureBuilder,
    HalfSpaceTrees,
    HSTConfig,
    IForestScorer,
    d4_update,
    ensemble_decide,
    nearest_neighbors,
)

T0 = datetime(2024, 3, 1, tzinfo=UTC)


# ---------------------------------------------------------------- đặc trưng
def test_features_lags_and_neighbors():
    fb = FeatureBuilder({"A": ["B"]})
    fb.build("s", "B", "t", T0, 1.0)
    for h in range(25):
        x = fb.build("s", "A", "t", T0 + timedelta(hours=h), float(h))
    assert x.shape == (len(FEATURES),)
    z, dz1, dz3, dz24, dnb = x
    assert (z, dz1, dz3, dz24) == (24.0, 1.0, 3.0, 24.0)
    assert dnb == 0.0                                  # lân cận B quá cũ (> 90 phút) -> trung tính
    fb.build("s", "B", "t", T0 + timedelta(hours=24, minutes=30), 2.0)
    x = fb.build("s", "A", "t", T0 + timedelta(hours=25), 5.0)
    assert x[4] == pytest.approx(3.0)


def test_nearest_neighbors_radius():
    nb = nearest_neighbors({"HN": (21.03, 105.85), "HP": (20.86, 106.68), "HCM": (10.78, 106.70)}, k=5)
    assert nb["HN"] == ["HP"] and nb["HCM"] == []


# ---------------------------------------------------------------- D4
def _d4_run(series, cfg=None):
    cfg = cfg or D4Config()
    st = D4State()
    return [d4_update(st, T0 + timedelta(hours=i), z, cfg) for i, z in enumerate(series)]


def test_d4_quiet_on_noise_and_detects_level_shift():
    rng = np.random.default_rng(0)
    noise = list(rng.normal(0, 0.7, 400))
    scores = _d4_run(noise)
    assert max(s for s in scores if s is not None) < 1.0
    shifted = noise[:200] + [z + 3.0 for z in noise[200:240]]
    s2 = _d4_run(shifted)
    first = next(i for i, s in enumerate(s2) if s is not None and s >= 1.0)
    assert 200 <= first <= 204


def test_d4_detects_slow_drift_below_z_threshold():
    rng = np.random.default_rng(1)
    base = list(rng.normal(0, 0.5, 200))
    drift = [z + 2.5 * i / 48 for i, z in enumerate(rng.normal(0, 0.5, 48))]   # chưa bao giờ vượt |z| 3
    s = _d4_run(base + drift)
    assert any(x is not None and x >= 1.0 for x in s[200:])


def test_d4_resets_after_gap_and_time_scaled():
    st = D4State()
    cfg = D4Config(warmup_h=0)
    assert d4_update(st, T0, 0.0, cfg) is None
    assert d4_update(st, T0 + timedelta(hours=1), 0.0, cfg) is not None
    assert d4_update(st, T0 + timedelta(hours=10), 5.0, cfg) is None            # khoảng trống > 6 giờ
    # dữ liệu 10 giây: CUSUM tăng theo giờ thực, 6 bản ghi trong 1 phút không đủ báo động
    st = D4State()
    for i in range(48):
        d4_update(st, T0 + timedelta(hours=i), 0.0, cfg)
    t = T0 + timedelta(hours=47)
    out = [d4_update(st, t + timedelta(seconds=10 * k), 4.0, cfg) for k in range(1, 7)]
    assert st.pos < cfg.cusum_h and out[-1] is not None


# ---------------------------------------------------------------- D6
def test_hst_scores_outliers_higher():
    rng = np.random.default_rng(2)
    hst = HalfSpaceTrees(len(FEATURES), HSTConfig(window=200))
    for x in rng.normal(0, 1, (400, len(FEATURES))):
        hst.score_learn(x)
    normal = [hst.score_learn(x) for x in rng.normal(0, 1, (50, len(FEATURES)))]
    odd = [hst.score_learn(np.array([7.0, 6.0, 6.0, 6.0, 7.0])) for _ in range(3)]
    assert np.mean(odd) > np.percentile(normal, 95)
    assert all(0.0 <= s <= 1.0 for s in normal + odd)


def test_hst_warmup_and_reproducible():
    a, b = HalfSpaceTrees(5, HSTConfig(window=10)), HalfSpaceTrees(5, HSTConfig(window=10))
    xs = np.random.default_rng(3).normal(size=(30, 5))
    sa = [a.score_learn(x) for x in xs]
    sb = [b.score_learn(x) for x in xs]
    assert sa[:10] == [None] * 10 and sa == sb


# ---------------------------------------------------------------- D7 (chấm online khớp scikit-learn)
def test_iforest_numpy_scorer_matches_sklearn():
    pytest.importorskip("sklearn")
    from services.anomaly_processor.evaluation import IForestDetector

    rng = np.random.default_rng(4)
    X = rng.normal(size=(3000, 9))
    det = IForestDetector(n_estimators=50)
    det.fit("temperature_2m", X)
    sc = IForestScorer(det.export())
    T = rng.normal(size=(100, 9))
    T[:5] += 6
    raw_sk = -det.models["temperature_2m"].score_samples(T)
    raw_np = np.array([sc.raw("temperature_2m", x) for x in T])
    assert np.allclose(raw_sk, raw_np)
    s = [sc.score("temperature_2m", x) for x in T]
    assert min(s[:5]) > 0.99 and np.median(s[5:]) < 0.9


# ---------------------------------------------------------------- ensemble
def test_ensemble_decide_votes_and_strong():
    cfg = EnsembleConfig(weights={"d2": 1.0, "d3": 0.5, "d6": 0.5}, vote=2.0)
    assert not ensemble_decide({"d2": True, "d3": True}, False, cfg)        # 1,5 phiếu
    assert ensemble_decide({"d2": True, "d3": True, "d6": True}, False, cfg)
    assert ensemble_decide({}, True, cfg)


def _clim(mean=25.0, std=2.0):
    t = {}
    for m in range(1, 13):
        for h in range(24):
            t[("VN-HN-001", "temperature_2m", m, h)] = ClimStats(mean, std, mean - 5, mean, mean + 5, 900)
    return Climatology(t)


def test_engine_records_ml_scores_and_drift_type():
    cfg = Config(mode="ensemble", ensemble=EnsembleConfig(weights={"d4": 2.0}, vote=2.0, d4_threshold=1.0))
    eng = AnomalyEngine(_clim(), cfg, record=True)
    events = []
    for i in range(120):
        z = 0.0 if i < 72 else min(2.8, (i - 72) * 0.12)          # trôi dần, |z| < 3
        obs = Observation(station_id="VN-HN-001", source="replay", event_time=T0 + timedelta(hours=i), lat=21.0,
                          lon=105.8,
                          metrics={"temperature_2m": 25.0 + 2.0 * z})
        events += eng.process(obs)
        d = eng.details[0]
        assert d.features is not None and d.metric == "temperature_2m"
    assert any(e.anomaly_type == "drift" for e in events)
    assert all("d4_score" in e.detectors for e in events)


def test_ensemble_vector_matches_engine_rule():
    import pandas as pd

    df = pd.DataFrame({"z": [3.5, 1.0, 4.5, 0.2], "d1": [None, None, None, 1.1], "d3": [0.2, None, 0.1, None],
                       "d4": [0.0, 1.6, 0.0, 0.0], "d6": [0.5, 0.1, 0.0, 0.0], "persist_h": [0, 7, 0, 0],
                       "both": [True, True, False, True]})
    p = {"z_thr": 3.0, "z_strong": 4.0, "d4_strong": 2.0, "d6_strong": 0.6, "d7_strong": 0.9995,
         "persist_h": 6, "ens_d4_thr": 1.5, "ens_d6_thr": 0.4, "ens_d7_thr": 0.99, "vote": 2.0, "d8_strong": False,
         "weights": {"d1": 1.0, "d2": 1.0, "d3": 0.5, "d4": 0.5, "d6": 0.5, "d7": 1.5, "d8": 0.5}}
    # d2+d3+d6 = 2 · d4+d8 = 1 · biến lệch phải |z| 4,5 không tự đủ, d2+d3 = 1,5 · D1 luôn đủ
    assert ensemble_vector(df, p).tolist() == [True, False, False, True]


# ---------------------------------------------------------------- bơm nhãn và chấm điểm
def test_inject_labels_and_magnitudes():
    rng = np.random.default_rng(5)
    n = 24 * 120
    x = np.full(n, 20.0)
    sig = np.full(n, 2.0)
    out, labs = inject(x, sig, "both", "temperature_2m", rng, InjectConfig(every_days=10))
    assert labs and all(lab["start"] >= 14 * 24 for lab in labs)
    for lab in labs:
        seg = out[lab["start"]:lab["end"] + 1]
        if lab["type"] == "spike":
            assert abs(seg[0] - 20) >= 8 - 1e-9
        elif lab["type"] == "stuck":
            assert np.all(seg == seg[0])
    starts = [lab["start"] for lab in labs]
    assert all(b - a >= 72 for a, b in zip(starts, starts[1:], strict=False))
    _, high = inject(x, sig, "high", "pm2_5", np.random.default_rng(6), InjectConfig(every_days=5))
    assert all(lab["magnitude"] >= 0 for lab in high)


def test_score_series_event_and_point_metrics():
    n = 100
    valid = np.ones(n, dtype=bool)
    labels = [{"type": "level_shift", "start": 10, "end": 19}, {"type": "spike", "start": 50, "end": 50}]
    f = np.zeros(n, dtype=bool)
    f[12:15] = True            # phát hiện nhãn 1 sau 2 giờ
    f[80] = True               # báo động giả
    r = score_series(f, labels, valid)
    assert r["ev_tp"] == 1 and r["ev_n"] == 2 and r["false_alarms"] == 1 and r["alarms"] == 2
    assert r["tp"] == 3 and r["fp"] == 1 and r["fn"] == 8 and r["delays"] == [2.0]
    s = summarize([r], station_days=1.0)
    assert s["event_recall"] == 0.5 and s["event_precision"] == 0.5 and s["fp_per_station_day"] == 1.0
    assert s["recall_by_type"]["level_shift"] == 1.0 and s["recall_by_type"]["spike"] == 0.0


# ---------------------------------------------------------------- simulator có nhãn
def test_simulator_injector_applies_labels():
    from rwav_common.stations import load_stations
    from services.simulator.model import Simulator
    from services.simulator.scenarios import Injector

    stations = load_stations()[:5]
    inj = Injector([s.station_id for s in stations], rate_per_hour=120, interval_s=60, seed=1)
    sim = Simulator(stations, interval_s=60, seed=1, injector=inj)
    for i in range(120):
        sim.step(T0 + timedelta(minutes=i))
    labs = inj.take_created()
    assert labs and {lab.anomaly_type for lab in labs} <= {"spike", "level_shift", "drift", "stuck", "persistent"}
    assert all(lab.applied >= 1 for lab in labs if lab.start <= T0 + timedelta(minutes=119))
    assert inj.take_created() == []


# ---------------------------------------------------------------- cấu hình
def test_detector_config_yaml_loads(monkeypatch):
    pytest.importorskip("yaml")
    from services.anomaly_processor.settings import load_config

    monkeypatch.delenv("ANOMALY_MODE", raising=False)
    cfg, model = load_config()
    assert cfg.mode in ("rules", "ensemble")
    assert set(cfg.ensemble.weights) >= {"d2", "d4", "d6", "d7"}
    assert model is not None and model.name == "iforest.npz"
    monkeypatch.setenv("ANOMALY_MODE", "rules")
    assert load_config()[0].mode == "rules"
