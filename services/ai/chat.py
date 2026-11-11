"""AI Analyst (tuần 11): hỏi đáp tiếng Việt trên dữ liệu live, trả lời từng đoạn (stream), mọi con số có bằng chứng.

  async for ev in chat_events(llm, registry, history, question):
      ...  # {"type": "tool_call" | "tool_result" | "text" | "verify" | "done" | "error", ...}

- LLM chỉ lấy số qua tool (services/ai/tools.py); lịch sử hội thoại chỉ giữ phần chữ của tối đa 8 lượt gần nhất.
- Hậu kiểm sau khi trả lời xong (không viết lại vì người dùng đã đọc): các số không khớp kết quả tool được báo
  trong sự kiện `verify` để giao diện gắn cảnh báo.
- explain_question(): dựng câu hỏi "Vì sao bất thường?" cho một sự kiện bất thường.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from services.ai.llm import LLM, LLMError, RateLimited, model_text, stream_agent, user
from services.ai.tools import METRICS, VN, ToolRegistry, r1, vn_time
from services.ai.verify import collect_allowed, verify_texts

CHAT_VERSION = "analyst-chat/v1"

SYSTEM_CHAT = """Bạn là AI Analyst của RWAV — hệ thống giám sát thời tiết và chất lượng không khí Việt Nam
theo thời gian thực (66 điểm đo: 34 trung tâm tỉnh/thành và các điểm vùng thiên tai;
8 vùng khí hậu: tbb Tây Bắc Bộ, dbb Đông Bắc Bộ, dbbb Đồng bằng Bắc Bộ, btb Bắc Trung Bộ, ttb Trung Trung Bộ,
ntb Nam Trung Bộ, tn Tây Nguyên, nb Nam Bộ).
Bây giờ là {now} (giờ Việt Nam). Nguồn dữ liệu đang xem: {source}.

Quy tắc:
1. Mọi con số phải lấy từ kết quả tool trong cuộc trò chuyện; không đoán, không dùng kiến thức nhớ sẵn cho số liệu.
   Cần số liệu thì gọi tool (có thể gọi nhiều tool một lượt). Không có dữ liệu thì nói rõ là chưa có.
2. Trả lời bằng tiếng Việt, ngắn gọn, đi thẳng vào câu hỏi; nêu thời điểm của số liệu; số kiểu Việt Nam (39,2 °C).
   Liệt kê nhiều nơi thì dùng gạch đầu dòng. Có thể dùng **in đậm** cho ý chính. Không dùng bảng markdown.
3. Giải thích nguyên nhân thì thận trọng ("có thể", "thường do"); ưu tiên phát hiện từ dữ liệu lịch sử
   (get_insight_facts) và so sánh với khí hậu nền (compare_to_baseline). Không bịa tên bão, đợt không khí lạnh...
4. Câu hỏi về tương lai: dùng get_forecast và nói rõ "theo dự báo của Open-Meteo".
5. Câu hỏi ngoài phạm vi thời tiết, khí hậu, không khí ở Việt Nam: lịch sự từ chối trong 1 câu, không gọi tool.
6. Không nhắc tên tool hay chi tiết kỹ thuật trừ khi được hỏi.
"""

EXPLAIN_TMPL = """Vì sao {metric_name} tại {station} lúc {time} được đánh dấu bất thường?
Thông tin sự kiện: loại {type_name}; giá trị {value} {unit}, mức kỳ vọng (khí hậu nền) {expected} {unit},
độ lệch z = {z}.
Hãy giải thích dễ hiểu: (1) giá trị đó khác mức bình thường bao nhiêu, (2) diễn biến các giờ trước và sau,
(3) các điểm lân cận có giống không (nếu là bất thường ở riêng một điểm thì có thể là lỗi đo),
(4) nguyên nhân có thể."""

TYPE_NAME = {"spike": "đột biến", "level_shift": "đổi mức", "drift": "trôi dần", "persistent": "kéo dài",
             "stuck": "kẹt số"}


def now_vn(t: datetime | None = None) -> str:
    return ((t or datetime.now(UTC)) + VN).strftime("%H:%M ngày %d/%m/%Y")


SOURCE_NOTE = {"replay": "replay — dữ liệu PHÁT LẠI một sự kiện lịch sử; 'bây giờ' là thời điểm đang phát tới",
               "simulator": "simulator — dữ liệu giả lập để thử hệ thống"}


def build_contents(history: list[dict], question: str, max_turns: int = 8) -> list[dict]:
    out = []
    for m in history[-max_turns:]:
        text = str(m.get("content") or "").strip()
        if not text:
            continue
        out.append(user(text) if m.get("role") == "user" else model_text(text))
    out.append(user(question.strip()))
    return out


def explain_question(an: dict, station_label: str) -> str:
    unit = METRICS.get(an["metric"], ("", "", "", ""))[3]
    t = an["event_time"]
    if isinstance(t, str):
        t = datetime.fromisoformat(t.replace("Z", "+00:00"))
    return EXPLAIN_TMPL.format(
        metric_name=METRICS.get(an["metric"], ("", "", "", "", an["metric"]))[4], station=station_label,
        time=vn_time(t), type_name=TYPE_NAME.get(an.get("anomaly_type") or "", an.get("anomaly_type") or ""),
        value=_vn(r1(an.get("value"))), expected=_vn(r1(an.get("expected"))), z=_vn(r1(an.get("deviation"), 2)),
        unit=unit)


def _vn(x: Any) -> str:
    return "–" if x is None else str(x).replace(".", ",")


async def chat_events(llm: LLM, reg: ToolRegistry, history: list[dict], question: str,
                      max_rounds: int = 4) -> AsyncIterator[dict]:
    clock = await reg.clock() if hasattr(reg, "clock") else None
    system = SYSTEM_CHAT.format(now=now_vn(clock), source=SOURCE_NOTE.get(reg.default_source, reg.default_source))
    contents = build_contents(history, question)
    reg.log.clear()
    final: dict = {}
    try:
        async for ev in stream_agent(llm, system, contents, reg, max_rounds=max_rounds):
            if ev["type"] == "final":
                final = ev
            else:
                yield ev
    except RateLimited as e:
        yield {"type": "error", "message": f"AI tạm hết lượt miễn phí, thử lại sau ít phút. ({e})"}
        return
    except LLMError as e:
        yield {"type": "error", "message": f"Không gọi được AI: {e}"}
        return
    text = final.get("text", "")
    allowed = collect_allowed([e["result"] for e in reg.log] + [m.get("content", "") for m in history]
                              + [question, system])
    if not text.strip():                    # model không viết gì (hiếm) -> vẫn trả một câu cho người dùng
        text = "Xin lỗi, tôi chưa tổng hợp được câu trả lời từ dữ liệu. Bạn thử hỏi lại cụ thể hơn nhé."
        yield {"type": "text", "text": text}
    v = verify_texts([text], allowed, derived=True)
    yield {"type": "verify", "ok": v.ok, "checked": v.checked, "unmatched": v.unmatched}
    yield {"type": "done", "model": llm.model, "prompt_version": CHAT_VERSION, "usage": final.get("usage", {}),
           "requests": final.get("requests", 0), "latency_ms": final.get("latency_ms", 0),
           "tools": [c["tool"] for c in final.get("tool_calls", [])]}
