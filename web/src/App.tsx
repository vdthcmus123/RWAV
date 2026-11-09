import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { Header } from "./components/Header";
import { MapView } from "./components/MapView";
import { KpiBar, Legend } from "./components/Overlay";
import { StationPanel } from "./components/StationPanel";
import { api } from "./lib/api";
import { useLive } from "./lib/useLive";
import { useStore } from "./store";

export default function App() {
  const source = useStore((s) => s.source);
  const selected = useStore((s) => s.selected);
  const loadSnapshot = useStore((s) => s.loadSnapshot);

  const stations = useQuery({ queryKey: ["stations"], queryFn: api.stations, staleTime: Infinity });
  // snapshot REST lúc đầu + làm mới định kỳ (bổ sung mưa 1 giờ, phòng khi rớt WebSocket)
  const latest = useQuery({ queryKey: ["latest", source], queryFn: () => api.latest(source), refetchInterval: 60_000 });
  useEffect(() => {
    if (latest.data && latest.data.source === source) loadSnapshot(latest.data.items);
  }, [latest.data, source, loadSnapshot]);
  useLive(source);

  const station = stations.data?.find((s) => s.station_id === selected) ?? null;

  return (
    <div className="flex h-dvh flex-col bg-ink-950 text-slate-100">
      <Header />
      <main className="relative flex-1 overflow-hidden">
        {stations.data && <MapView stations={stations.data} />}
        {stations.isError && (
          <div className="absolute inset-0 grid place-items-center p-6 text-center">
            <div>
              <p className="text-lg font-medium text-rose-300">Không kết nối được API</p>
              <p className="mt-1 text-sm text-slate-400">
                Kiểm tra <code className="rounded bg-white/10 px-1">docker compose ps</code> (service <b>api</b>, cổng 8000).
              </p>
            </div>
          </div>
        )}
        {stations.isLoading && <div className="absolute inset-0 animate-pulse bg-white/[0.02]" />}

        <div className="pointer-events-none absolute left-3 top-3 z-10">
          {stations.data && <KpiBar stations={stations.data} />}
        </div>
        <div className="pointer-events-none absolute bottom-6 left-3 z-10">
          <Legend />
        </div>
        {station && (
          <div className="pointer-events-none absolute inset-y-0 right-0 z-20 flex">
            <StationPanel station={station} />
          </div>
        )}
      </main>
    </div>
  );
}
