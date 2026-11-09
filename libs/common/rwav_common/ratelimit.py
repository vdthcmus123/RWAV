"""Bộ giới hạn tốc độ theo trọng số, nhiều cửa sổ trượt, có sổ ghi lưu ra file.

Dùng cho API có hạn mức kiểu "600/phút, 5.000/giờ, 10.000/ngày" (Open-Meteo free).
Sổ ghi (ledger) giúp các lần chạy script nối tiếp nhau trong cùng ngày vẫn tính chung hạn mức.

- Cửa sổ ngắn (phút/giờ) đầy  -> ngủ cho tới khi đủ chỗ.
- Cửa sổ dài nhất (ngày) đầy -> ném `BudgetExhausted` kèm thời điểm có thể chạy tiếp.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path


class BudgetExhausted(RuntimeError):
    def __init__(self, resume_at: float, used: float, limit: float) -> None:
        when = datetime.fromtimestamp(resume_at, UTC).astimezone()
        super().__init__(
            f"Đã dùng {used:.0f}/{limit:.0f} lượt trong 24h. Có thể chạy tiếp sau {when:%Y-%m-%d %H:%M}."
        )
        self.resume_at = resume_at


class WeightedRateLimiter:
    def __init__(
        self,
        windows: Sequence[tuple[float, float]],  # [(giây, hạn mức trọng số), ...]
        ledger_path: str | Path | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        on_wait: Callable[[float, str], None] | None = None,
    ) -> None:
        self.windows = sorted(windows)
        self.ledger_path = Path(ledger_path) if ledger_path else None
        self.clock = clock
        self.sleep = sleep
        self.on_wait = on_wait
        self.events: list[tuple[float, float]] = []
        self._load()

    # ----------------------------------------------------------------- ledger
    def _load(self) -> None:
        if self.ledger_path and self.ledger_path.exists():
            raw = json.loads(self.ledger_path.read_text(encoding="utf-8"))
            self.events = [(float(t), float(w)) for t, w in raw.get("events", [])]
        self._prune()

    def _save(self) -> None:
        if not self.ledger_path:
            return
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ledger_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"events": self.events}), encoding="utf-8")
        tmp.replace(self.ledger_path)

    def _prune(self) -> None:
        horizon = self.clock() - self.windows[-1][0]
        self.events = [e for e in self.events if e[0] > horizon]

    # ----------------------------------------------------------------- query
    def used(self, window_seconds: float) -> float:
        start = self.clock() - window_seconds
        return sum(w for t, w in self.events if t > start)

    def _free_at(self, window_seconds: float, limit: float, weight: float) -> float:
        """Thời điểm sớm nhất cửa sổ đủ chỗ cho `weight`."""
        now = self.clock()
        in_window = sorted(e for e in self.events if e[0] > now - window_seconds)
        excess = sum(w for _, w in in_window) + weight - limit
        if excess <= 0:
            return now
        freed = 0.0
        for t, w in in_window:
            freed += w
            if freed >= excess:
                return t + window_seconds
        return now + window_seconds

    # ----------------------------------------------------------------- main
    def acquire(self, weight: float) -> None:
        longest_s, longest_limit = self.windows[-1]
        if weight > longest_limit:
            raise ValueError(f"Một request ({weight:.1f}) vượt hạn mức dài nhất ({longest_limit})")
        while True:
            self._prune()
            free_long = self._free_at(longest_s, longest_limit, weight)
            if free_long > self.clock():
                raise BudgetExhausted(free_long, self.used(longest_s), longest_limit)
            wait_until, scope = self.clock(), ""
            for seconds, limit in self.windows[:-1]:
                t = self._free_at(seconds, limit, weight)
                if t > wait_until:
                    wait_until, scope = t, f"{limit:.0f}/{seconds:.0f}s"
            delay = wait_until - self.clock()
            if delay <= 0:
                break
            if self.on_wait:
                self.on_wait(delay, scope)
            self.sleep(delay + 0.5)
        self.events.append((self.clock(), weight))
        self._save()

    def penalize(self, weight: float) -> None:
        """Ghi thêm trọng số (VD khi server báo 429 dù sổ ghi chưa đầy -> ước tính đang thấp)."""
        self.events.append((self.clock(), weight))
        self._save()
