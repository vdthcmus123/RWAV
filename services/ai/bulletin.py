"""Bản tin hằng ngày (mục 10.4): tóm tắt toàn quốc lúc 6:00 — nơi nóng/lạnh nhất, mưa, không khí, cảnh báo đang mở,
bất thường 24 giờ qua và dự báo ngày tới cho 3 thành phố lớn. Cùng quy trình với Insight Card: tool -> Gemini viết
JSON -> hậu kiểm số liệu -> sai thì viết lại 1 lần -> vẫn sai / không có LLM thì bản tin theo mẫu.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

from services.ai.card import CardResult, evidence_of, fmt
from services.ai.llm import LLM, LLMError, RateLimited, add_usage, run_agent, user
from services.ai.tools import VN, ToolRegistry, dumps
from services.ai.verify import collect_allowed, verify_texts

BULLETIN_VERSION = "daily-bulletin/v1"
TEMPLATE_VERSION = "daily-bulletin/template-v1"
CITIES = ["VN-HN-001", "VN-DN-001", "VN-HCM-001"]
SECTION_KEYS = ("temperature", "rain", "air", "alerts", "outlook")
SECTION_TITLE = {"temperature": "Nhiệt độ", "rain": "Mưa", "air": "Không khí", "alerts": "Cảnh báo & bất thường",
                 "outlook": "Ngày tới"}

SYSTEM_BULLETIN = """Bạn là biên tập viên bản tin thời tiết buổi sáng của hệ thống RWAV (Việt Nam).
Viết bản tin tổng hợp toàn quốc ngắn gọn, dễ hiểu cho người dân, bằng tiếng Việt, từ dữ liệu trong <du_lieu>.

Quy tắc:
1. Mọi con số phải lấy đúng từ <du_lieu>; không tự tính thêm số mới; số kiểu Việt Nam (39,2 °C) kèm đơn vị.
2. Không đưa thông tin ngoài dữ liệu. Phần "ngày tới" chỉ dựa trên dự báo Open-Meteo có trong dữ liệu.
3. Mỗi mục 1–3 câu; nêu tên địa điểm cụ thể. Mục nào không có dữ liệu thì nói ngắn gọn là chưa có.
4. "headline": 1 câu nêu điều đáng chú ý nhất hôm nay. "advice": 1–2 lời khuyên thiết thực nhất.

Trả lời DUY NHẤT một JSON object (không markdown):
{"title": str, "headline": str, "temperature": str, "rain": str, "air": str, "alerts": str, "outlook": str,
 "advice": str}
