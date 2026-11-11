"""Chấm điểm AI Analyst trên bộ câu hỏi tests/ai_eval/questions.yaml (tuần 11; dùng bởi scripts/evaluate_ai.py).

Mỗi câu được chấm 3 tiêu chí độc lập:
  - tool_ok:   agent gọi đúng loại tool (ít nhất một tool trong danh sách chấp nhận; câu ngoài phạm vi: không gọi tool)
  - answer_ok: câu trả lời chứa đáp án tham chiếu (số hoặc tên) / cụm mong đợi / lời từ chối;
               None = câu không có đáp án để chấm (VD chưa có dữ liệu)
  - verified:  hậu kiểm số liệu đạt (mọi số trong câu trả lời có trong kết quả tool)
Câu "đạt" khi cả ba không sai (answer_ok None được coi là không sai).
"""

from __future__ import annotations

import re
import statistics
from dataclasses import asdict, dataclass, field
from typing import Any

from services.ai.tools import fold
from services.ai.verify import extract_numbers

REFUSE_HINTS = ("ngoai pham vi", "chi ho tro", "chi tra loi", "khong ho tro", "xin loi", "khong the tra loi",
                "khong thuoc", "chi co the", "nam ngoai", "khong co du lieu ve", "chi theo doi", "chi giam sat",
                "rat tiec", "khong the giup", "chuyen trach", "chuyen ve", "chuyen giam sat")
NONE_HINTS = ("khong co", "chua co", "khong ghi nhan", "chua ghi nhan", "khong phat hien")


def get_path(obj: Any, path: str | None) -> Any:
    """Lấy giá trị theo đường dẫn 'a.0.b'; thiếu khóa/chỉ số -> None."""
    if not path:
        return obj
    for k in path.split("."):
        if isinstance(obj, list):
            if not k.isdigit() or int(k) >= len(obj):
                return None
            obj = obj[int(k)]
        elif isinstance(obj, dict):
            obj = obj.get(k)
        else:
            return None
    return obj


def contains_number(text: str, value: float, tol: float = 0.0) -> bool:
    """Câu trả lời có nhắc số `value` không (làm tròn theo số chữ số đã viết, hoặc lệch ≤ tol)."""
    for n in extract_numbers(text):
        for v in (n.value, abs(n.value)):
            if round(value, n.decimals) == round(v, n.decimals) or abs(v - value) <= tol:
                return True
    if value == 0:
        return any(h in fold(text) for h in NONE_HINTS)
    return False


def clean_name(s: str) -> str:
    return re.sub(r"\s*\((?:VN|vn)-[^)]*\)\s*$", "", s).strip()


def contains_name(text: str, name: str) -> bool:
    n = fold(clean_name(name))
    t = fold(text)
    if n in t:
        return True
    alt = n.replace("tp. ", "").replace("tp ", "")          # "TP. Hồ Chí Minh" ~ "Hồ Chí Minh"
    return bool(alt) and alt in t


def is_refusal(text: str) -> bool:
    t = fold(text)
    return any(h in t for h in REFUSE_HINTS)


@dataclass
class Graded:
    id: str
    cat: str
    question: str
    answer: str
    tools_used: list[str]
    ref: Any = None
    tool_ok: bool = False
    answer_ok: bool | None = None
    verified: bool = True
    unmatched: list[str] = field(default_factory=list)
    passed: bool = False
    latency_ms: int = 0
    requests: int = 0
    tokens: int = 0
    error: str | None = None

    def to_json(self) -> dict:
        return asdict(self)


def grade(q: dict, answer: str, tools_used: list[str], ref: Any, verify: dict | None) -> Graded:
    g = Graded(q["id"], q.get("cat", ""), q["q"], answer, tools_used, ref)
    want = q.get("tools") or []
    if q.get("refuse"):
        g.tool_ok = not tools_used
        g.answer_ok = is_refusal(answer)
        g.verified = True
    else:
        g.tool_ok = any(t in tools_used for t in want) if want else True
        checks: list[bool] = []
        if isinstance(ref, bool):
            pass
        elif isinstance(ref, (int, float)):
            checks.append(contains_number(answer, float(ref), float(q.get("tol", 0))))
        elif isinstance(ref, str) and ref.strip():
            checks.append(contains_name(answer, ref))
        if q.get("expect_any"):
            checks.append(any(fold(x) in fold(answer) for x in q["expect_any"]))
        g.answer_ok = all(checks) if checks else None
        g.verified = bool((verify or {}).get("ok", True))
        g.unmatched = list((verify or {}).get("unmatched", []))
    g.passed = g.tool_ok and g.answer_ok is not False and g.verified and bool(answer.strip())
    return g


def _rate(xs: list[bool]) -> float | None:
    return round(100 * sum(xs) / len(xs), 1) if xs else None


def summarize(items: list[Graded]) -> dict:
    done = [g for g in items if not g.error]
    lat = [g.latency_ms for g in done if g.latency_ms]
    def block(gs: list[Graded]) -> dict:
        return {"n": len(gs), "pass_pct": _rate([g.passed for g in gs]),
                "tool_pct": _rate([g.tool_ok for g in gs]),
                "answer_pct": _rate([bool(g.answer_ok) for g in gs if g.answer_ok is not None]),
                "answer_n": sum(g.answer_ok is not None for g in gs),
                "verified_pct": _rate([g.verified for g in gs])}
    cats: dict[str, list[Graded]] = {}
    for g in done:
        cats.setdefault(g.cat, []).append(g)
    return {
        **block(done), "errors": len(items) - len(done),
        "latency_ms": {"mean": round(statistics.mean(lat)) if lat else None,
                       "p50": round(statistics.median(lat)) if lat else None,
                       "p95": round(sorted(lat)[max(0, int(0.95 * len(lat)) - 1)]) if lat else None},
        "tokens_mean": round(statistics.mean([g.tokens for g in done])) if done else None,
        "requests_total": sum(g.requests for g in done),
        "by_cat": {c: block(gs) for c, gs in sorted(cats.items())},
    }
