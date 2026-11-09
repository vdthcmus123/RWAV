"""Phong cách biểu đồ thống nhất cho toàn bộ EDA (in báo cáo -> nền sáng).

Quy tắc màu (theo vai trò của dữ liệu):
- Định danh (categorical): 3 miền Bắc / Trung / Nam dùng 3 slot đầu, cố định theo thực thể.
- Độ lớn (sequential): một tông màu, sáng -> đậm. Mưa: xanh dương; bụi PM: cam;
  nhiệt độ: thang "nhiệt" (ngoại lệ đa sắc có ngữ nghĩa, luôn kèm thanh màu).
- Phân kỳ (diverging): xanh <-> đỏ, điểm giữa xám trung tính (dị thường, xu hướng, tương quan).
- AQI: bảng màu chính thức VN_AQI (QĐ 1459/QĐ-TCMT), luôn kèm nhãn mức.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, ListedColormap

# ------------------------------------------------------------------ màu nền & mực
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
NEUTRAL = "#f0efec"
CONTEXT = "#c9c7bf"  # màu "ngữ cảnh" khi làm nổi bật một chuỗi

# ------------------------------------------------------------------ categorical
CAT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]

MACRO_ORDER = ["Bắc Bộ", "Trung Bộ & Tây Nguyên", "Nam Bộ"]
MACRO_COLORS = dict(zip(MACRO_ORDER, CAT[:3], strict=True))
REGION_TO_MACRO = {
    "tbb": "Bắc Bộ", "dbb": "Bắc Bộ", "dbbb": "Bắc Bộ",
    "btb": "Trung Bộ & Tây Nguyên", "ttb": "Trung Bộ & Tây Nguyên",
    "ntb": "Trung Bộ & Tây Nguyên", "tn": "Trung Bộ & Tây Nguyên",
    "nb": "Nam Bộ",
}
REGION_ORDER = ["tbb", "dbb", "dbbb", "btb", "ttb", "ntb", "tn", "nb"]
REGION_NAMES = {
    "tbb": "Tây Bắc Bộ", "dbb": "Đông Bắc Bộ", "dbbb": "Đồng bằng Bắc Bộ", "btb": "Bắc Trung Bộ",
    "ttb": "Trung Trung Bộ", "ntb": "Nam Trung Bộ", "tn": "Tây Nguyên", "nb": "Nam Bộ",
}

# Mùa khí tượng; màu cố định theo mùa. Thứ tự đã qua validate_palette (adjacent, light):
# CVD ΔE ≥ 9,2 · normal ΔE ≥ 24. Aqua < 3:1 trên nền -> luôn kèm nhãn trực tiếp.
SEASONS = {
    "Đông (12–2)": ("#2a78d6", [12, 1, 2]),
    "Xuân (3–5)": ("#1baf7a", [3, 4, 5]),
    "Hè (6–8)": ("#eb6834", [6, 7, 8]),
    "Thu (9–11)": ("#6250d6", [9, 10, 11]),
}

# ------------------------------------------------------------------ sequential / diverging
BLUE_RAMP = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#2a78d6", "#1c5cab", "#104281", "#0d366b"]
ORANGE_RAMP = ["#fde7dc", "#f9c3a6", "#f39a6f", "#eb6834", "#cf5222", "#a63f17", "#7a2e10"]
HEAT_RAMP = ["#fbf3dc", "#f7d98b", "#f2b14c", "#eb6834", "#d03b3b", "#9b1f30", "#5e1224"]

CMAP_RAIN = LinearSegmentedColormap.from_list("rwav_rain", ["#f4f8fd", *BLUE_RAMP])
CMAP_PM = LinearSegmentedColormap.from_list("rwav_pm", ["#fdf6f2", *ORANGE_RAMP])
CMAP_HEAT = LinearSegmentedColormap.from_list("rwav_heat", HEAT_RAMP)
CMAP_COUNT = LinearSegmentedColormap.from_list("rwav_count", [SURFACE, *BLUE_RAMP])
CMAP_DIV = LinearSegmentedColormap.from_list(
    "rwav_div", ["#0d366b", "#2a78d6", "#9ec5f4", NEUTRAL, "#f4a7a6", "#e34948", "#8f1d2c"]
)

# ------------------------------------------------------------------ VN_AQI
AQI_LEVELS = [  # (cận trên AQI, nhãn, màu RGB chính thức)
    (50, "Tốt", "#00e400"),
    (100, "Trung bình", "#ffff00"),
    (150, "Kém", "#ff7e00"),
    (200, "Xấu", "#ff0000"),
    (300, "Rất xấu", "#8f3f97"),
    (500, "Nguy hại", "#7e0023"),
]
CMAP_AQI = ListedColormap([c for _, _, c in AQI_LEVELS], name="vn_aqi")

SOURCE_ERA5 = "Nguồn: ERA5 (Copernicus/ECMWF) qua Open-Meteo.com · RWAV"
SOURCE_CAMS = "Nguồn: CAMS Global (Copernicus) qua Open-Meteo.com · RWAV"

FIG_DIR = Path(__file__).resolve().parents[2] / "docs" / "figures"


def apply() -> None:
    """Áp dụng rcParams cho matplotlib."""
    for cmap in (CMAP_RAIN, CMAP_PM, CMAP_HEAT, CMAP_COUNT, CMAP_DIV, CMAP_AQI):
        if cmap.name not in plt.colormaps():
            mpl.colormaps.register(cmap)
    mpl.rcParams.update({
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
        "figure.dpi": 110,
        "savefig.dpi": 200,
        "savefig.bbox": "tight",
        "font.family": "sans-serif",
        "font.sans-serif": ["Segoe UI", "Inter", "Helvetica Neue", "Arial", "DejaVu Sans"],
        "font.size": 9.5,
        "text.color": INK,
        "axes.labelcolor": INK_2,
        "axes.edgecolor": AXIS,
        "axes.linewidth": 0.8,
        "axes.titlesize": 10.5,
        "axes.titleweight": "semibold",
        "axes.titlelocation": "left",
        "axes.titlepad": 8,
        "axes.labelsize": 9,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.grid.axis": "y",
        "axes.axisbelow": True,
        "axes.prop_cycle": mpl.cycler(color=CAT),
        "grid.color": GRID,
        "grid.linewidth": 0.6,
        "grid.linestyle": "-",
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "xtick.labelcolor": INK_2,
        "ytick.labelcolor": INK_2,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "xtick.major.size": 0,
        "ytick.major.size": 0,
        "lines.linewidth": 1.8,
        "lines.solid_capstyle": "round",
        "legend.frameon": False,
        "legend.fontsize": 8.5,
        "legend.title_fontsize": 8.5,
        "patch.linewidth": 0,
        "image.cmap": "rwav_count",
        "axes.formatter.use_locale": False,
    })


def headline(fig, title: str, subtitle: str | None = None, source: str | None = None, y: float | None = None,
             note: str | None = None) -> None:
    """Tiêu đề căn trái phía trên MỌI thành phần đã vẽ (đo bằng tight bbox nên không bao giờ đè chữ),
    phụ đề bên dưới tiêu đề, nguồn (và ghi chú phải) ở chân hình. Tham số `y` giữ để tương thích, bị bỏ qua."""
    from matplotlib.transforms import offset_copy

    renderer = fig.canvas.get_renderer()
    boxes = [a.get_tightbbox(renderer) for a in fig.axes if a.get_visible()]
    boxes += [lg.get_window_extent(renderer) for lg in fig.legends]
    boxes += [t.get_window_extent(renderer) for t in fig.texts if t.get_text()]
    boxes = [b for b in boxes if b is not None and b.width > 0]
    H, W = fig.bbox.height, fig.bbox.width
    top = max(b.y1 for b in boxes) / H if boxes else 1.0
    bottom = min(b.y0 for b in boxes) / H if boxes else 0.0
    left = min(min(b.x0 for b in boxes) / W, 0.0) if boxes else 0.0
    base = offset_copy(fig.transFigure, fig=fig, y=8, units="points")
    if subtitle:
        fig.text(left, top, subtitle, ha="left", va="bottom", fontsize=9.5, color=INK_2, transform=base)
        tt = offset_copy(fig.transFigure, fig=fig, y=8 + 9.5 * 1.35 + 4 * (subtitle.count("\n") + 1), units="points")
    else:
        tt = base
    fig.text(left, top, title, ha="left", va="bottom", fontsize=13, fontweight="bold", color=INK, transform=tt)
    foot = offset_copy(fig.transFigure, fig=fig, y=-8, units="points")
    if source:
        fig.text(left, bottom, source, ha="left", va="top", fontsize=7.5, color=MUTED, transform=foot)
    if note:
        right = max(b.x1 for b in boxes) / W if boxes else 1.0
        fig.text(right, bottom, note, ha="right", va="top", fontsize=7, color=MUTED, transform=foot)


def save(fig, notebook: str, name: str) -> Path:
    """Lưu PNG vào docs/figures/<notebook>/<name>.png để đưa vào báo cáo."""
    out = FIG_DIR / notebook / f"{name}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out)
    return out


def fmt_vn(x: float, decimals: int = 1) -> str:
    """Định dạng số kiểu Việt Nam: 1.234,5"""
    s = f"{x:,.{decimals}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def period_vn(y0: int, y1: int) -> str:
    """'2024' nếu một năm, '1995–2024' nếu nhiều năm."""
    return str(y0) if y0 == y1 else f"{y0}–{y1}"


def months_vn(months) -> str:
    """[4,5,6,7,8] -> 'tháng 4–8'; [4,6,8] -> 'tháng 4, 6, 8'."""
    m = sorted(set(int(x) for x in months))
    if not m:
        return ""
    if m == list(range(m[0], m[-1] + 1)) and len(m) > 2:
        return f"tháng {m[0]}–{m[-1]}"
    return "tháng " + ", ".join(map(str, m))


def label_color_on(hex_color: str) -> str:
    """Màu chữ đặt trên nền màu (đen trên nền sáng, trắng trên nền đậm)."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return INK if lum > 0.55 else "#ffffff"
