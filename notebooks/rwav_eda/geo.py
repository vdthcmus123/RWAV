"""Nền bản đồ Việt Nam cho matplotlib, không cần geopandas/cartopy.

Đường biên lấy từ Natural Earth (public domain) 1:50m, tải một lần về data/geo/.
Bản đồ luôn thể hiện quần đảo Hoàng Sa và Trường Sa thuộc Việt Nam.
Nếu không tải được (mất mạng), bản đồ vẫn vẽ điểm trạm trên lưới kinh/vĩ độ.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from rwav_eda.data import DATA
from rwav_eda.theme import AXIS, INK_2, MUTED, SURFACE

NE_URL = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
    "ne_50m_admin_0_countries.geojson"
)
GEO_DIR = DATA / "geo"
COUNTRIES = {"Vietnam", "Laos", "Cambodia", "China", "Thailand", "Myanmar", "Philippines", "Malaysia", "Brunei",
             "Taiwan"}
EXTENT = (101.8, 115.2, 8.2, 23.6)  # lon_min, lon_max, lat_min, lat_max: đất liền + Hoàng Sa
EXTENT_TRUONG_SA = (111.2, 117.2, 6.6, 11.9)  # ô phụ góc dưới phải

LAND_VN = "#f1f0ec"
LAND_OTHER = "#f7f6f3"
SEA = SURFACE

# Vị trí xấp xỉ các đảo chính (để vẽ điểm đảo, không phải đường biên chính thức)
HOANG_SA = [(16.53, 111.61), (16.83, 112.33), (16.45, 111.72), (16.08, 111.50), (16.25, 112.05),
            (16.95, 112.27), (15.78, 111.20), (16.67, 112.73)]
TRUONG_SA = [(8.64, 111.92), (10.38, 114.36), (11.43, 114.33), (10.18, 114.36), (9.75, 114.30),
             (8.85, 112.83), (10.73, 115.80), (11.05, 114.28), (9.92, 115.53), (7.98, 113.92),
             (8.10, 113.30), (10.92, 114.08)]


def _load_geojson(path: Path | None = None) -> dict | None:
    path = path or GEO_DIR / "ne_50m_admin_0_countries.geojson"
    if not path.exists():
        try:
            import httpx

            r = httpx.get(NE_URL, timeout=60, follow_redirects=True)
            r.raise_for_status()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(r.content)
        except Exception as e:  # noqa: BLE001
            print(f"[geo] Không tải được đường biên ({type(e).__name__}); vẽ bản đồ không có nền.")
            return None
    return json.loads(path.read_text(encoding="utf-8"))


_POLYS: dict[str, list[np.ndarray]] | None = None


def country_polygons(path: Path | None = None) -> dict[str, list[np.ndarray]]:
    """{tên nước: [mảng (N, 2) lon/lat của từng vành ngoài]} cho vùng quanh Việt Nam."""
    global _POLYS
    if _POLYS is not None and path is None:
        return _POLYS
    gj = _load_geojson(path)
    polys: dict[str, list[np.ndarray]] = {}
    if gj:
        for feat in gj.get("features", []):
            props = feat.get("properties", {})
            name = props.get("ADMIN") or props.get("NAME") or props.get("name")
            if name not in COUNTRIES:
                continue
            geom = feat.get("geometry") or {}
            coords = geom.get("coordinates", [])
            rings = [coords[0]] if geom.get("type") == "Polygon" else [p[0] for p in coords]
            polys[name] = [np.asarray(r, dtype=float) for r in rings]
    if path is None:
        _POLYS = polys
    return polys


def basemap(ax, extent=EXTENT, islands: bool = True, labels: bool = True, neighbors: bool = True) -> None:
    """Vẽ nền: đất liền Việt Nam, nước lân cận (nhạt), Hoàng Sa, Trường Sa."""
    from matplotlib.patches import Polygon

    polys = country_polygons()
    for name, rings in polys.items():
        is_vn = name == "Vietnam"
        if not is_vn and not neighbors:
            continue
        for ring in rings:
            ax.add_patch(Polygon(ring, closed=True, facecolor=LAND_VN if is_vn else LAND_OTHER,
                                 edgecolor=AXIS if is_vn else "#e4e2dc", linewidth=0.6 if is_vn else 0.4,
                                 zorder=0))
    if labels and polys:
        for name, (x, y) in {"LÀO": (103.9, 19.6), "CAMPUCHIA": (104.6, 12.9), "TRUNG QUỐC": (106.5, 23.25),
                             "THÁI LAN": (102.2, 15.4)}.items():
            if extent[0] < x < extent[1]:
                ax.text(x, y, name, fontsize=7, color="#b8b6ae", ha="center", va="center", zorder=1)
        ax.text(110.6, 19.6, "Biển Đông", fontsize=9, color="#9fb7d6", style="italic", ha="center", zorder=1)
        ax.text(107.4, 20.2, "Vịnh\nBắc Bộ", fontsize=6.5, color="#9fb7d6", style="italic", ha="center",
                zorder=1, linespacing=1.0)
    if islands:
        lat, lon = zip(*HOANG_SA, strict=True)
        ax.scatter(lon, lat, s=3.5, color=INK_2, linewidths=0, zorder=2)
        ax.text(112.0, 17.35, "QĐ. Hoàng Sa\n(Việt Nam)", fontsize=7, color=INK_2, ha="center", va="bottom",
                zorder=2, linespacing=1.0)
        truong_sa_inset(ax)
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.set_aspect(1 / np.cos(np.deg2rad((extent[2] + extent[3]) / 2)))
    ax.grid(False)
    ax.set_facecolor(SEA)
    for side in ("left", "bottom", "top", "right"):
        ax.spines[side].set_visible(False)
    ax.set_xticks([])
    ax.set_yticks([])


def truong_sa_inset(ax) -> None:
    """Ô phụ thể hiện quần đảo Trường Sa (góc dưới phải khung bản đồ chính)."""
    x0, x1, y0, y1 = EXTENT_TRUONG_SA
    w = 0.31
    h = w * (y1 - y0) / (x1 - x0) * 0.98
    ins = ax.inset_axes([1 - w - 0.005, 0.01, w, h])
    lat, lon = zip(*TRUONG_SA, strict=True)
    ins.scatter(lon, lat, s=3, color=INK_2, linewidths=0)
    ins.text(0.5, 0.96, "QĐ. Trường Sa (Việt Nam)", transform=ins.transAxes, fontsize=6.3, color=INK_2,
             ha="center", va="top")
    ins.set_xlim(x0, x1)
    ins.set_ylim(y0, y1)
    ins.set_xticks([])
    ins.set_yticks([])
    ins.grid(False)
    ins.set_facecolor(SURFACE)
    for side in ins.spines.values():
        side.set_visible(True)
        side.set_color(AXIS)
        side.set_linewidth(0.6)


def scale_note(ax) -> None:
    ax.text(0.99, -0.02, "Bản đồ minh họa, không thể hiện đường biên chính thức", transform=ax.transAxes,
            fontsize=6, color=MUTED, ha="right", va="top")