"""
USER_BULLETIN = "Viết bản tin sáng ngày {date}.\n\n<du_lieu>\n{data}\n</du_lieu>"
FIX = ("Các con số sau không có trong dữ liệu: {bad}. Viết lại toàn bộ bản tin, chỉ dùng số có trong <du_lieu> "
       "(có thể bỏ bớt số). Chỉ trả JSON.")


async def gather(reg: ToolRegistry) -> dict:
    data: dict[str, Any] = {
        "hottest_24h": await reg.call("top_extremes", {"metric": "temperature_2m", "hours": 24, "n": 5}),
        "coldest_24h": await reg.call("top_extremes", {"metric": "temperature_2m", "hours": 24, "n": 3,
                                                        "order": "min"}),
        "rain_24h": await reg.call("top_extremes", {"metric": "precipitation", "hours": 24, "n": 5}),
        "pm25_24h": await reg.call("top_extremes", {"metric": "pm2_5", "hours": 24, "n": 5}),
        "active_alerts": await reg.call("get_active_alerts", {}),
        "anomalies_24h": await reg.call("get_anomalies", {"hours": 24}),
    }
    data["forecast"] = [await reg.call("get_forecast", {"place": sid, "days": 1}) for sid in CITIES]
    return data


def compact(data: dict) -> str:
    d = json.loads(dumps(data))
    an = d.get("anomalies_24h") or {}
    if isinstance(an.get("events"), list):
        an["events"] = an["events"][:5]
    return json.dumps(d, ensure_ascii=False, indent=1)


def parse_bulletin(text: str) -> dict | None:
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        d = json.loads(t[i:j + 1])
    except json.JSONDecodeError:
        return None
    keys = ("title", "headline", *SECTION_KEYS, "advice")
    if not isinstance(d, dict) or any(not isinstance(d.get(k), str) for k in keys):
        return None
    return {k: d[k].strip()[:800] for k in keys}


def _items(x: dict) -> list[dict]:
    return (x or {}).get("items") or []


def _place(s: str) -> str:
    return str(s).split(" (")[0]


def template_bulletin(data: dict, date: str) -> dict:
    hot, cold = _items(data.get("hottest_24h")), _items(data.get("coldest_24h"))
    rain, pm = _items(data.get("rain_24h")), _items(data.get("pm25_24h"))
    temp = "Chưa có số liệu nhiệt độ 24 giờ qua."
    if hot and cold:
        temp = (f"Nóng nhất là {_place(hot[0]['station'])} ({fmt(hot[0]['value'])} °C), lạnh nhất là "
                f"{_place(cold[0]['station'])} ({fmt(cold[0]['value'])} °C) trong 24 giờ qua.")
    wet = [r for r in rain if (r.get("value") or 0) >= 1]
    rain_s = ("Không có mưa đáng kể trong 24 giờ qua." if rain and not wet else
              "Lượng mưa 24 giờ lớn nhất: "
              + ", ".join(f"{_place(r['station'])} {fmt(r['value'])} mm" for r in wet[:3]) + "."
              if wet else "Chưa có số liệu mưa.")
    air = ("PM2.5 trung bình giờ cao nhất: " + ", ".join(f"{_place(r['station'])} {fmt(r['value'])} µg/m³"
                                                       for r in pm[:3]) + ".") if pm else "Chưa có số liệu bụi mịn."
    al = data.get("active_alerts") or {}
    alerts = (f"Đang có {al.get('count', 0)} cảnh báo: " + "; ".join(
        f"{a['title']} ({a['region']})" for a in (al.get("alerts") or [])[:4]) + "."
        if al.get("count") else "Không có cảnh báo nào đang mở.")
    an = (data.get("anomalies_24h") or {}).get("count") or 0
    alerts += f" Hệ thống ghi nhận {an} sự kiện bất thường trong 24 giờ qua." if an else ""
    fc = []
    for f in data.get("forecast") or []:
        days = (f or {}).get("days") or []
        if days:
            d = days[0]
            fc.append(f"{_place(f['station'])} {fmt(d['temp_min_c'])}–{fmt(d['temp_max_c'])} °C, khả năng mưa "
                      f"{fmt(d['rain_prob_pct'], 0)}%")
    outlook = ("Theo dự báo Open-Meteo hôm nay: " + "; ".join(fc) + ".") if fc else "Chưa lấy được dự báo."
    first = (al.get("alerts") or [{}])[0]
    headline = (f"Đáng chú ý: {first.get('title')} tại {first.get('region')}." if al.get("count") and first
                else temp)
    return {"title": f"Bản tin thời tiết sáng {date}", "headline": headline, "temperature": temp, "rain": rain_s,
            "air": air, "alerts": alerts, "outlook": outlook,
            "advice": "Theo dõi cảnh báo trên RWAV và bản tin chính thức của cơ quan khí tượng."}


def texts(b: dict) -> list[str]:
    return [b[k] for k in ("title", "headline", *SECTION_KEYS, "advice")]


async def generate_bulletin(reg: ToolRegistry, llm: LLM | None, fix_attempts: int = 1) -> CardResult:
    reg.log.clear()
    data = await gather(reg)
    date = (datetime.now(UTC) + VN).strftime("%d/%m/%Y")

    def fallback(reason, issues=None, usage=None, requests=0, latency=0) -> CardResult:
        b = template_bulletin(data, date)
        v = verify_texts(texts(b), collect_allowed([e["result"] for e in reg.log]))
        return CardResult(b, evidence_of(reg), "template", TEMPLATE_VERSION, "template", v.ok, issues or v.unmatched,
                          reason, usage or {}, requests, latency)

    if llm is None:
        return fallback("chưa cấu hình GEMINI_API_KEY")
    contents = [user(USER_BULLETIN.format(date=date, data=compact(data)))]
    usage: dict = {}
    requests = latency = 0
    issues: list[str] = []
    try:
        for _ in range(fix_attempts + 1):
            res = await run_agent(llm, SYSTEM_BULLETIN, contents, None, max_rounds=0, json_mode=True)
            usage, requests, latency = add_usage(usage, res.usage), requests + res.requests, latency + res.latency_ms
            b = parse_bulletin(res.text)
            if b is None:
                issues = ["LLM không trả JSON hợp lệ"]
                contents = res.contents + [user("Trả lời lại đúng một JSON object theo yêu cầu.")]
                continue
            v = verify_texts(texts(b), collect_allowed([e["result"] for e in reg.log]))
            if v.ok:
                return CardResult(b, evidence_of(reg), llm.model, BULLETIN_VERSION, "llm", True, [], None, usage,
                                  requests, latency)
            issues = v.unmatched
            contents = res.contents + [user(FIX.format(bad=", ".join(v.unmatched)))]
    except RateLimited as e:
        return fallback(f"LLM hết hạn mức: {e}", usage=usage, requests=requests, latency=latency)
    except LLMError as e:
        return fallback(f"LLM lỗi: {e}", usage=usage, requests=requests, latency=latency)
    return fallback("hậu kiểm số liệu không đạt sau khi yêu cầu viết lại", issues, usage, requests, latency)
