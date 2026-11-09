import json

import pytest
from rwav_common.ratelimit import BudgetExhausted, WeightedRateLimiter


class FakeClock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def make(tmp_path=None, **kw):
    clock = FakeClock()
    lim = WeightedRateLimiter(
        [(60, 100), (3600, 300), (86400, 500)],
        ledger_path=(tmp_path / "usage.json") if tmp_path else None,
        clock=clock, sleep=clock.sleep, **kw,
    )
    return lim, clock


def test_no_wait_under_limit():
    lim, clock = make()
    t0 = clock.t
    for _ in range(5):
        lim.acquire(18)
    assert clock.t == t0
    assert lim.used(60) == 90


def test_minute_window_sleeps():
    waits = []
    lim, clock = make(on_wait=lambda d, s: waits.append(s))
    t0 = clock.t
    for _ in range(6):
        lim.acquire(18)  # lượt thứ 6 làm vượt 100/phút
    assert clock.t >= t0 + 60
    assert waits and waits[0].startswith("100/60")


def test_daily_budget_raises_with_resume_time():
    lim, clock = make()
    for _ in range(10):
        lim.acquire(50)  # tổng 500 = hạn mức ngày (có ngủ qua các cửa sổ phút/giờ)
    with pytest.raises(BudgetExhausted) as e:
        lim.acquire(1)
    assert e.value.resume_at > clock.t


def test_ledger_persists_between_runs(tmp_path):
    lim, clock = make(tmp_path)
    lim.acquire(40)
    data = json.loads((tmp_path / "usage.json").read_text())
    assert len(data["events"]) == 1
    lim2 = WeightedRateLimiter([(60, 100), (86400, 500)], ledger_path=tmp_path / "usage.json", clock=clock)
    assert lim2.used(86400) == 40


def test_old_events_pruned(tmp_path):
    lim, clock = make(tmp_path)
    lim.acquire(40)
    clock.t += 86401
    lim.acquire(1)
    assert lim.used(86400) == 1


def test_single_request_bigger_than_budget():
    lim, _ = make()
    with pytest.raises(ValueError):
        lim.acquire(501)
