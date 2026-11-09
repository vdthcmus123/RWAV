import type { LatestResponse, SeriesResponse, Station } from "./types";

async function getJSON<T>(url: string): Promise<T> {
  const r = await fetch(url, { headers: { Accept: "application/json" } });
  if (!r.ok) throw new Error(`${r.status} ${r.statusText} — ${url}`);
  return (await r.json()) as T;
}

export const api = {
  stations: () => getJSON<Station[]>("/api/stations"),
  latest: (source: string) => getJSON<LatestResponse>(`/api/observations/latest?source=${source}`),
  timeseries: (stationId: string, metric: string, source: string, hours = 72, bucket = "hour") =>
    getJSON<SeriesResponse>(
      `/api/stations/${stationId}/timeseries?metric=${metric}&source=${source}&hours=${hours}&bucket=${bucket}`,
    ),
};
