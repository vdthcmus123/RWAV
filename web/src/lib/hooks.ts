import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { nowMs } from "./metrics";

/** Danh sách trạm — cũng là phép thử "API còn sống": khi lỗi (API chưa khởi động xong) tự thử lại mỗi 5 s,
 * nên màn "Không kết nối được API" tự biến mất ngay khi API sẵn sàng, không cần F5. */
export const useStations = () => useQuery({
  queryKey: ["stations"], queryFn: api.stations, staleTime: Infinity,
  refetchInterval: (q) => (q.state.status === "error" ? 5_000 : false),
});
export const useGeo = () => useQuery({ queryKey: ["geo"], queryFn: api.geo, staleTime: Infinity, gcTime: Infinity });

/** Tra cứu trạm theo id. */
export function useStationIndex() {
  const { data } = useStations();
  return useMemo(() => Object.fromEntries((data ?? []).map((s) => [s.station_id, s])), [data]);
}

/** Đồng hồ cập nhật mỗi `ms` (cho "x giây trước", giờ hiện tại). */
export function useNow(ms = 1000) {
  const [now, setNow] = useState(() => nowMs());
  useEffect(() => {
    const t = setInterval(() => setNow(nowMs()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}
