"""Kết nối LLM: Google Gemini qua REST (httpx, không cần SDK) + vòng gọi tool có giới hạn.

  client = GeminiClient.from_env()              # None nếu chưa đặt GEMINI_API_KEY
  result = await run_agent(client, system, user_text, registry, max_rounds=2)

- Gemini: POST {base}/models/{model}:generateContent, header x-goog-api-key; tool khai báo ở
  tools[].functionDeclarations, model trả functionCall, ta gửi lại functionResponse (role user).
- Gemini 3 trở đi gắn `thoughtSignature` vào phần trả lời có functionCall và bắt buộc gửi lại nguyên văn ở lượt
  sau -> lưu nguyên `content` của model vào lịch sử, không dựng lại.
- 429 (hết hạn mức) -> RateLimited (không thử lại ngay); 5xx/timeout -> thử lại 2 lần, giãn cách tăng dần.
- MockLLM: kịch bản trả lời cố định cho test.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol

DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_BASE = "https://generativelanguage.googleapis.com/v1beta"


class LLMError(RuntimeError):
    pass


class RateLimited(LLMError):
    def __init__(self, msg: str, retry_after: float | None = None) -> None:
        super().__init__(msg)
        self.retry_after = retry_after


@dataclass
class LLMResponse:
    text: str
    calls: list[dict]              # [{"name": ..., "args": {...}}]
    content: dict                  # nguyên nội dung model (giữ thoughtSignature)
    usage: dict = field(default_factory=dict)
    finish: str = ""


class LLM(Protocol):
    model: str

    async def generate(self, system: str, contents: list[dict], tools: list[dict] | None = None,
                       json_mode: bool = False) -> LLMResponse: ...

    def stream(self, system: str, contents: list[dict], tools: list[dict] | None = None) -> AsyncIterator[dict]:
        """Phát {"type": "text", "text": đoạn mới} trong lúc model viết,
        cuối cùng {"type": "final", "response": LLMResponse}."""
        ...


@dataclass
class GeminiClient:
    api_key: str
    model: str = DEFAULT_MODEL
    base_url: str = DEFAULT_BASE
    temperature: float = 0.3
    timeout_s: float = 60.0
    max_output_tokens: int = 8192

    @classmethod
    def from_env(cls) -> GeminiClient | None:
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            return None
        return cls(api_key=key, model=os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL,
                   base_url=os.environ.get("GEMINI_BASE_URL") or DEFAULT_BASE)

    def body(self, system: str, contents: list[dict], tools: list[dict] | None, json_mode: bool) -> dict:
        cfg: dict[str, Any] = {"temperature": self.temperature, "maxOutputTokens": self.max_output_tokens}
        if json_mode and not tools:
            cfg["responseMimeType"] = "application/json"
        body: dict[str, Any] = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
                                "generationConfig": cfg}
        if tools:
            body["tools"] = [{"functionDeclarations": tools}]
            body["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
        return body

    async def generate(self, system: str, contents: list[dict], tools: list[dict] | None = None,
                       json_mode: bool = False) -> LLMResponse:
        import httpx

        url = f"{self.base_url}/models/{self.model}:generateContent"
        payload = self.body(system, contents, tools, json_mode)
        last: Exception | None = None
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=self.timeout_s) as http:
                    r = await http.post(url, json=payload, headers={"x-goog-api-key": self.api_key})
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last = e
                await asyncio.sleep(2 * (attempt + 1))
                continue
            if r.status_code == 429:
                ra = r.headers.get("retry-after")
                raise RateLimited(f"Gemini hết hạn mức (429): {_err(r)}", float(ra) if ra and ra.isdigit() else None)
            if r.status_code >= 500:
                last = LLMError(f"Gemini lỗi máy chủ {r.status_code}: {_err(r)}")
                await asyncio.sleep(2 * (attempt + 1))
                continue
            if r.status_code != 200:
                raise LLMError(f"Gemini {r.status_code}: {_err(r)}")
            return parse_response(r.json())
        raise LLMError(f"Gemini không phản hồi: {last}")


    async def stream(self, system: str, contents: list[dict], tools: list[dict] | None = None) -> AsyncIterator[dict]:
        """streamGenerateContent?alt=sse: chữ về tới đâu phát tới đó; functionCall đến nguyên khối."""
        import httpx

        url = f"{self.base_url}/models/{self.model}:streamGenerateContent?alt=sse"
        payload = self.body(system, contents, tools, False)
        parts: list[dict] = []
        usage: dict = {}
        finish = ""
        async with httpx.AsyncClient(timeout=self.timeout_s) as http:
            async with http.stream("POST", url, json=payload, headers={"x-goog-api-key": self.api_key}) as r:
                if r.status_code != 200:
                    await r.aread()
                    if r.status_code == 429:
                        raise RateLimited(f"Gemini hết hạn mức (429): {_err(r)}")
                    raise LLMError(f"Gemini {r.status_code}: {_err(r)}")
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        chunk = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    new, u, fin = sse_chunk(chunk)
                    usage = u or usage
                    finish = fin or finish
                    for p in new:
                        if "text" in p and not p.get("thought") and p["text"]:
                            yield {"type": "text", "text": p["text"]}
                        merge_part(parts, p)
        content = {"role": "model", "parts": parts}
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        calls = [{"name": p["functionCall"]["name"], "args": p["functionCall"].get("args") or {}}
                 for p in parts if "functionCall" in p]
        if not text and not calls and finish not in ("STOP", ""):
            raise LLMError(f"Gemini dừng: {finish}")
        yield {"type": "final", "response": LLMResponse(text, calls, content, usage, finish)}


def sse_chunk(chunk: dict) -> tuple[list[dict], dict | None, str | None]:
    """Một sự kiện SSE của streamGenerateContent -> (các part mới, usage nếu có, finishReason nếu có)."""
    usage = None
    if chunk.get("usageMetadata"):
        u = chunk["usageMetadata"]
        usage = {"prompt_tokens": u.get("promptTokenCount", 0), "output_tokens": u.get("candidatesTokenCount", 0),
                 "total_tokens": u.get("totalTokenCount", 0)}
    parts: list[dict] = []
    finish = None
    for c in chunk.get("candidates") or []:
        finish = c.get("finishReason") or finish
        parts += (c.get("content") or {}).get("parts") or []
    return parts, usage, finish


def merge_part(parts: list[dict], p: dict) -> None:
    """Gộp các mẩu chữ liên tiếp (giữ nguyên phần có thoughtSignature / functionCall) để lịch sử gọn."""
    if ("text" in p and "thoughtSignature" not in p and not p.get("thought") and parts
            and set(parts[-1]) == {"text"}):
        parts[-1] = {"text": parts[-1]["text"] + p["text"]}
    else:
        parts.append(dict(p))


def _err(r) -> str:
    try:
        return r.json().get("error", {}).get("message", r.text[:200])
    except ValueError:
        return r.text[:200]


def parse_response(data: dict) -> LLMResponse:
    cands = data.get("candidates") or []
    if not cands:
        block = (data.get("promptFeedback") or {}).get("blockReason")
        raise LLMError(f"Gemini không trả lời ({block or 'không có candidate'})")
    c = cands[0]
    content = c.get("content") or {"role": "model", "parts": []}
    content.setdefault("role", "model")
    parts = content.get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    calls = [{"name": p["functionCall"]["name"], "args": p["functionCall"].get("args") or {}}
             for p in parts if "functionCall" in p]
    finish = c.get("finishReason", "")
    if not text and not calls and finish not in ("STOP", ""):
        raise LLMError(f"Gemini dừng: {finish}")
    u = data.get("usageMetadata") or {}
    usage = {"prompt_tokens": u.get("promptTokenCount", 0), "output_tokens": u.get("candidatesTokenCount", 0),
             "total_tokens": u.get("totalTokenCount", 0)}
    return LLMResponse(text=text, calls=calls, content=content, usage=usage, finish=finish)


# ---------------------------------------------------------------- vòng gọi tool
@dataclass
class AgentResult:
    text: str
    contents: list[dict]           # lịch sử hội thoại (để hỏi tiếp, VD yêu cầu sửa số)
    rounds: int
    requests: int
    usage: dict
    latency_ms: int
    tool_calls: list[dict]


def add_usage(a: dict, b: dict) -> dict:
    return {k: a.get(k, 0) + b.get(k, 0) for k in set(a) | set(b)}


async def run_agent(llm: LLM, system: str, contents: list[dict], registry=None, tool_names: list[str] | None = None,
                    max_rounds: int = 2, json_mode: bool = False) -> AgentResult:
    """Gửi hội thoại; nếu model gọi tool thì chạy tool qua registry rồi gửi kết quả, tối đa max_rounds vòng.
    Vòng cuối không đưa tool để buộc model trả lời bằng văn bản."""
    t0 = time.monotonic()
    contents = list(contents)
    usage: dict = {}
    calls_done: list[dict] = []
    requests = 0
    for rnd in range(max_rounds + 1):
        allow_tools = registry is not None and rnd < max_rounds
        decl = registry.declarations(tool_names) if allow_tools else None
        resp = await llm.generate(system, contents, tools=decl, json_mode=json_mode and not allow_tools)
        requests += 1
        usage = add_usage(usage, resp.usage)
        contents.append(resp.content)
        if not resp.calls or registry is None:
            return AgentResult(resp.text, contents, rnd, requests, usage, int((time.monotonic() - t0) * 1000),
                               calls_done)
        parts = []
        for call in resp.calls[:6]:
            result = await registry.call(call["name"], call["args"])
            calls_done.append({"tool": call["name"], "args": call["args"], "by": "llm"})
            parts.append({"functionResponse": {"name": call["name"], "response": {"result": result}}})
        contents.append({"role": "user", "parts": parts})
    return AgentResult("", contents, max_rounds, requests, usage, int((time.monotonic() - t0) * 1000), calls_done)


def user(text: str) -> dict:
    return {"role": "user", "parts": [{"text": text}]}


def model_text(text: str) -> dict:
    return {"role": "model", "parts": [{"text": text}]}


FINAL_NUDGE = ("Đã hết lượt tra cứu. Hãy trả lời câu hỏi ngay bằng dữ liệu đã có ở trên; "
               "phần nào thiếu dữ liệu thì nói rõ là chưa có.")


async def stream_agent(llm: LLM, system: str, contents: list[dict], registry=None,
                       tool_names: list[str] | None = None, max_rounds: int = 4) -> AsyncIterator[dict]:
    """Như run_agent nhưng phát sự kiện: tool_call, tool_result, text (từng đoạn), cuối cùng final."""
    t0 = time.monotonic()
    contents = list(contents)
    usage: dict = {}
    calls_done: list[dict] = []
    requests = 0
    text_all = ""
    for rnd in range(max_rounds + 1):
        allow_tools = registry is not None and rnd < max_rounds
        decl = registry.declarations(tool_names) if allow_tools else None
        resp: LLMResponse | None = None
        async for ev in llm.stream(system, contents, decl):
            if ev["type"] == "text":
                text_all += ev["text"]
                yield ev
            elif ev["type"] == "final":
                resp = ev["response"]
        requests += 1
        assert resp is not None
        usage = add_usage(usage, resp.usage)
        contents.append(resp.content)
        if not resp.calls or registry is None:
            break
        parts = []
        for call in resp.calls[:6]:
            cid = len(calls_done)
            yield {"type": "tool_call", "id": cid, "name": call["name"], "args": call["args"]}
            result = await registry.call(call["name"], call["args"])
            calls_done.append({"tool": call["name"], "args": call["args"]})
            yield {"type": "tool_result", "id": cid, "name": call["name"], "args": call["args"], "result": result}
            parts.append({"functionResponse": {"name": call["name"], "response": {"result": result}}})
        if rnd + 1 >= max_rounds:          # vòng sau không còn tool -> yêu cầu trả lời bằng dữ liệu đã có
            parts.append({"text": FINAL_NUDGE})
        contents.append({"role": "user", "parts": parts})
    yield {"type": "final", "text": text_all, "usage": usage, "requests": requests,
           "latency_ms": int((time.monotonic() - t0) * 1000), "tool_calls": calls_done, "contents": contents}


# ---------------------------------------------------------------- giả lập cho test
@dataclass
class MockLLM:
    """Trả lần lượt các câu trả lời đã định: chuỗi -> text; dict {"call": name, "args": {...}} -> gọi tool."""

    script: list[Any]
    model: str = "mock"
    seen: list[dict] = field(default_factory=list)

    async def generate(self, system: str, contents: list[dict], tools: list[dict] | None = None,
                       json_mode: bool = False) -> LLMResponse:
        self.seen.append({"system": system, "contents": json.loads(json.dumps(contents, default=str)),
                          "tools": [t["name"] for t in tools or []], "json_mode": json_mode})
        if not self.script:
            raise LLMError("hết kịch bản")
        nxt = self.script.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        if isinstance(nxt, dict) and "call" in nxt:
            part = {"functionCall": {"name": nxt["call"], "args": nxt.get("args", {})}, "thoughtSignature": "sig"}
            return LLMResponse("", [{"name": nxt["call"], "args": nxt.get("args", {})}],
                               {"role": "model", "parts": [part]}, {"total_tokens": 10})
        text = nxt if isinstance(nxt, str) else json.dumps(nxt, ensure_ascii=False)
        return LLMResponse(text, [], {"role": "model", "parts": [{"text": text}]}, {"total_tokens": 20})

    async def stream(self, system: str, contents: list[dict], tools: list[dict] | None = None) -> AsyncIterator[dict]:
        resp = await self.generate(system, contents, tools)
        for i in range(0, len(resp.text), 12):
            yield {"type": "text", "text": resp.text[i:i + 12]}
        yield {"type": "final", "response": resp}
