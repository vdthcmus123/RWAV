import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { api } from "./api";

export const useStations = () => useQuery({ queryKey: ["stations"], queryFn: api.stations, staleTime: Infinity });
export const useGeo = () => useQuery({ queryKey: ["geo"], queryFn: api.geo, staleTime: Infinity, gcTime: Infinity });

/** Tra cứu trạm theo id. */
export function useStationIndex() {
  const { data } = useStations();
  return useMemo(() => Object.fromEntries((data ?? []).map((s) => [s.station_id, s])), [data]);
}

/** Đồng hồ cập nhật mỗi `ms` (cho "x giây trước", giờ hiện tại). */
export function useNow(ms = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}
