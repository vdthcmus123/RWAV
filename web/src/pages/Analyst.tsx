// AI Analyst (tuần 11): hỏi đáp tiếng Việt trên dữ liệu live. Câu trả lời hiện dần, kèm các tra cứu đã làm
// (bấm để xem số liệu/biểu đồ nhỏ) và nhãn hậu kiểm số liệu.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { AiAnswer, type AiMessage, applyEvent, emptyAnswer } from "../components/AiAnswer";
import { Icon } from "../components/Icons";
import { Panel } from "../components/ui";
import { streamAi } from "../lib/ai";
import { useStore } from "../store";

const SUGGEST = [
  "Hôm nay nơi nào nóng nhất cả nước?",
  "Chất lượng không khí ở Hà Nội hiện thế nào so với mọi năm?",
  "Có cảnh báo nào đang mở không? Tóm tắt giúp tôi.",
  "Nhiệt độ ở Đà Nẵng 3 ngày qua diễn biến ra sao?",
  "Ngày mai TP. Hồ Chí Minh có mưa không?",
  "Những điểm nào có bất thường trong 24 giờ qua?",
];
const SOURCE_NAME: Record<string, string> = { open_meteo: "dữ liệu thật", simulator: "giả lập", replay: "phát lại" };

export function Analyst() {
  const source = useStore((s) => s.source);
  const status = useQuery({ queryKey: ["ai-status"], queryFn: async () => {
    const r = await fetch("/api/ai/status");
    return (await r.json()) as { enabled: boolean; model: string | null; max_per_hour: number };
  }, staleTime: 60_000 });
  const [msgs, setMsgs] = useState<(AiMessage & { q?: string })[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const abort = useRef<AbortController | null>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs]);

  const ask = async (question: string) => {
    const q = question.trim();
    if (!q || busy) return;
    const history = msgs.filter((m) => !m.error && m.text).map((m) => ({ role: m.role, content: m.text }));
    setMsgs((prev) => [...prev, { role: "user", text: q, tools: [] }, emptyAnswer()]);
    setInput("");
    setBusy(true);
    const ctl = new AbortController();
    abort.current = ctl;
    const update = (f: (m: AiMessage) => AiMessage) =>
      setMsgs((prev) => prev.map((m, i) => (i === prev.length - 1 ? f(m) : m)));
    try {
      await streamAi("/api/ai/chat", { question: q, history: history.slice(-8), source }, (e) => update((m) => applyEvent(m, e)), ctl.signal);
    } catch (e) {
      const aborted = e instanceof DOMException && e.name === "AbortError";
      update((m) => ({ ...m, streaming: false, error: aborted ? undefined : e instanceof Error ? e.message : String(e),
        text: aborted ? `${m.text}${m.text ? " " : ""}(đã dừng)` : m.text }));
    } finally {
      update((m) => ({ ...m, streaming: false }));
      setBusy(false);
      abort.current = null;
    }
  };

  const enabled = status.data?.enabled ?? true;
  return (
    <div className="flex h-full min-h-0 flex-col gap-3 p-3">
      <Panel className="min-h-0 flex-1" bodyClass="flex min-h-0 flex-col"
        title="AI Analyst"
        subtitle={<>Hỏi bằng tiếng Việt về thời tiết và không khí · đang xem {SOURCE_NAME[source] ?? source}
          {status.data?.model ? ` · ${status.data.model.replace(/^gemini-/, "Gemini ")}` : ""}</>}
        actions={msgs.length > 0 ? (
          <button onClick={() => !busy && setMsgs([])} className="rounded-md px-2 py-1 text-xs text-slate-400 hover:bg-white/[0.06] hover:text-slate-200">
            Cuộc trò chuyện mới
          </button>
        ) : undefined}>
        <div className="min-h-0 flex-1 overflow-y-auto pr-1">
          {msgs.length === 0 ? (
            <div className="mx-auto max-w-2xl py-8">
              <div className="mb-4 flex items-center gap-2 text-slate-200">
                <Icon name="ai" size={20} /> <span className="text-[15px] font-semibold">Bạn muốn biết điều gì?</span>
              </div>
              <p className="mb-4 text-sm leading-relaxed text-slate-400">
                AI tra cứu trực tiếp cơ sở dữ liệu của RWAV (số liệu mới nhất, chuỗi thời gian, so với mức bình thường
                nhiều năm, cảnh báo, bất thường, dự báo) rồi trả lời. Bấm vào các nhãn tra cứu dưới mỗi câu trả lời để
                xem số liệu gốc; nhãn "✓ đã đối chiếu" nghĩa là mọi con số đều có trong số liệu đã tra.
              </p>
              {!enabled && (
                <p className="mb-4 rounded-md bg-amber-400/10 px-3 py-2 text-[13px] text-amber-200">
                  Chưa bật AI: thêm GEMINI_API_KEY vào .env rồi chạy <code>docker compose up -d api</code>.
                </p>
              )}
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {SUGGEST.map((q) => (
                  <button key={q} onClick={() => ask(q)} disabled={!enabled}
                    className="rounded-xl border border-white/10 px-3 py-2.5 text-left text-[13px] text-slate-300 transition hover:border-sky-400/40 hover:bg-white/[0.03] disabled:opacity-50">
                    {q}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="mx-auto max-w-3xl space-y-4 py-2">
              {msgs.map((m, i) => m.role === "user" ? (
                <div key={i} className="flex justify-end">
                  <div className="max-w-[85%] rounded-2xl rounded-br-md bg-sky-500/15 px-3.5 py-2 text-[14px] text-slate-100">{m.text}</div>
                </div>
              ) : (
                <div key={i} className="flex gap-2.5">
                  <span className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-white/[0.06] text-sky-300"><Icon name="ai" size={15} /></span>
                  <div className="min-w-0 flex-1"><AiAnswer m={m} /></div>
                </div>
              ))}
              <div ref={end} />
            </div>
          )}
        </div>

        <form onSubmit={(e) => { e.preventDefault(); void ask(input); }}
          className="mx-auto mt-3 flex w-full max-w-3xl items-end gap-2 rounded-xl border border-white/10 bg-black/20 px-3 py-2 focus-within:border-sky-400/40">
          <textarea value={input} onChange={(e) => setInput(e.target.value)} rows={1} disabled={!enabled}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void ask(input); } }}
            placeholder={enabled ? "Hỏi về nhiệt độ, mưa, không khí, cảnh báo… (Enter để gửi)" : "Chưa bật AI"}
            className="max-h-40 min-h-[24px] flex-1 resize-none bg-transparent py-1 text-[14px] text-slate-100 placeholder:text-slate-500 focus:outline-none" />
          {busy ? (
            <button type="button" onClick={() => abort.current?.abort()} className="rounded-lg bg-white/10 px-3 py-1.5 text-xs text-slate-200 hover:bg-white/15">Dừng</button>
          ) : (
            <button type="submit" disabled={!input.trim() || !enabled} className="rounded-lg bg-sky-500 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-400 disabled:opacity-40">Gửi</button>
          )}
        </form>
      </Panel>
    </div>
  );
}
