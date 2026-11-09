// Vùng khí hậu (8 vùng, Bắc -> Nam) và 3 miền dùng chung với notebook EDA (rwav_eda/theme.py).
export const REGION_ORDER = ["tbb", "dbb", "dbbb", "btb", "ttb", "ntb", "tn", "nb"] as const;
export const REGION_NAME: Record<string, string> = {
  tbb: "Tây Bắc Bộ", dbb: "Đông Bắc Bộ", dbbb: "Đồng bằng Bắc Bộ", btb: "Bắc Trung Bộ",
  ttb: "Trung Trung Bộ", ntb: "Nam Trung Bộ", tn: "Tây Nguyên", nb: "Nam Bộ",
};
export const MACRO_ORDER = ["Bắc Bộ", "Trung Bộ & Tây Nguyên", "Nam Bộ"] as const;
export type Macro = (typeof MACRO_ORDER)[number];
export const REGION_TO_MACRO: Record<string, Macro> = {
  tbb: "Bắc Bộ", dbb: "Bắc Bộ", dbbb: "Bắc Bộ",
  btb: "Trung Bộ & Tây Nguyên", ttb: "Trung Bộ & Tây Nguyên", ntb: "Trung Bộ & Tây Nguyên", tn: "Trung Bộ & Tây Nguyên",
  nb: "Nam Bộ",
};
// Bảng phân loại đã kiểm định (dataviz validator), bậc cho nền tối — 3 màu đầu đạt all-pairs.
export const CAT_DARK = ["#3987e5", "#d95926", "#199e70", "#c98500"];
export const MACRO_COLOR: Record<Macro, string> = {
  "Bắc Bộ": CAT_DARK[0], "Trung Bộ & Tây Nguyên": CAT_DARK[1], "Nam Bộ": CAT_DARK[2],
};
