"""Gửi thông báo cảnh báo ra Telegram (tuỳ chọn).

Bật bằng biến môi trường:
  TELEGRAM_BOT_TOKEN   token của bot (tạo bằng @BotFather)
  TELEGRAM_CHAT_ID     id cuộc trò chuyện / nhóm nhận tin (nhiều id cách nhau bởi dấu phẩy)
  TELEGRAM_SOURCES     nguồn được gửi (mặc định open_meteo — không gửi dữ liệu giả lập/phát lại)
  TELEGRAM_MIN_SEVERITY  mức thấp nhất được gửi (mặc định low)
Không có token thì chỉ ghi log, không lỗi.
"""

from __future__ import annotations

import logging
import os

from services.alert_manager.engine import SEVERITY_ORDER, Notice

log = logging.getLogger("alert-manager.notify")

ICON = {"info": "ℹ️", "low": "🟡", "medium": "🟠", "high": "🔴", "extreme": "🟣"}
REASON = {"open": "CẢNH BÁO MỚI", "escalated": "LEO THANG", "resolved": "KẾT THÚC"}


def format_message(n: Notice, region_name: str) -> str:
    a = n.alert
    icon = "✅" if n.reason == "resolved" else ICON.get(a.severity, "⚠️")
    when = (a.updated_at.replace(microsecond=0)).strftime("%H:%M %d/%m UTC")
    lines = [f"{icon} <b>{REASON[n.reason]}: {a.title}</b>", f"Vùng: {region_name} · mức {a.severity}",
             a.summary, f"Điểm: {len(a.station_ids)} · cập nhật {when}"]
    if a.source != "open_meteo":
        lines.append(f"(nguồn: {a.source})")
    return "\n".join(lines)


class TelegramNotifier:
    def __init__(self) -> None:
        self.token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        self.chats = [c.strip() for c in os.environ.get("TELEGRAM_CHAT_ID", "").split(",") if c.strip()]
        self.sources = {s.strip() for s in os.environ.get("TELEGRAM_SOURCES", "open_meteo").split(",") if s.strip()}
        self.min_sev = SEVERITY_ORDER.index(os.environ.get("TELEGRAM_MIN_SEVERITY", "low"))
        self.enabled = bool(self.token and self.chats)
        self._client = None

    def wants(self, n: Notice) -> bool:
        return n.alert.source in self.sources and SEVERITY_ORDER.index(n.alert.severity) >= self.min_sev

    async def send(self, n: Notice, region_name: str) -> None:
        text = format_message(n, region_name)
        if not self.enabled or not self.wants(n):
            log.info("Thông báo (không gửi Telegram): %s", text.replace("\n", " | "))
            return
        import httpx

        if self._client is None:
            self._client = httpx.AsyncClient(timeout=10)
        for chat in self.chats:
            try:
                r = await self._client.post(f"https://api.telegram.org/bot{self.token}/sendMessage",
                                            json={"chat_id": chat, "text": text, "parse_mode": "HTML"})
                if r.status_code != 200:
                    log.warning("Telegram trả %s: %s", r.status_code, r.text[:200])
            except Exception as e:  # noqa: BLE001 — lỗi mạng không được làm dừng alert-manager
                log.warning("Không gửi được Telegram: %s", e)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
