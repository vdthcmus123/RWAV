import { afterEach, describe, expect, it } from "vitest";
import { applyEvent, emptyAnswer } from "../components/AiAnswer";
import { useStore } from "../store";
import { ago, nowMs, setClockOffset } from "./metrics";

afterEach(() => setClockOffset(0));

describe("đồng hồ theo nguồn (phát lại)", () => {
  it("ago() tính theo đồng hồ sự kiện khi có lệch", () => {
    const clock = Date.parse("2024-09-07T09:00:00Z");
    setClockOffset(clock - Date.now());
    expect(Math.abs(nowMs() - clock)).toBeLessThan(1000);
    expect(ago("2024-09-07T08:00:00Z")).toBe("1 giờ trước");
    setClockOffset(0);
    expect(ago(new Date(Date.now() - 30_000).toISOString())).toBe("30 giây trước");
  });

  it("store: chỉ lệch đồng hồ khi đang xem nguồn Phát lại", () => {
    const s = useStore.getState();
    s.setReplay({ status: "playing", clock: "2024-09-07T09:00:00Z" });
    expect(Math.abs(nowMs() - Date.now())).toBeLessThan(1000);          // nguồn mặc định open_meteo
    s.setSource("replay");
    expect(Math.abs(nowMs() - Date.parse("2024-09-07T09:00:00Z"))).toBeLessThan(1000);
    s.receive({ type: "replay", ts: "", data: { status: "playing", clock: "2024-09-07T10:00:00Z" } });
    expect(Math.abs(nowMs() - Date.parse("2024-09-07T10:00:00Z"))).toBeLessThan(1000);
    expect(useStore.getState().replay?.clock).toBe("2024-09-07T10:00:00Z");
    s.setSource("open_meteo");
    expect(Math.abs(nowMs() - Date.now())).toBeLessThan(1000);
  });
});

describe("AI Analyst: dựng câu trả lời từ luồng SSE", () => {
  it("ghép chữ, gắn kết quả tool theo id, hậu kiểm và kết thúc", () => {
    let m = emptyAnswer();
    m = applyEvent(m, { type: "tool_call", id: 0, name: "top_extremes", args: { metric: "temperature_2m" } });
    m = applyEvent(m, { type: "text", text: "Hà Nội " });
    m = applyEvent(m, { type: "tool_result", id: 0, name: "top_extremes", args: {}, result: { items: [] } });
    m = applyEvent(m, { type: "text", text: "39,6 °C." });
    m = applyEvent(m, { type: "verify", ok: true, checked: 1, unmatched: [] });
    m = applyEvent(m, { type: "done", model: "gemini", prompt_version: "v1", usage: { total_tokens: 10 }, requests: 2, latency_ms: 900, tools: ["top_extremes"] });
    expect(m.text).toBe("Hà Nội 39,6 °C.");
    expect(m.tools[0].result).toEqual({ items: [] });
    expect(m.streaming).toBe(false);
    expect(m.done?.requests).toBe(2);
  });
});
