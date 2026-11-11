"""Tuần 10: hậu kiểm số liệu, kết nối Gemini (dựng request/đọc response), vòng gọi tool, sinh thẻ, lịch sinh thẻ."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest

from rwav_common.stations import load_stations
from services.ai.card import fmt, generate_card, parse_card, template_card
from services.ai.llm import GeminiClient, LLMError, MockLLM, RateLimited, parse_response, run_agent, user
from services.ai.tools import ToolRegistry, fold, vn_time
from services.ai.verify import collect_allowed, extract_numbers, verify_texts
from services.insight_worker.scheduler import Scheduler

AID = "11111111-2222-3333-4444-555555555555"


# ---------------------------------------------------------------- hậu kiểm
def test_extract_numbers_vietnamese_and_skips():
    nums = extract_numbers("Nhiệt độ 39,2 °C lúc 14:00 ngày 12/06/2024, PM2.5 đạt 1.234 µg/m³ tại VN-HN-001; "
                           "z = 3,4; p99")
    assert [(n.text, n.value, n.decimals) for n in nums] == [("39,2", 39.2, 1), ("1.234", 1234.0, 0), ("3,4", 3.4, 1)]
    assert nums[0].unit and nums[1].unit


def test_verify_rounding_and_small_ints():
    allowed = collect_allowed([{"value": 39.24, "diff": -6.12, "s": "thuộc 1% cao nhất"}])
    ok = verify_texts(["Đạt 39,2 °C, thấp hơn 6,1 °C; 3 điểm bị ảnh hưởng; thuộc 1% cao nhất", "khoảng 39 °C"], allowed)
    assert ok.ok and ok.checked == 4
    bad = verify_texts(["Đạt 40,5 °C và 6,3 °C"], allowed)
    assert not bad.ok and bad.unmatched == ["40,5", "6,3"]
    assert not verify_texts(["7 °C"], allowed).ok          # số nguyên nhỏ có đơn vị vẫn phải khớp


# ---------------------------------------------------------------- Gemini
def test_gemini_body_and_parse_keeps_thought_signature():
    c = GeminiClient(api_key="k", model="gemini-x")
    b = c.body("sys", [user("hi")], [{"name": "t", "description": "d", "parameters": {"type": "object"}}], True)
    assert b["systemInstruction"]["parts"][0]["text"] == "sys"
    assert b["tools"][0]["functionDeclarations"][0]["name"] == "t"
    assert "responseMimeType" not in b["generationConfig"]           # không bật JSON khi có tool
    assert c.body("s", [], None, True)["generationConfig"]["responseMimeType"] == "application/json"
    data = {"candidates": [{"content": {"role": "model", "parts": [
        {"functionCall": {"name": "get_alert_detail", "args": {"alert_id": AID}}, "thoughtSignature": "SIG"}]},
        "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5,
                                                    "totalTokenCount": 15}}
    r = parse_response(data)
    assert r.calls == [{"name": "get_alert_detail", "args": {"alert_id": AID}}]
    assert r.content["parts"][0]["thoughtSignature"] == "SIG" and r.usage["total_tokens"] == 15
    with pytest.raises(LLMError):
        parse_response({"promptFeedback": {"blockReason": "SAFETY"}})


def test_from_env(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert GeminiClient.from_env() is None
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    assert GeminiClient.from_env().model == "gemini-3.8-flash"


# ---------------------------------------------------------------- registry giả (không cần DB)
DETAIL = {"alert_id": AID, "title": "Nắng nóng đặc biệt gay gắt", "hazard_type": "heat", "severity": "high",
          "status": "escalated", "region": "Đồng bằng Bắc Bộ", "n_stations": 3, "peak_value": 39.6,
          "peak_station": "Hà Nội (VN-HN-001)", "started": "16:00 11/11", "updated": "21:00 11/11", "resolved": None,
          "source": "open_meteo", "unit": "°C", "stations": [{"station": "Hà Nội (VN-HN-001)", "current": 30.5}]}
BASE = {"station": "Hà Nội (VN-HN-001)", "metric": "temperature_2m", "unit": "°C", "period": "giá trị mới nhất",
        "time": "14:00 11/06", "value": 39.6, "month": 6, "hour": 14, "baseline_mean": 33.5, "baseline_std": 1.8,
        "diff": 6.1, "z": 3.39, "band": "trên p99: thuộc 1% cao nhất", "p99": 38.4}


class FakeRegistry(ToolRegistry):
    def __init__(self, results: dict):
        super().__init__(db=None, stations=load_stations())
        self.results = results

    async def call(self, name, args=None):
        r = self.results.get(name, {"error": "không có"})
        self.log.append({"tool": name, "args": dict(args or {}), "result": r})
        return r


def fake_reg() -> FakeRegistry:
    return FakeRegistry({
        "get_alert_detail": DETAIL, "compare_to_baseline": BASE,
        "get_timeseries": {"station": "Hà Nội (VN-HN-001)", "n": 72, "min": 27.1, "max": 39.6, "hours": 72,
                           "unit": "°C"},
        "get_insight_facts": {"facts": [{"fact_id": 12, "topic": "hazard", "scope": "dbbb",
                                         "statement": "Đồng bằng Bắc Bộ: trung bình 18 ngày/năm có Tmax ≥ 35°C."}]},
        "find_similar_events": {"events": [], "count": 0},
        "top_extremes": {"items": [{"station": "Hà Nội (VN-HN-001)", "value": 39.6}]},
    })


GOOD = {"title": "Nắng nóng đặc biệt gay gắt tại Hà Nội", "what": "Nhiệt độ đạt 39,6 °C lúc 14:00 tại Hà Nội.",
        "context": "Cao hơn trung bình nhiều năm cùng giờ tháng 6 khoảng 6,1 °C, thuộc 1% cao nhất.",
        "why": "Có thể do nắng mạnh kéo dài; vùng này trung bình 18 ngày/năm có Tmax ≥ 35°C.",
        "impact": "Nguy cơ say nắng.", "recommendation": "Hạn chế ra ngoài 11:00–16:00.", "confidence": "high",
        "fact_ids": [12]}


def run(coro):
    return asyncio.run(coro)


def test_generate_card_llm_with_tool_call_and_verification():
    llm = MockLLM([{"call": "top_extremes", "args": {"metric": "temperature_2m"}}, json.dumps(GOOD)])
    reg = fake_reg()
    res = run(generate_card(reg, AID, llm))
    assert res.mode == "llm" and res.verified and res.content["fact_ids"] == [12]
    assert res.requests == 2 and res.prompt_version.startswith("insight-card/")
    assert [e["tool"] for e in res.evidence][-1] == "top_extremes"
    # lượt 2 phải gửi lại nguyên content của model (có thoughtSignature) và functionResponse
    sent = llm.seen[1]["contents"]
    assert sent[1]["parts"][0]["thoughtSignature"] == "sig" and "functionResponse" in sent[2]["parts"][0]
    assert "top_extremes" in llm.seen[0]["tools"]


def test_generate_card_fixes_wrong_numbers_then_falls_back():
    wrong = {**GOOD, "what": "Nhiệt độ đạt 41,3 °C tại Hà Nội."}
    res = run(generate_card(fake_reg(), AID, MockLLM([json.dumps(wrong), json.dumps(GOOD)])))
    assert res.mode == "llm" and res.verified and res.requests == 2
    res = run(generate_card(fake_reg(), AID, MockLLM([json.dumps(wrong), json.dumps(wrong)])))
    assert res.mode == "template" and res.issues == ["41,3"] and "hậu kiểm" in res.fallback_reason
    assert res.verified                                     # thẻ mẫu luôn khớp số


def test_generate_card_rate_limit_and_no_key():
    res = run(generate_card(fake_reg(), AID, MockLLM([RateLimited("429")])))
    assert res.mode == "template" and "hết hạn mức" in res.fallback_reason
    res = run(generate_card(fake_reg(), AID, None))
    assert res.mode == "template" and res.verified and "GEMINI_API_KEY" in res.fallback_reason


def test_template_card_text():
    reg = fake_reg()
    ctx = {"alert": DETAIL, "baseline": BASE, "facts": reg.results["get_insight_facts"], "metric": "temperature_2m",
           "similar": {"events": []}}
    c = template_card(ctx)
    assert c["title"] == "Nắng nóng đặc biệt gay gắt tại Đồng bằng Bắc Bộ"
    assert "39,6 °C" in c["what"] and "6,1 °C" in c["context"] and "thuộc 1% cao nhất" in c["context"]
    assert c["confidence"] == "high" and c["fact_ids"] == [12]


def test_parse_card_lenient():
    assert parse_card("```json\n" + json.dumps(GOOD, ensure_ascii=False) + "\n```")["confidence"] == "high"
    assert parse_card('{"title": "x"}') is None and parse_card("không phải json") is None


def test_run_agent_stops_after_max_rounds():
    llm = MockLLM([{"call": "top_extremes"}, {"call": "top_extremes"}, "xong"])
    res = run(run_agent(llm, "s", [user("u")], fake_reg(), max_rounds=2))
    assert res.text == "xong" and res.requests == 3 and llm.seen[2]["tools"] == []


# ---------------------------------------------------------------- tiện ích
def test_fmt_fold_time():
    assert fmt(39.24) == "39,2" and fmt(35.0) == "35" and fmt(1234.4, 0) == "1.234" and fmt(-3.25) == "-3,2"
    assert fold("Hà Nội") == "ha noi" and fold("Đà Nẵng") == "da nang"
    assert vn_time(datetime(2026, 6, 11, 7, 0, tzinfo=UTC)) == "14:00 11/06"


def test_registry_resolve_places():
    reg = ToolRegistry(db=None, stations=load_stations())
    assert reg.resolve("VN-HN-001")[0].station_id == "VN-HN-001"
    assert reg.resolve("hanoi")[0].station_id == "VN-HN-001"
    assert {s.region_code for s in reg.resolve("Đồng bằng Bắc Bộ")} == {"dbbb"}
    assert reg.resolve("không có nơi này") == []
    assert {d["name"] for d in reg.declarations()} >= {"get_current_conditions", "compare_to_baseline",
                                                       "get_insight_facts", "find_similar_events"}
    out = run(reg.call("get_timeseries", {"station": "VN-HN-001", "metric": "temperature_2m", "x": 1}))
    assert "tham số không hợp lệ" in out["error"]


# ---------------------------------------------------------------- lịch sinh thẻ
def test_scheduler_debounce_dedupe_escalation():
    t = datetime(2026, 6, 11, 7, tzinfo=UTC)
    s = Scheduler({"open_meteo"}, timedelta(seconds=60))
    a = {"alert_id": AID, "source": "open_meteo", "status": "open", "severity": "low"}
    assert s.offer(a, t) and not s.due(t + timedelta(seconds=30))
    s.offer({**a, "status": "escalated", "severity": "medium"}, t + timedelta(seconds=40))
    [p] = s.due(t + timedelta(seconds=61))
    assert p.severity == "medium"
    s.finish(p, "medium")
    assert not s.offer({**a, "status": "escalated", "severity": "medium"}, t)     # cùng mức: không sinh lại
    assert s.offer({**a, "status": "escalated", "severity": "high"}, t)           # leo thang: sinh thẻ mới
    assert not s.offer({**a, "source": "simulator", "alert_id": "x"}, t)          # nguồn không bật
    assert not s.offer({**a, "status": "resolved"}, t) and AID not in s.pending   # kết thúc: bỏ hàng chờ
    s.force(AID, "open_meteo", t)
    assert s.due(t)[0].forced


def test_scheduler_llm_quota():
    t = datetime(2026, 6, 11, 7, tzinfo=UTC)
    s = Scheduler({"open_meteo"}, max_cards_per_hour=2, max_requests_per_day=5)
    assert s.llm_allowed(t)[0]
    s.record_llm(t, 2)
    s.record_llm(t, 2)
    ok, why = s.llm_allowed(t + timedelta(minutes=5))
    assert not ok and "1 giờ" in why
    assert s.llm_allowed(t + timedelta(minutes=61))[0]
    s.record_llm(t + timedelta(minutes=62), 2)
    ok, why = s.llm_allowed(t + timedelta(minutes=63))
    assert not ok and "24 giờ" in why
    s2 = Scheduler({"open_meteo"})
    s2.pause_llm(t, 120)
    assert not s2.llm_allowed(t + timedelta(seconds=60))[0] and s2.llm_allowed(t + timedelta(seconds=121))[0]
