"""Hậu kiểm số liệu (mục 10.5): mọi con số trong Insight Card phải có trong kết quả tool.

- Tách số kiểu Việt Nam ("39,2", "1.234", "-3,5") và cả kiểu Anh ("39.2") khỏi văn bản.
- Bỏ qua: giờ (14:00), ngày (12/06, 12/06/2024), khoảng giờ (11:00–16:00), năm 1900–2100, tên riêng có số
  (PM2.5, PM10, VN-HN-001, D7, CO2), số nguyên ≤ 12 không kèm đơn vị đo (thường là "3 điểm", tháng...) và khoảng
  thời gian ≤ 72 ("24 giờ qua", "3 ngày").
- Tập số hợp lệ = mọi số (kể cả trong chuỗi) của kết quả tool và ngữ cảnh. Một số trong thẻ khớp nếu bằng một số
  hợp lệ (hoặc trị tuyệt đối của nó) sau khi làm tròn tới đúng số chữ số thập phân thẻ đã viết.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

UNITS = ("°c", "°", "%", "mm", "km/h", "m/s", "µg", "ug", "hpa", "aqi", "độ")
_SKIP = [
    r"\b\d{1,2}:\d{2}(?:\s*[–\-]\s*\d{1,2}:\d{2})?",           # giờ, khoảng giờ
    r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?",                          # ngày
    r"\b(?:19|20)\d{2}\b",                                       # năm
    r"\bPM\s?2[.,]5\b|\bPM\s?10\b|\bCO2\b|\bO3\b|\bNO2\b|\bSO2\b",
    r"\bVN-[A-Z]+-\d+\b",
    r"\b[Dd][1-8]\b",
    r"\bp\d{1,2}\b|phân vị (?:thứ )?\d{1,2}\b",                     # p95, p99, "phân vị 50"
    r"\bz\s*[=≈]\s*",                                             # giữ số sau z nhưng bỏ chữ
]
_SKIP_RE = re.compile("|".join(_SKIP))
_NUM_RE = re.compile(r"(?<![\w])[-−]?\d{1,3}(?:\.\d{3})+(?:,\d+)?(?![\d])|(?<![\w])[-−]?\d+(?:[.,]\d+)?(?![\d])")


DURATION = ("giờ", "ngày", "tuần", "tháng", "năm", "phút", "h ")


@dataclass
class Number:
    text: str
    value: float
    decimals: int
    unit: bool
    duration: bool = False


def parse_number(tok: str) -> tuple[float, int]:
    t = tok.replace("−", "-")
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+(,\d+)?", t):        # 1.234,5 kiểu Việt
        t = t.replace(".", "")
    if "," in t:
        ip, fp = t.split(",", 1)
        return float(f"{ip}.{fp}"), len(fp)
    if "." in t:
        return float(t), len(t.split(".", 1)[1])
    return float(t), 0


def extract_numbers(text: str) -> list[Number]:
    clean = _SKIP_RE.sub(" ", text)
    out = []
    for m in _NUM_RE.finditer(clean):
        tok = m.group(0)
        try:
            v, d = parse_number(tok)
        except ValueError:
            continue
        tail = clean[m.end():m.end() + 8].strip().lower()
        out.append(Number(tok, v, d, tail.startswith(UNITS), tail.startswith(DURATION)))
    return out


def collect_allowed(objs: Iterable[Any]) -> set[float]:
    """Mọi số trong các kết quả tool (số thật và số nằm trong chuỗi)."""
    vals: set[float] = set()

    def walk(o: Any) -> None:
        if isinstance(o, bool) or o is None:
            return
        if isinstance(o, (int, float)):
            vals.add(float(o))
        elif isinstance(o, str):
            for n in extract_numbers(o):
                vals.add(n.value)
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                walk(v)

    for o in objs:
        walk(o)
    return vals


@dataclass
class VerifyResult:
    ok: bool
    checked: int
    unmatched: list[str] = field(default_factory=list)


def matches(n: Number, allowed: set[float]) -> bool:
    """Khớp nếu một số hợp lệ (hoặc trị tuyệt đối), làm tròn tới số chữ số thẻ đã viết, bằng số trong thẻ
    (VD 39,24 -> "39,2" hoặc "39"; 6,12 -> "6,1")."""
    for b in allowed:
        for cand in (b, abs(b)):
            if round(cand, n.decimals) == round(n.value, n.decimals):
                return True
    return False


def verify_texts(texts: Iterable[str], allowed: set[float], derived: bool = False) -> VerifyResult:
    """derived=True (chat): một số chưa khớp vẫn hợp lệ nếu là hiệu của hai số đã khớp trong CÙNG đoạn văn
    (VD "Hà Nội 18,1 °C, TP.HCM 25,5 °C, chênh 7,4 °C") — chỉ xét số đã nằm trong câu trả lời nên không nới lỏng
    quá mức."""
    checked, bad = 0, []
    for t in texts:
        ok_vals: list[float] = []
        pending: list[Number] = []
        for n in extract_numbers(t or ""):
            if n.decimals == 0 and not n.unit and (abs(n.value) <= 12 or (n.duration and abs(n.value) <= 72)):
                continue
            checked += 1
            if matches(n, allowed):
                ok_vals.append(n.value)
            else:
                pending.append(n)
        diffs = {abs(a - b) for i, a in enumerate(ok_vals) for b in ok_vals[i + 1:]} if derived else set()
        bad += [n.text for n in pending if not matches(n, diffs)]
    return VerifyResult(ok=not bad, checked=checked, unmatched=sorted(set(bad), key=bad.index))
