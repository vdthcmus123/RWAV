import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { Shell } from "./components/Shell";
import { api } from "./lib/api";
import { useStations } from "./lib/hooks";
import { useRoute } from "./lib/router";
import { useLive } from "./lib/useLive";
import { Analysis } from "./pages/Analysis";
import { Compare } from "./pages/Compare";
import { Dashboard } from "./pages/Dashboard";
import { Forecast } from "./pages/Forecast";
import { Anomalies } from "./pages/Anomalies";
import { Alerts } from "./pages/Alerts";
import { Analyst } from "./pages/Analyst";
import { Replay } from "./pages/Replay";
import { StationPage } from "./pages/StationPage";
import { SystemPage } from "./pages/System";
import { useStore } from "./store";

/** Giữ bảng số liệu mới nhất (REST snapshot + WebSocket) cho mọi trang. */
function useLatestSync() {
  const source = useStore((s) => s.source);
  const loadSnapshot = useStore((s) => s.loadSnapshot);
  const latest = useQuery({ queryKey: ["latest", source], queryFn: () => api.latest(source), refetchInterval: 60_000 });
  useEffect(() => {
    if (latest.data && latest.data.source === source) loadSnapshot(latest.data.items);
  }, [latest.data, source, loadSnapshot]);
  useLive(source);
}

export default function App() {
  useLatestSync();
  const stations = useStations();
  const { parts } = useRoute();
  const page = parts[0] ?? "";

  if (stations.isError) {
    return (
      <Shell>
        <div className="grid h-full place-items-center p-6 text-center">
          <div>
            <p className="text-lg font-medium text-rose-300">Không kết nối được API</p>
            <p className="mt-1 text-sm text-slate-400">
              Kiểm tra <code className="rounded bg-white/10 px-1">docker compose ps</code> (service <b>api</b> phải “healthy”)
              và biến <code className="rounded bg-white/10 px-1">RWAV_API</code> trong <code className="rounded bg-white/10 px-1">web/.env.local</code>.
            </p>
            <p className="mt-3 flex items-center justify-center gap-2 text-xs text-slate-500">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-amber-400" /> Đang tự thử lại mỗi 5 giây…
            </p>
          </div>
        </div>
      </Shell>
    );
  }

  const view = (() => {
    switch (page) {
      case "analysis": return <Analysis />;
      case "station": return <StationPage />;
      case "compare": return <Compare />;
      case "forecast": return <Forecast />;
      case "anomalies": return <Anomalies />;
      case "alerts": return <Alerts />;
      case "analyst": return <Analyst />;
      case "replay": return <Replay />;
      case "system": return <SystemPage />;
      default: return <Dashboard />;
    }
  })();
  return <Shell>{view}</Shell>;
}
