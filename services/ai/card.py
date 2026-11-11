"""Sinh Insight Card cho một cảnh báo (mục 10.3): thu thập ngữ cảnh bằng tool -> LLM viết -> hậu kiểm số liệu.

Luồng generate_card():
  1. Gọi các tool cố định (chi tiết cảnh báo, so với khí hậu nền, chuỗi 72 giờ, phát hiện EDA, sự kiện tương tự).
     Mọi lần gọi được ghi lại làm bằng chứng (evidence).
  2. Có LLM: gửi ngữ cảnh + khuyến cáo tham khảo; LLM có thể gọi thêm tool (tối đa 2 vòng); đọc JSON trả về.
  3. Hậu kiểm: mọi con số trong thẻ phải có trong kết quả tool. Sai -> yêu cầu viết lại 1 lần; vẫn sai, LLM lỗi
     hoặc hết hạn mức -> thẻ theo mẫu (template) dựng thẳng từ số liệu, luôn đúng số.
  4. Không có LLM (chưa đặt GEMINI_API_KEY) -> thẻ theo mẫu.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from services.ai.llm import LLM, LLMError, RateLimited, add_usage, run_agent, user
from services.ai.prompts import (
    CARD_FIELDS,
    FIX_NUMBERS,
    GUIDANCE,
    IMPACT,
    PROMPT_VERSION,
    SYSTEM_CARD,
    USER_CARD,
)
from services.ai.tools import HAZARD_METRIC, HAZARD_NAME, METRICS, REGION_NAME, ToolRegistry, dumps
from services.ai.verify import collect_allowed, verify_texts

TEMPLATE_VERSION = "insight-card/template-v1"
EXTRA_TOOLS = ["get_timeseries", "compare_to_baseline", "get_current_conditions", "top_extremes", "get_anomalies",
               "get_insight_facts"]


@dataclass
class CardResult:
    content: dict
    evidence: list[dict]
    model: str
    prompt_version: str
    mode: str                       # "llm" | "template"
    verified: bool
    issues: list[str] = field(default_factory=list)
    fallback_reason: str | None = None
    usage: dict = field(default_factory=dict)
    requests: int = 0
    latency_ms: int = 0

    def meta(self) -> dict:
        return {"mode": self.mode, "verified": self.verified, "issues": self.issues,
                "fallback_reason": self.fallback_reason, "usage": self.usage, "requests": self.requests,
                "latency_ms": self.latency_ms}


def fmt(v: Any, nd: int = 1) -> str:
    """Số kiểu Việt Nam: 39,2 · 1.234 · bỏ ,0 cuối."""
    if v is None:
        return "–"
    x = round(float(v), nd)
    s = f"{x:,.{nd}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    if nd and s.endswith("," + "0" * nd):
        s = s[: -(nd + 1)]
    return s


# ---------------------------------------------------------------- ngữ cảnh
async def gather_context(reg: ToolRegistry, alert_id: str) -> dict:
    detail = await reg.call("get_alert_detail", {"alert_id": alert_id})
    if "error" in detail:
        return {"alert": detail}
    hz = detail["hazard_type"]
    peak = (detail.get("peak_station") or "")
    m = re.search(r"\((VN-[A-Z]+-\d+)\)", peak)
    sid = m.group(1) if m else None
    if sid is None and detail.get("stations"):
        m = re.search(r"\((VN-[A-Z]+-\d+)\)", detail["stations"][0]["station"])
        sid = m.group(1) if m else None
    ctx: dict[str, Any] = {"alert": detail}
    if sid is None:
        return ctx
    metric = HAZARD_METRIC.get(hz, "temperature_2m")
    if hz == "anomaly":
        an = await reg.call("get_anomalies", {"station": sid, "hours": 72})
        if an.get("events"):
            metric = an["events"][0]["metric"]
        ctx["anomalies"] = an
    if hz != "heavy_rain":
        ctx["baseline"] = await reg.call("compare_to_baseline", {
            "station": sid, "metric": metric, "period": "24h" if hz == "cold" else "now"})
    ctx["series"] = await reg.call("get_timeseries", {
        "station": sid, "metric": metric, "hours": 168 if hz == "heavy_rain" else 72,
        "bucket": "day" if hz == "heavy_rain" else "hour"})
    ctx["facts"] = await reg.call("get_insight_facts", {"scope": sid, "hazard_type": hz})
    ctx["similar"] = await reg.call("find_similar_events", {"hazard_type": hz, "station": sid})
    ctx["metric"] = metric
    return ctx


def prompt_context(ctx: dict) -> str:
    """Ngữ cảnh gọn cho LLM: bỏ mảng điểm dài, bỏ cảnh báo hiện tại khỏi danh sách tương tự."""
    c = json.loads(dumps(ctx))
    if isinstance(c.get("series"), dict):
        c["series"].pop("points", None)
    aid = (c.get("alert") or {}).get("alert_id")
    if isinstance(c.get("similar"), dict):
        c["similar"]["events"] = [e for e in c["similar"].get("events", []) if e.get("alert_id") != aid][:5]
        c["similar"]["count"] = len(c["similar"]["events"])
    return json.dumps(c, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- thẻ theo mẫu
def template_card(ctx: dict) -> dict:
    a = ctx.get("alert") or {}
    hz = a.get("hazard_type", "anomaly")
    region = a.get("region") or ""
    title = f"{a.get('title') or HAZARD_NAME.get(hz, 'Cảnh báo').capitalize()} tại {region}".strip()
    unit = a.get("unit") or ""
    metric = ctx.get("metric") or HAZARD_METRIC.get(hz, "temperature_2m")
    mname = METRICS.get(metric, ("", "", "", "", metric))[4]
    n = a.get("n_stations") or 0
    peak = a.get("peak_station") or "điểm đo"
    status_word = "đã kết thúc" if a.get("status") == "resolved" else "đang diễn ra"
    peak_val = f"{fmt(a.get('peak_value'))} {unit}".strip()
    tail = f"tại {peak}; {n} điểm trong vùng {region} bị ảnh hưởng, cảnh báo {status_word}."
    if hz == "air_quality":
        what = f"Chỉ số VN_AQI cao nhất {fmt(a.get('peak_value'), 0)} {tail}"
    elif hz == "cold":
        what = f"Nhiệt độ trung bình 24 giờ thấp nhất {peak_val} {tail}"
    elif hz == "heavy_rain":
        what = f"Lượng mưa 24 giờ cao nhất {peak_val} {tail}"
    else:
        what = f"{mname.capitalize()} cao nhất {peak_val} {tail}"
    b = ctx.get("baseline") or {}
    if b.get("baseline_mean") is not None and b.get("diff") is not None:
        word = "cao hơn" if b["diff"] >= 0 else "thấp hơn"
        u = b.get("unit", "")
        band = str(b.get("band", "")).split(": ", 1)[-1]
        place = str(b.get("station", "")).split(" (")[0]
        if b.get("hour") is not None:
            head = f"Lúc {b.get('time')}, {mname} tại {place} là {fmt(b.get('value'))} {u}"
            when = f"cùng giờ tháng {b.get('month')}"
        else:
            head = f"Trung bình 24 giờ qua, {mname} tại {place} là {fmt(b.get('value'))} {u}"
            when = f"tháng {b.get('month')}"
        context = (f"{head}, {word} mức trung bình nhiều năm {when} ({fmt(b['baseline_mean'])} {u}) khoảng "
                   f"{fmt(abs(b['diff']))} {u}; mức này {band} so với cùng thời điểm các năm.")
    else:
        s = ctx.get("series") or {}
        context = (f"Trong {s.get('hours')} giờ qua, {mname} dao động từ {fmt(s.get('min'))} đến {fmt(s.get('max'))} "
                   f"{s.get('unit', '')}." if s.get("n") else "Chưa có đủ số liệu khí hậu nền để so sánh.")
    sim = [e for e in (ctx.get("similar") or {}).get("events", []) if e.get("alert_id") != a.get("alert_id")]
    if sim:
        context += (f" Hệ thống đã ghi nhận {len(sim)} cảnh báo cùng loại trước đó, "
                    f"gần nhất bắt đầu {sim[0].get('started')}.")
    facts = (ctx.get("facts") or {}).get("facts") or []
    why = (f"Theo phân tích dữ liệu lịch sử: {facts[0]['statement']}" if facts else
           "Chưa có phát hiện lịch sử phù hợp; cần thêm thời gian theo dõi để đánh giá nguyên nhân.")
    z = b.get("z")
    conf = "low" if not b.get("baseline_mean") and hz != "heavy_rain" else \
        "high" if (a.get("severity") in ("high", "extreme") or (z is not None and abs(z) >= 2)) else "medium"
    return {"title": title, "what": what, "context": context, "why": why, "impact": IMPACT.get(hz, ""),
            "recommendation": GUIDANCE.get(hz, ""), "confidence": conf,
            "fact_ids": [facts[0]["fact_id"]] if facts else []}


# ---------------------------------------------------------------- đọc JSON của LLM
def parse_card(text: str) -> dict | None:
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        d = json.loads(t[i:j + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(d, dict) or any(not isinstance(d.get(k), str) or not d.get(k).strip() for k in CARD_FIELDS):
        return None
    out = {k: d[k].strip()[:600] for k in CARD_FIELDS}
    out["confidence"] = d.get("confidence") if d.get("confidence") in ("low", "medium", "high") else "medium"
    ids = d.get("fact_ids") or []
    out["fact_ids"] = [int(x) for x in ids if isinstance(x, (int, float)) or (isinstance(x, str) and x.isdigit())][:5]
    return out


def evidence_of(reg: ToolRegistry) -> list[dict]:
    return [{"tool": e["tool"], "args": e["args"], "result": e["result"]} for e in reg.log]


# ---------------------------------------------------------------- sinh thẻ
async def generate_card(reg: ToolRegistry, alert_id: str, llm: LLM | None, max_rounds: int = 2,
                        fix_attempts: int = 1) -> CardResult:
    reg.log.clear()
    ctx = await gather_context(reg, alert_id)
    if "error" in (ctx.get("alert") or {}):
        raise ValueError(ctx["alert"]["error"])
    hz = ctx["alert"]["hazard_type"]

    def fallback(reason: str | None, issues: list[str] | None = None, usage=None, requests=0, latency=0):
        card = template_card(ctx)
        allowed = collect_allowed(e["result"] for e in reg.log)
        v = verify_texts([card[k] for k in CARD_FIELDS], allowed)
        return CardResult(card, evidence_of(reg), "template", TEMPLATE_VERSION, "template", v.ok,
                          issues or v.unmatched, reason, usage or {}, requests, latency)

    if llm is None:
        return fallback("chưa cấu hình GEMINI_API_KEY")
    contents = [user(USER_CARD.format(context=prompt_context(ctx), guidance=GUIDANCE.get(hz, ""),
                                      impact=IMPACT.get(hz, "")))]
    usage: dict = {}
    requests = latency = 0
    issues: list[str] = []
    try:
        for attempt in range(fix_attempts + 1):
            res = await run_agent(llm, SYSTEM_CARD, contents, reg, EXTRA_TOOLS,
                                  max_rounds=max_rounds if attempt == 0 else 0)
            usage, requests, latency = add_usage(usage, res.usage), requests + res.requests, latency + res.latency_ms
            card = parse_card(res.text)
            if card is None:
                issues = ["LLM không trả JSON hợp lệ"]
                contents = res.contents + [user("Trả lời lại đúng một JSON object theo yêu cầu.")]
                continue
            allowed = collect_allowed([e["result"] for e in reg.log] + [GUIDANCE.get(hz, ""), IMPACT.get(hz, "")])
            v = verify_texts([card[k] for k in CARD_FIELDS], allowed)
            if v.ok:
                return CardResult(card, evidence_of(reg), llm.model, PROMPT_VERSION, "llm", True, [], None,
                                  usage, requests, latency)
            issues = v.unmatched
            contents = res.contents + [user(FIX_NUMBERS.format(bad=", ".join(v.unmatched)))]
    except RateLimited as e:
        return fallback(f"LLM hết hạn mức: {e}", usage=usage, requests=requests, latency=latency)
    except LLMError as e:
        return fallback(f"LLM lỗi: {e}", usage=usage, requests=requests, latency=latency)
    return fallback("hậu kiểm số liệu không đạt sau khi yêu cầu viết lại", issues, usage, requests, latency)


__all__ = ["CardResult", "REGION_NAME", "fmt", "gather_context", "generate_card", "parse_card", "template_card"]
