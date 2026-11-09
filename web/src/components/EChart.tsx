import * as echarts from "echarts";
import { useEffect, useRef } from "react";

interface Props {
  option: echarts.EChartsOption;
  className?: string;
  style?: React.CSSProperties;
  onClick?: (p: echarts.ECElementEvent) => void;
  ariaLabel?: string;
}

/** Bọc ECharts: tự resize theo khung, cập nhật option không dựng lại chart. */
export function EChart({ option, className, style, onClick, ariaLabel }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const clickRef = useRef(onClick);
  clickRef.current = onClick;

  useEffect(() => {
    if (!ref.current) return;
    const c = echarts.init(ref.current, undefined, { renderer: "canvas" });
    chart.current = c;
    c.on("click", (p) => clickRef.current?.(p as echarts.ECElementEvent));
    const ro = new ResizeObserver(() => c.resize());
    ro.observe(ref.current);
    return () => {
      ro.disconnect();
      c.dispose();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    chart.current?.setOption({ animationDuration: 400, textStyle: { fontFamily: "inherit" }, ...option }, { notMerge: true });
  }, [option]);

  return <div ref={ref} className={className} style={{ width: "100%", height: "100%", ...style }} role="img" aria-label={ariaLabel} />;
}
