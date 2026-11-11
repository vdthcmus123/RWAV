// Tổng quan: bản đồ 34 tỉnh + những gì cần nhìn ngay (KPI, diễn biến 48 giờ, không khí, xếp hạng tỉnh).
// Các biểu đồ phân tích chi tiết nằm ở trang Phân tích (#/analysis).
import { BulletinPanel } from "../components/BulletinPanel";
import { Icon } from "../components/Icons";
import { AqiPanel, KpiRow, NationalTrendPanel, ProvinceRanking } from "../components/panels";
import { ErrorBox, Panel, Skeleton } from "../components/ui";
import { VietnamMap } from "../components/VietnamMap";
import { useStations } from "../lib/hooks";
import { METRICS } from "../lib/metrics";
import { href } from "../lib/router";
import { useStore } from "../store";

export function Dashboard() {
  const stations = useStations();
  const latest = useStore((s) => s.latest);
  const metric = useStore((s) => s.metric);
  const source = useStore((s) => s.source);
  if (stations.isError) return <div className="p-6"><ErrorBox error={stations.error} /></div>;
  const st = stations.data ?? [];

  return (
    <div className="grid grid-cols-1 gap-3 p-3 xl:h-full xl:grid-cols-[minmax(520px,44%)_minmax(0,1fr)]">
      <div className="h-[78vh] min-h-[560px] xl:h-full xl:min-h-0">
        {stations.data ? <VietnamMap stations={st} /> : <Skeleton className="h-full" />}
      </div>

      <div className="flex min-h-0 min-w-0 flex-col gap-3">
        <KpiRow stations={st} latest={latest} />
        <BulletinPanel />
        <NationalTrendPanel className="min-h-[250px] flex-1" source={source} metric={metric} />
        <div className="grid min-h-[300px] flex-1 grid-cols-1 gap-3 lg:grid-cols-2">
          <Panel title="Chất lượng không khí (VN_AQI)" subtitle="Số điểm theo mức · nơi có AQI cao nhất">
            <AqiPanel stations={st} latest={latest} />
          </Panel>
          <Panel title={`Xếp hạng tỉnh · ${METRICS[metric].short}`} bodyClass="overflow-auto"
            subtitle={metric === "aqi" ? "AQI cao nhất trong tỉnh · bấm để chọn trên bản đồ" : "Trung bình các điểm trong tỉnh · bấm để chọn trên bản đồ"}
            actions={
              <a href={href("/analysis")} className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11.5px] text-sky-300 hover:bg-white/[0.06]">
                Phân tích chi tiết <Icon name="chevron" size={13} className="rotate-180" />
              </a>
            }>
            <ProvinceRanking stations={st} latest={latest} metric={metric} />
          </Panel>
        </div>
      </div>
    </div>
  );
}
