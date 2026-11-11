"""Quyết định khi nào sinh Insight Card (logic thuần, test được).

- Chỉ cảnh báo `open`/`escalated` của các nguồn được bật (mặc định open_meteo, replay).
- Một thẻ cho mỗi (cảnh báo, mức): mở mới -> 1 thẻ; leo thang lên mức cao hơn -> thẻ mới; cập nhật danh sách điểm
  cùng mức -> không sinh lại (đã có thẻ cho mức đó).
- Gom (debounce): đợi DEBOUNCE giây sau tin đầu tiên để alert-manager kịp leo thang trong cùng đợt và db-sink kịp
  ghi bảng alerts; trong lúc chờ chỉ giữ trạng thái mới nhất.
- Hạn mức LLM: tối đa N thẻ dùng LLM mỗi giờ và M lượt gọi mỗi ngày; vượt -> thẻ theo mẫu (không tốn lượt).
  Gemini báo 429 -> tạm nghỉ LLM một khoảng.
- Yêu cầu tạo lại từ giao diện (topic control) -> sinh ngay, bỏ qua kiểm tra trùng.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

SEV_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "extreme": 4}


@dataclass
class Pending:
    alert_id: str
    source: str
    severity: str
    status: str
    due: datetime
    forced: bool = False
    tries: int = 0


@dataclass
class Scheduler:
    sources: set[str]
    debounce: timedelta = timedelta(seconds=60)
    max_cards_per_hour: int = 15
    max_requests_per_day: int = 300
    pending: dict[str, Pending] = field(default_factory=dict)
    done: dict[str, str] = field(default_factory=dict)          # alert_id -> mức cao nhất đã có thẻ
    llm_cards: deque = field(default_factory=deque)             # thời điểm các thẻ dùng LLM
    llm_requests: deque = field(default_factory=deque)          # (thời điểm, số lượt)
    llm_paused_until: datetime | None = None

    def offer(self, alert: dict, now: datetime) -> bool:
        """Nhận trạng thái cảnh báo mới; True nếu đưa vào hàng chờ."""
        aid = str(alert["alert_id"])
        if alert.get("source") not in self.sources:
            return False
        if alert.get("status") not in ("open", "escalated"):
            self.pending.pop(aid, None)
            return False
        sev = alert.get("severity", "low")
        have = self.done.get(aid)
        if have is not None and SEV_RANK.get(sev, 0) <= SEV_RANK.get(have, 0):
            return False
        p = self.pending.get(aid)
        if p is None:
            self.pending[aid] = Pending(aid, alert["source"], sev, alert["status"], now + self.debounce)
        else:
            p.severity, p.status = sev, alert["status"]
        return True

    def force(self, alert_id: str, source: str, now: datetime) -> None:
        self.pending[alert_id] = Pending(alert_id, source, "", "", now, forced=True)

    def due(self, now: datetime) -> list[Pending]:
        out = [p for p in self.pending.values() if p.due <= now]
        out.sort(key=lambda p: (not p.forced, p.due))
        return out

    def finish(self, p: Pending, severity: str) -> None:
        self.pending.pop(p.alert_id, None)
        old = self.done.get(p.alert_id)
        if old is None or SEV_RANK.get(severity, 0) > SEV_RANK.get(old, 0):
            self.done[p.alert_id] = severity

    def retry_later(self, p: Pending, now: datetime, delay: timedelta = timedelta(seconds=30)) -> bool:
        p.tries += 1
        if p.tries > 10:
            self.pending.pop(p.alert_id, None)
            return False
        p.due = now + delay
        return True

    # ------------------------------------------------------------ hạn mức LLM
    def _trim(self, now: datetime) -> None:
        while self.llm_cards and self.llm_cards[0] < now - timedelta(hours=1):
            self.llm_cards.popleft()
        while self.llm_requests and self.llm_requests[0][0] < now - timedelta(days=1):
            self.llm_requests.popleft()

    def llm_allowed(self, now: datetime) -> tuple[bool, str | None]:
        self._trim(now)
        if self.llm_paused_until and now < self.llm_paused_until:
            return False, f"LLM tạm nghỉ tới {self.llm_paused_until:%H:%M} UTC (hết hạn mức phía Gemini)"
        if len(self.llm_cards) >= self.max_cards_per_hour:
            return False, f"đã dùng LLM cho {self.max_cards_per_hour} thẻ trong 1 giờ qua"
        if sum(n for _, n in self.llm_requests) >= self.max_requests_per_day:
            return False, f"đã dùng {self.max_requests_per_day} lượt gọi LLM trong 24 giờ qua"
        return True, None

    def record_llm(self, now: datetime, requests: int) -> None:
        self.llm_cards.append(now)
        self.llm_requests.append((now, requests))

    def pause_llm(self, now: datetime, seconds: float | None) -> None:
        self.llm_paused_until = now + timedelta(seconds=seconds or 600)
