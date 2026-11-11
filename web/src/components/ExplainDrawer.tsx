// Ngăn bên phải "Vì sao bất thường?" (tuần 11): AI giải thích một sự kiện bất thường, trả lời hiện dần.
import { useEffect, useState } from "react";
import { streamAi } from "../lib/ai";
import { fmtNumber, fmtTime } from "../lib/metrics";
import { TYPE_LABEL } from "../lib/anomaly";
import { useStore } from "../store";
import { AiAnswer, type AiMessage, applyEvent, emptyAnswer } from "./AiAnswer";
import { Icon } from "./Icons";

export function ExplainDrawer() {
  const a = useStore((s) => s.explain);
  const close = useStore((s) => s.closeExplain);
  const [m, setM] = useState<AiMessage>(emptyAnswer());
  const [question, setQuestion] = useState("");

  useEffect(() => {
    if (!a) return;
    const ctl = new AbortController();
    setM(emptyAnswer());
    setQuestion("");
    streamAi("/api/ai/explain", { anomaly_id: a.anomaly_id, source: a.source }, (e) => {
      if (e.type === "question") setQuestion(e.text);
      else setM((x) => applyEvent(x, e));
    }, ctl.signal)
      .catch((e) => {
        if (!(e instanceof DOMException && e.name === "AbortError")) setM((x) => ({ ...x, streaming: false, error: e instanceof Error ? e.message : String(e) }));
      })
      .finally(() => setM((x) => ({ ...x, streaming: false })));
    return () => ctl.abort();
  }, [a]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close]);

  if (!a) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40" onClick={close}>
      <aside onClick={(e) => e.stopPropagation()}
        className="flex h-full w-full max-w-[560px] flex-col border-l border-white/10 bg-[#0f1623] shadow-2xl">
        <header className="flex items-start gap-3 border-b border-white/[0.07] px-5 py-4">
          <span className="mt-0.5 grid h-8 w-8 place-items-center rounded-lg bg-sky-400/10 text-sky-300"><Icon name="ai" size={17} /></span>
          <div className="min-w-0 flex-1">
            <h2 className="text-[15px] font-semibold text-white">Vì sao bất thường?</h2>
            <p className="mt-0.5 text-xs text-slate-400">
              {fmtTime(a.event_time)} · {TYPE_LABEL[a.anomaly_type]} · giá trị {fmtNumber(a.value, 1)}, kỳ vọng {fmtNumber(a.expected, 1)} · z = {fmtNumber(a.deviation, 2)}
            </p>
          </div>
          <button onClick={close} className="rounded-md p-1 text-slate-400 hover:bg-white/[0.06] hover:text-white" aria-label="Đóng">✕</button>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          {question && <p className="mb-3 whitespace-pre-line rounded-lg bg-white/[0.03] px-3 py-2 text-xs leading-relaxed text-slate-400">{question}</p>}
          <AiAnswer m={m} />
        </div>
      </aside>
    </div>
  );
}
