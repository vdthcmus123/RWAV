import { useMemo } from "react";
import { useStations } from "../lib/hooks";
import { REGION_NAME, REGION_ORDER } from "../lib/regions";

/** Chọn điểm đo (nhóm theo vùng, Bắc -> Nam). */
export function StationPicker({ value, onChange, exclude = [], placeholder, className = "" }: {
  value: string | null; onChange: (id: string) => void; exclude?: string[]; placeholder?: string; className?: string;
}) {
  const { data } = useStations();
  const groups = useMemo(() => REGION_ORDER.map((r) => ({
    r, items: (data ?? []).filter((s) => s.region_code === r && !exclude.includes(s.station_id))
      .sort((a, b) => (a.kind === b.kind ? a.name.localeCompare(b.name, "vi") : a.kind === "province_center" ? -1 : 1)),
  })).filter((g) => g.items.length), [data, exclude]);
  return (
    <select value={value ?? ""} onChange={(e) => e.target.value && onChange(e.target.value)} aria-label={placeholder ?? "Chọn điểm"}
      className={`rounded-lg border border-white/10 bg-ink-900 px-2.5 py-1.5 text-sm text-slate-100 outline-none focus:border-sky-500/60 ${className}`}>
      {placeholder && <option value="">{placeholder}</option>}
      {groups.map((g) => (
        <optgroup key={g.r} label={REGION_NAME[g.r]}>
          {g.items.map((s) => (
            <option key={s.station_id} value={s.station_id}>
              {s.name}{s.name !== s.province ? ` — ${s.province}` : ""}{s.kind === "grid" ? " (lưới)" : ""}
            </option>
          ))}
        </optgroup>
      ))}
    </select>
  );
}
