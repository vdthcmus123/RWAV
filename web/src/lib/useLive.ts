import { useEffect } from "react";
import { useStore } from "../store";
import { backoffMs, wsUrl } from "./state";
import type { LiveMessage } from "./types";

/** Giữ một kết nối WebSocket tới /ws/live cho nguồn đang chọn, tự kết nối lại khi rớt. */
export function useLive(source: string) {
  const receive = useStore((s) => s.receive);
  const setWs = useStore((s) => s.setWs);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let attempt = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;

    const connect = () => {
      setWs("connecting");
      ws = new WebSocket(wsUrl(window.location, source));
      ws.onopen = () => {
        attempt = 0;
        setWs("open");
      };
      ws.onmessage = (ev) => {
        try {
          receive(JSON.parse(ev.data as string) as LiveMessage);
        } catch {
          /* bỏ message hỏng */
        }
      };
      ws.onclose = () => {
        setWs("closed");
        if (!stopped) timer = setTimeout(connect, backoffMs(attempt++));
      };
      ws.onerror = () => ws?.close();
    };
    connect();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, [source, receive, setWs]);
}
