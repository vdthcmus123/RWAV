"""Đánh giá AI Analyst trên bộ câu hỏi tests/ai_eval/questions.yaml (tuần 11).

  python scripts/evaluate_ai.py                       # mọi câu, nguồn open_meteo, Gemini thật (cần GEMINI_API_KEY)
  python scripts/evaluate_ai.py --source simulator    # chấm trên dữ liệu giả lập
  python scripts/evaluate_ai.py --only c01,x01 -v     # vài câu, in cả câu trả lời
  python scripts/evaluate_ai.py --cat cuc_tri
  python scripts/evaluate_ai.py --oracle              # không gọi LLM: "agent mẫu" gọi đúng tool tham chiếu,
                                                      # dùng để kiểm tra bộ chấm và dữ liệu

Với mỗi câu: tính đáp án tham chiếu bằng cách gọi tool trực tiếp, hỏi agent (đúng luồng chat của web),
chấm tool đúng / đáp án đúng / hậu kiểm số liệu, đo thời gian và token. Kết quả: data/eval/ai_eval.json.
Mặc định nghỉ 5 giây giữa các câu để không vượt hạn mức miễn phí của Gemini (--sleep để đổi).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "libs" / "common"))
sys.path.insert(0, str(REPO))

from scripts.try_insight import load_dotenv  # noqa: E402


async def run_question(q: dict, reg, llm, verbose: bool):
    from services.ai.chat import chat_events
    from services.ai.evaluation import get_path, grade

    ref, ref_err = None, None
    if q.get("ref"):
        r = q["ref"]
        res = await reg.call(r["tool"], dict(r.get("args") or {}))
        ref = get_path(res, r.get("path"))
        ref_err = res.get("error") if isinstance(res, dict) else None
    text, verify, done, err = "", None, {}, None
    for attempt in range(2):
        text, verify, done, err = "", None, {}, None
        t0 = time.perf_counter()
        async for ev in chat_events(llm, reg, [], q["q"]):
            if ev["type"] == "text":
                text += ev["text"]
            elif ev["type"] == "verify":
                verify = ev
            elif ev["type"] == "done":
                done = ev
            elif ev["type"] == "error":
                err = ev["message"]
        if err and "hết lượt" in err and attempt == 0:
            print("   … hết lượt miễn phí, chờ 65 giây rồi thử lại")
            await asyncio.sleep(65)
            continue
        break
    g = grade(q, text, done.get("tools", []), ref, verify)
    tool_errors = [f"{e['tool']}: {e['result']['error']}" for e in reg.log
                   if isinstance(e.get("result"), dict) and e["result"].get("error")]
    g.latency_ms = done.get("latency_ms") or round((time.perf_counter() - t0) * 1000)
    g.requests = done.get("requests", 0)
    g.tokens = (done.get("usage") or {}).get("total_tokens", 0)
    g.error = err
    if err:
        g.passed = False
    mark = "ĐẠT " if g.passed else "TRƯỢT"
    why = []
    if not g.tool_ok:
        why.append(f"tool {g.tools_used or '–'} ≠ {q.get('tools') or 'không gọi'}")
    if g.answer_ok is False:
        why.append(f"thiếu đáp án {ref!r}" if not q.get("refuse") else "không từ chối")
    if not g.verified:
        why.append(f"số không khớp {g.unmatched}")
    if err:
        why.append(err)
    if ref_err:
        why.append(f"lỗi khi tính đáp án: {ref_err}")
    if tool_errors:
        why.append("lỗi tool: " + " | ".join(tool_errors)[:300])
    print(f" {mark} {q['id']:<4} {g.latency_ms/1000:5.1f}s {g.tokens:>6} tk  {q['q'][:60]}"
          + (f"   ← {'; '.join(why)}" if why else ""))
    if verbose:
        print("       ref:", ref, "| tools:", g.tools_used)
        print("       " + text.strip().replace("\n", "\n       "))
    return g


class OracleLLM:
    """'Agent mẫu' không cần mạng: gọi tool tham chiếu của câu hỏi rồi trả lời bằng đáp án đó."""

    model = "oracle"

    def __init__(self, questions: dict[str, dict]):
        self.questions = questions

    def _q(self, contents):
        text = contents[0]["parts"][0]["text"]
        return next((q for q in self.questions.values() if q["q"] == text), None)

    async def stream(self, system, contents, tools=None):
        from services.ai.evaluation import clean_name, get_path
        from services.ai.llm import LLMResponse
        q = self._q(contents)
        calls_done = [p for c in contents for p in c.get("parts", []) if "functionResponse" in p]
        if q and q.get("refuse"):
            text = "Xin lỗi, tôi chỉ hỗ trợ câu hỏi về thời tiết và không khí ở Việt Nam."
        elif q and (q.get("ref") or q.get("tools")) and not calls_done:
            r = q.get("ref") or {"tool": q["tools"][0], "args": {}}
            call = {"name": r["tool"], "args": dict(r.get("args") or {})}
            if not r.get("args") and r["tool"] in ("get_forecast", "get_timeseries", "get_current_conditions"):
                call["args"] = {"place": "Hà Nội"} if r["tool"] != "get_timeseries" else \
                    {"station": "Hà Nội", "metric": "temperature_2m"}
            yield {"type": "final", "response": LLMResponse("", [call], {"role": "model", "parts": [
                {"functionCall": call}]}, {"total_tokens": 0})}
            return
        else:
            res = calls_done[0]["functionResponse"]["response"] if calls_done else {}
            res = res.get("result", res)
            v = get_path(res, (q or {}).get("ref", {}).get("path")) if q and q.get("ref") else None
            if isinstance(v, float):
                v = str(v).replace(".", ",")
            elif isinstance(v, str):
                v = clean_name(v)
            text = f"Theo số liệu hệ thống: {v}." if v is not None else "Chưa có số liệu cho câu hỏi này."
            if q and q.get("expect_any"):
                text += f" Hiện {q['expect_any'][0]} mức bình thường."
        yield {"type": "text", "text": text}
        yield {"type": "final", "response": LLMResponse(text, [], {"role": "model", "parts": [{"text": text}]},
                                                        {"total_tokens": 0})}


async def main_async(a) -> int:
    import asyncpg
    import yaml

    from rwav_common.settings import get_settings
    from rwav_common.stations import load_stations
    from services.ai.evaluation import summarize
    from services.ai.llm import GeminiClient
    from services.ai.tools import ToolRegistry

    qs = yaml.safe_load((REPO / "tests" / "ai_eval" / "questions.yaml").read_text(encoding="utf-8"))
    if a.only:
        ids = set(a.only.split(","))
        qs = [q for q in qs if q["id"] in ids]
    if a.cat:
        qs = [q for q in qs if q.get("cat") == a.cat]
    if a.limit:
        qs = qs[:a.limit]
    if a.oracle:
        llm = OracleLLM({q["id"]: q for q in qs})
    else:
        llm = GeminiClient.from_env()
        if llm is None:
            print("Thiếu GEMINI_API_KEY (đặt trong .env). Hoặc chạy --oracle để thử bộ chấm.")
            return 2
    pool = a.db or await asyncpg.create_pool(get_settings().database_url, min_size=1, max_size=2)
    rules = yaml.safe_load((REPO / "config" / "hazard_rules.yaml").read_text(encoding="utf-8"))
    reg = ToolRegistry(pool, load_stations(), default_source=a.source, rules=rules)
    print(f"AI Analyst · {len(qs)} câu · model {llm.model} · nguồn {a.source}\n")
    items = []
    try:
        for i, q in enumerate(qs):
            items.append(await run_question(q, reg, llm, a.verbose))
            if i < len(qs) - 1 and a.sleep and not a.oracle:
                await asyncio.sleep(a.sleep)
    finally:
        if a.db is None:
            await pool.close()
    s = summarize(items)
    print(f"\nĐẠT {s['pass_pct']}% ({sum(g.passed for g in items)}/{len(items)}) · tool đúng {s['tool_pct']}% · "
          f"đáp án đúng {s['answer_pct']}% (trên {s['answer_n']} câu có đáp án) · hậu kiểm số {s['verified_pct']}%")
    lat = s["latency_ms"]
    if lat["mean"] is not None:
        print(f"Thời gian: TB {lat['mean']/1000:.1f}s · p50 {lat['p50']/1000:.1f}s · p95 {lat['p95']/1000:.1f}s · "
              f"token TB {s['tokens_mean']} · tổng lượt gọi LLM {s['requests_total']}")
    print("\nTheo nhóm:")
    for c, b in s["by_cat"].items():
        ans = "–" if b["answer_pct"] is None else f"{b['answer_pct']}% ({b['answer_n']} câu)"
        print(f"  {c:<14} n={b['n']:<3} đạt {b['pass_pct']}%  tool {b['tool_pct']}%  đáp án {ans}")
    out = Path(a.out) if Path(a.out).is_absolute() else REPO / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"generated_at": datetime.now(UTC).isoformat(), "model": llm.model,
                               "source": a.source, "summary": s, "items": [g.to_json() for g in items]},
                              ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"\nĐã ghi {out}")
    return 0


def main() -> int:
    load_dotenv()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", default="open_meteo")
    p.add_argument("--only", help="danh sách id, cách nhau dấu phẩy")
    p.add_argument("--cat", help="chỉ một nhóm câu hỏi")
    p.add_argument("--limit", type=int)
    p.add_argument("--sleep", type=float, default=5.0, help="giây nghỉ giữa các câu (hạn mức Gemini)")
    p.add_argument("--oracle", action="store_true", help="không gọi LLM, kiểm tra bộ chấm")
    p.add_argument("--out", default="data/eval/ai_eval.json")
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args()
    a.db = None
    return asyncio.run(main_async(a))


if __name__ == "__main__":
    raise SystemExit(main())
